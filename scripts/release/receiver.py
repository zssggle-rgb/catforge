"""Install only the graph program. Executed over SSH using the target's Python."""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time


START = "tools/category_pipeline/start.py"
REQUIRED = {START, "tools/category_pipeline/acceptance.py", "tools/team_brain/brain.py"}
# Explicitly exclude other products, local environment files and batch outputs.
TOOLS = {
    "audience_graph", "audience_groups", "battlefield_graph", "category_pipeline",
    "category_research", "claim_groups", "common_claim_graph", "competitor_graph",
    "criterion_graph", "criterion_groups", "fact_graph", "industry_graph", "parsed_graph",
    "scene_graph", "scene_groups", "sku_competition", "sku_profiles", "task_graph",
    "task_groups", "team_brain", "value_battlefields", "graph_refresh", "metric_graph",
}
CONFIGS = {"brain", "category-pipeline", "category-research", "fact-graph", "sku-profile", "metric-graph"}
LINKS = {".agents/skills/" + skill: "../../skills/" + skill
         for skill in ("catforge-sku-profile", "catforge-common-selling-points")}


def included(name):
    parts = name.split("/")
    if len(parts) < 3 or any(not p or p.startswith(".") or "\\" in p for p in parts):
        return False
    top, group = parts[:2]
    if top == "tools":
        return group in TOOLS
    if top == "configs":
        return group in CONFIGS
    return top == "skills" and group.startswith("catforge-")


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


class ReleaseError(ValueError):
    """A safe operational message, without command output or private configuration."""


def revision(value):
    require(isinstance(value, str) and re.fullmatch("[0-9a-f]{40}", value), "invalid Git id")
    return value


def fingerprint(files):
    require(REQUIRED <= files.keys(), "incomplete graph bundle")
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    return hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def read_files(folder, legacy):
    files = {}
    for name, target in LINKS.items():
        link = folder / name
        require(link.is_symlink() and str(link.readlink()) == target and link.is_dir(),
                "invalid skill alias")
    for p in folder.rglob("*"):
        name = p.relative_to(folder).as_posix()
        if name in LINKS:
            continue
        require(not p.is_symlink(), "link inside graph release")
        if p.is_dir() or name in ("SOURCE_COMMIT", "SOURCE_TREE", "GRAPH_SHA256"):
            continue
        if legacy and name.startswith(("tools/gtm-sample/", "tools/openclaw/")):
            continue
        require(p.is_file() and included(name), "unexpected graph file")
        files[name] = p.read_bytes()
    return files


def inspect_release(folder, legacy=False):
    commit = revision((folder / "SOURCE_COMMIT").read_text().strip())
    tree = revision((folder / "SOURCE_TREE").read_text().strip())
    digest = fingerprint(read_files(folder, legacy))
    if not legacy:
        require((folder / "GRAPH_SHA256").read_text().strip() == digest, "graph content changed")
    return dict(deploy_sha=commit, source_tree=tree, graph_sha256=digest)


def check_runtime(root, folder, qa, active=False):
    env = dict(PATH="/usr/bin:/bin", HOME=str(root.parent), PYTHONDONTWRITEBYTECODE="1")
    python = Path(sys.executable)
    if not qa:
        runtime = root.parent / "runtime"
        python = runtime / "onnx/bin/python3"
        env["PYTHONPATH"] = str(runtime / "python-libs")
        if active:
            out = subprocess.check_output([root / "run-category", "--version"], env=env, timeout=5)
            require(out.decode().strip() == folder.name, "launcher version mismatch")
    subprocess.run([python, "-B", str(folder / START), "--help"], env=env, cwd=folder,
                   timeout=10, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def current(root):
    link = root / "current"
    require(link.is_symlink(), "current must be a link")
    folder = link.resolve(strict=True)
    revision(folder.name)
    require(folder.parent in (root / "releases", root / "graph-versions"), "foreign release directory")
    return folder


def probe(root, qa):
    folder = current(root)
    info = inspect_release(folder, legacy=folder.parent == root / "releases")
    require(folder.name == info["deploy_sha"], "incorrect release pointer")
    check_runtime(root, folder, qa, active=True)
    return dict(info, healthy=True)


def stage(root, request, qa):
    commit = revision(request["sha"])
    tree = revision(request["tree"])
    version_dir = root / "graph-versions"
    version_dir.mkdir(exist_ok=True)
    require(not version_dir.is_symlink(), "invalid versions directory")
    dest = version_dir / commit
    require(not dest.is_symlink(), "invalid destination")
    expected = dict(deploy_sha=commit, source_tree=tree, graph_sha256=request["digest"])
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=version_dir) as tmp:
            folder = Path(tmp)
            for name, encoded in request["files"].items():
                require(included(name), "invalid archive path")
                path = folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as output:
                    output.write(base64.b64decode(encoded, validate=True))
            for name, target in LINKS.items():
                link = folder / name
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target)
            for name, value in (("SOURCE_COMMIT", commit), ("SOURCE_TREE", tree),
                                ("GRAPH_SHA256", request["digest"])):
                (folder / name).write_text(value + "\n")
            require(inspect_release(folder) == expected, "staged content mismatch")
            check_runtime(root, folder, qa)
            folder.rename(dest)
    require(inspect_release(dest) == expected, "existing release differs")
    return dest


def switch(root, target):
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        link = Path(tmp) / "version"
        link.symlink_to(target)
        os.replace(link, root / "current")


def apply(root, request, qa):
    action = request["action"]
    if action in ("probe", "preflight"):
        if action == "preflight":
            require(os.access(root, os.W_OK), "deployment directory not writable")
        return probe(root, qa)
    require(action in ("deploy", "rollback"), "unknown operation")
    initial = qa and not os.path.lexists(root / "current")
    old = None if initial else current(root)
    journal = root / "graph-history"
    require(not journal.is_symlink(), "invalid receipt directory")
    journal.mkdir(exist_ok=True)
    if action == "rollback":
        require(old and old.name == revision(request["from"]), "current changed")
        last = json.loads((journal / "last.json").read_bytes())
        require(last["deploy_sha"] == old.name, "stale receipt")
        require(last.get("previous"), "no previous release")
        target = root / last["previous"]
        require(target.parent in (root / "releases", root / "graph-versions")
                and target.resolve(strict=True) == target, "invalid rollback target")
        require(revision(target.name) == request["sha"], "rollback must name previous release")
        previous = inspect_release(target, legacy=target.parent == root / "releases")
        require(previous["deploy_sha"] == target.name and previous["source_tree"] == request["tree"]
                and previous["graph_sha256"] == last["previous_digest"] == request["digest"],
                "previous version changed")
        check_runtime(root, target, qa)
        before_digest = last["graph_sha256"]
    else:
        before = {} if initial else probe(root, qa)
        if not qa:
            require(before == request["before"], "release changed since preflight")
        before_digest = before.get("graph_sha256")
        target = stage(root, request, qa)
        if target == old:
            return before
    switch(root, target)
    try:
        after = probe(root, qa)
        require(after["deploy_sha"] == target.name, "activation failed")
        record = dict(after, action=action, previous=str(old.relative_to(root)) if old else None,
                      previous_digest=before_digest, time_ns=time.time_ns())
        receipt = journal / (str(record["time_ns"]) + ".json")
        with receipt.open("x") as out:
            json.dump(record, out, sort_keys=True)
        with tempfile.TemporaryDirectory(dir=journal) as tmp:
            latest = Path(tmp) / "last"
            os.link(receipt, latest)
            os.replace(latest, journal / "last.json")
        return after
    except BaseException:
        if old:
            switch(root, old)
        else:
            (root / "current").unlink()
        raise


def receive(request):
    qa = request["qa"]
    require(type(qa) is bool, "invalid environment")
    if qa:
        root = Path.home() / ".local/share/catforge-graph-qa"
        if request["action"] == "deploy":
            root.mkdir(parents=True, exist_ok=True)
    else:
        root = Path.home() / "deploy"
        require(root == Path(request["directory"]) and root.resolve() == root, "wrong graph target")
    require(not root.is_symlink(), "invalid graph root")
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        mode = fcntl.LOCK_SH if request["action"] in ("probe", "preflight") else fcntl.LOCK_EX
        fcntl.flock(fd, mode | fcntl.LOCK_NB)
        return apply(root, request, qa)
    finally:
        os.close(fd)


if __name__ == "__main__":
    os.umask(0o077)
    try:
        payload = json.load(sys.stdin)
        print(json.dumps(receive(payload)))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        print("graph release check failed:", error if isinstance(error, ReleaseError)
              else type(error).__name__, file=sys.stderr)
        print(json.dumps({"healthy": False, "deploy_sha": None}))
