"""Publish one pinned registry to both readers, compensating a failed cutover."""
import asyncio
from contextlib import contextmanager
import fcntl
import grp
import os
from pathlib import Path
import subprocess
import time

from tools.metric_graph.sources import require
from .engine import digest
from .expert_probe import both
from .release import atomic, install
from .sources import read

UNITS = ("catforge-gtm-mcp", "catforge-feishu-mcp")
KEY = "CATFORGE_CATEGORY_REGISTRY"


def pin(path):
    return dict(path=str(path), sha256=digest(path))


def registry():
    refs = []
    for unit in UNITS:
        pid = subprocess.check_output(["systemctl", "show", unit, "-p", "MainPID", "--value"], text=True).strip()
        require(pid.isdigit() and int(pid) > 1, "Reader not running")
        values = dict(row.split("=", 1) for row in Path("/proc", pid, "environ").read_text().split("\0")
                      if row.startswith((KEY + "=", KEY + "_SHA256=")))
        ref = pin(Path(values[KEY]))
        require(ref["sha256"] == values[KEY + "_SHA256"], "Reader registry changed on disk")
        refs.append(ref)
    require(refs[0] == refs[1], "Readers do not share a registry")
    return refs[0]


def install_candidate(site, original, packages, run, *, boards=None):
    from expert_pack import verify
    require(pin(Path(original["path"])) == original and (packages or boards), "Missing registry or package")
    result = read(original["path"])
    rows = {r["category_code"]: r for r in result["entries"]}
    require(rows.keys() == site["markets"].keys() and len(rows) == len(result["entries"])
            and packages.keys() <= rows.keys(), "Registry scope changed")
    app = Path(site["app"])
    gid = grp.getgrnam(UNITS[0]).gr_gid
    for code, (target, checksum) in packages.items():
        source = target / "pack"
        claim = verify(source, checksum)
        receipt = read(target / "acceptance.json")
        entry = rows[code]
        require(digest(target / "acceptance.json") == claim["acceptance_sha256"]
                and claim["category_code"] == code and claim["project_id"] == entry["project_id"]
                and receipt["schema"] in ("weekly-acceptance-v1", "category-acceptance-v1")
                and receipt["previous"] == entry["edition"]
                and receipt["edition"] == claim["edition"] and not entry.get("review"),
                "Candidate has no matching weekly acceptance")
        folder = app / "category-packs" / checksum
        if not folder.exists():
            install(source, folder, gid)
        verify(folder, checksum)
        entry.update(pack=pin(folder / "manifest.json"), edition=claim["edition"])
    for code, ref in (boards or {}).items():
        from .product_board import validate
        rows[code]["board"] = ref
        validate(rows[code])
    require(all(not row.get("board") or code not in packages or code in (boards or {})
                for code, row in rows.items()), "重建品类必须同时重建竞品榜")
    destination = app / "acceptance" / ("weekly-" + run.name + ".json")
    require(not destination.exists() and not destination.is_symlink(), "Registry name collision")
    atomic(destination, result, gid)
    destination.chmod(0o440)
    return pin(destination)


def units():
    return [Path("/etc/systemd/system") / (u + ".service.d") / "98-weekly-experts.conf" for u in UNITS]


def restart():
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "restart", *UNITS], check=True, timeout=240)


def write_options(files, values):
    for path, body in zip(files, values, strict=True):
        if body is None:
            path.unlink(missing_ok=True)
            continue
        tmp = path.with_suffix(".tmp-" + str(os.getpid()))
        with tmp.open("x") as out:
            out.write(body)
            out.flush()
            os.fsync(out.fileno())
        tmp.chmod(0o644)
        os.replace(tmp, path)


@contextmanager
def deployment_lock(site):
    with (Path(site["app"]) / "deploy.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def ready(ref):
    for _ in range(150):
        try:
            if registry() == ref and all(subprocess.run(["systemctl", "is-active", "--quiet", u]).returncode == 0
                                          for u in UNITS):
                import socket
                for port in (8765, 46482):
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        pass
                return
        except (OSError, KeyError, ValueError):
            pass
        time.sleep(1)
    raise RuntimeError("Timed out waiting for the two MCP readers")


def activate(site, policy, old, new, expected, run, guard):
    active = Path(site["app"]) / "active"
    files = units()
    transaction = Path(site["state"]) / "expert-transaction.json"
    with deployment_lock(site):
        require(not transaction.exists() and registry() == old and pin(Path(new["path"])) == new
                and str(active.resolve()) == guard["bundle"] and digest(Path(site["state"]) / "checkpoint.json")
                == guard["checkpoint"], "Live source changed before activation")
        previous = [f.read_text() if f.exists() else None for f in files]
        body = (f"[Service]\nEnvironment={KEY}={new['path']}\n"
                f"Environment={KEY}_SHA256={new['sha256']}\n")
        atomic(transaction, dict(before=old, after=new, previous=previous, run=str(run), guard=guard))
        try:
            write_options(files, [body] * len(files))
            restart()
            ready(new)
            tested = asyncio.run(both(policy["endpoints"], expected))
            require(registry() == new and str(active.resolve()) == guard["bundle"], "Concurrent reader change")
            atomic(run / "live.json", dict(readers=tested, registry=new, checked=expected))
            transaction.rename(run / "switched.json")
        except BaseException:
            write_options(files, previous)
            restart()
            ready(old)
            transaction.rename(run / "restored.json")
            raise
