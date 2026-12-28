"""Prepare immutable metric releases. Do not grant access or approve semantic changes."""
from __future__ import annotations

import copy
import fcntl
import grp
import os
import shutil
import subprocess
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.published import read_current, seal
from tools.metric_graph.release import activate, current
from tools.metric_graph.sources import require

from .engine import bundle, digest, write
from .sources import read


def plans(plan):
    rows = [plan, *plan["additional_categories"]]
    result = {row["category"]: row for row in rows}
    require(len(result) == len(rows), "Duplicate category")
    return result


def atomic(path, value, group=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        if group is not None:
            os.fchown(tmp.fileno(), -1, group)
            os.fchmod(tmp.fileno(), 0o640)
        tmp.write((canonical(value) + "\n").encode())
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def link(path, target):
    tmp = path.with_name(".refresh-" + str(os.getpid()))
    tmp.symlink_to(target)
    os.replace(tmp, path)


def install(src, dst, gid):
    require(not dst.exists(), "Immutable destination already exists")
    with tempfile.TemporaryDirectory(dir=dst.parent) as folder:
        path = Path(folder) / "object"
        if src.is_dir():
            shutil.copytree(src, path, symlinks=True)
        else:
            shutil.copyfile(src, path)
        for entry in [path, *path.rglob("*")]:
            require(not entry.is_symlink(), "Unexpected link")
            if gid is None:
                entry.chmod(0o700 if entry.is_dir() else 0o600)
            else:
                os.chown(entry, -1, gid)
                entry.chmod(0o750 if entry.is_dir() else 0o640)
        path.rename(dst)


def authorize(policy, before, audit, report):
    """Evaluate an independently installed policy; no approval for changes outside its scope."""
    s = audit["summary"]
    require(policy["scope"] == "routine_facts" and policy["review_status"] == "approved"
            and audit["previous"] == report["previous"] == before["event"]
            and report["update"] and not any(report[k] for k in ("lost", "pending", "semantic"))
            and hash_of(s) == audit["audit_sha256"], "No applicable approval")
    old = before["summary"]
    require(s["project_id"] == old["project_id"] and s["category_code"] == old["category_code"]
            and s["category_code"] == report["category"], "Crossed publication scope")
    require(s["roster"] == old["roster"] and s["definitions"] == old["definitions"]
            and s["weeks"][:len(old["weeks"])] == old["weeks"]
            and s["weeks"][-1] == report["through"] and not s["no_units"] and not s["missing"],
            "Unexpected scope or definition change")
    for name in ("scope", "attributes", "manufacturer", "profiles", "identity", "members", "product",
                 "ranks", "voc", "voc_scope"):
        require(s["sources"][name] == old["sources"][name], "Semantic review required: " + name)
    for name in ("market_order", "checker"):
        f = s["sources"][name]
        prev = old["sources"][name]
        require(set(prev["days"]) <= set(f["days"]) and f.get("policy_digest") == prev.get("policy_digest"),
                "Missing days or price policy changed")
    require(not s["weekly"]["quarantined"] and s["weekly"]["groups"] >= old["weekly"]["groups"],
            "Weekly observation lost")
    return dict(action="publish", reviewer=policy["reviewer"], review_status="approved",
                reference=policy["reference"] + " / " + hash_of(policy),
                previous=before["event"], audit_sha256=audit["audit_sha256"])


def stage_graph(site, work, stage, plan, report, gid):
    code = report["category"]
    root = Path(site["graph"]) / code
    before = current(root)
    audit = read(work / "audit.json")
    if report.get("sources"):
        checkpoint = read(Path(site["state"]) / "checkpoint.json")[code]
        require(checkpoint["event"] == before["event"]
                and digest(work / "semantic.json") == checkpoint["semantic"]
                and digest(work / "source-changes.json") == report["sources"],
                "Unapproved profile baseline or source drift")
    if report.get("pending_profiles"):
        require(report.get("sources") and digest(work / "review.json") == report["review"],
                "Missing independent profile review packet")
    decision = authorize(site["approval"], before, audit, report)
    return install_reviewed(root, work, stage, plan, audit, decision, gid)


def install_reviewed(root, work, stage, plan, audit, decision, gid):
    """Install immutable objects only. activate() independently binds the signed audit to the previous event."""
    code = plan["category"]
    before = current(root)
    require(before["event"] == audit["previous"] and code == audit["summary"]["category_code"],
            "Stale or crossed graph approval")
    summary = audit["summary"]
    dest = stage / code
    previous = before["event"]
    (dest / "history").mkdir(parents=True)
    shutil.copytree(root / "history" / previous, dest / "history" / previous)
    shutil.copy2(root / "current.json", dest / "current.json")
    activate(stage, work / "graph", summary, decision, previous, "publish")
    record, files = read_current(stage, code)
    event = record["event"]
    cert = dest / ("verified-" + event + ".json")
    write(cert, seal(record, files))
    del files
    for kind, key in (("objects", summary["manifest_digest"]), ("history", event)):
        if kind == "objects" and (root / kind / key).exists():
            from tools.metric_graph.release import _checked
            _checked(root / kind / key, key)
        else:
            install(dest / kind / key, root / kind / key, gid if kind == "objects" else None)
    install(cert, root / cert.name, gid)
    plan.update(metric_release=str(root / cert.name), metric_release_sha256=digest(cert))
    return event


def filter_peers(graph, own, moved):
    """Project a signed batch without exposing an own-to-own comparison as rivalry."""
    peer = graph.get("peer_increment")
    if not moved or not peer:
        return
    kept, removed = [], []
    outgoing = {k: [] for k in peer["index"]["outgoing"]}
    incoming = {}
    for edge in peer["edges"]:
        a, b = edge["anchor"], edge["peer"]
        if a in own and b in own:
            require(a in moved or b in moved, "Unexpected historical own pair")
            removed.append([a, b])
            continue
        kept.append(edge)
        outgoing[a].append(b)
        incoming.setdefault(b, []).append(a)
    if removed:
        require(min(map(len, outgoing.values())) >= 3, "Insufficient signed peer coverage after promotion")
        graph["peer_increment"] = dict(peer, edges=kept, index=dict(outgoing=outgoing, incoming=incoming),
                                       role_filter=dict(source_sha256=hash_of(peer), excluded=removed,
                                                        reason="both_own", promoted=sorted(moved)))


def project(site, code, spec, stage, index, manifest, *, approved=None, reassigned=()):
    from export import export_weekly

    base = bundle(site, code)
    release = read(base / "release.json")
    grant = copy.deepcopy(release["grant"])
    moved = set(reassigned)
    if moved:
        require(approved and moved <= set(grant["competitors"]) and moved <= set(approved["own"]),
                "Invalid promotion grant")
        grant["own"] = sorted(set(grant["own"]) | moved)
        grant["competitors"] = sorted(set(grant["competitors"]) - moved)
    if release.get("expert_members"):
        for kind in ("own", "competitors"):
            grant[kind] = sorted(set(grant[kind]) - set(release["expert_members"]))
    grant["own"] = sorted(set(grant["own"]) - set(spec.get("supplemental_own", []))
                          - set(spec.get("supplemental_pool_own", [])))
    if spec.get("supplemental_competitors"):
        grant["competitors"] = sorted(set(grant["competitors"]) - set(spec["supplemental_competitors"]))
    dest = stage / ("export-" + code)
    dest.mkdir()
    record = read(spec["metric_release"])
    purchase = current(Path(site["graph"]) / code)["summary"]["sources"]["ranks"]["purchase_manifest"]
    projection = dict(release)
    projection.pop("market_bands_sha256", None)
    weekly = export_weekly(spec, dest, grant, purchase, projection)
    if "market_bands_sha256" in release:
        require(projection.get("market_bands_sha256") == release["market_bands_sha256"],
                "Market band basis changed")
    elif "market_bands_sha256" in projection:
        # Earlier public bundles did not project this approved part of the metric graph.
        reference = read(Path(site["state"]) / "checkpoint.json")[code]
        evidence = read(Path(reference["input"]) / "pool.ev")
        prior = current(Path(site["graph"]) / code)
        require(reference["event"] == prior["event"]
                and hash_of(evidence) == prior["summary"]["supplement_digest"]
                and read(dest / "market-bands.json") == evidence["domain"]["segmentation"],
                "Unbound initial market band basis")
    old, new = (read(where / "metric-weekly.json") for where in (base, dest))
    stable = old["roster"] == new["roster"]
    if approved is not None:
        roster = {r["model_code"]: r for r in new["roster"]}
        stable = (all(roster.get(r["model_code"], {}).get(k) ==
                      (True if k == "own" and r["model_code"] in moved else r[k]) for r in old["roster"]
                      for k in ("model_code", "brand_name", "model_name", "own", "in_pool"))
                  and set(roster) == set(approved["own"] + approved["competitors"]))
    delta = set(map(tuple, old["pool_pairs"])) ^ set(map(tuple, new["pool_pairs"]))
    require(stable and all(a in moved or b in moved for a, b in delta)
            and grant == dict(release["grant"], **(approved or {})), "Grant or purchase direction changed")
    src = index.parent / (code + ".json")
    require(digest(src) == manifest["categories"][code] == release["own_choices_sha256"],
            "Choice edition changed")
    q = read(src)
    require(q["metric_sha256"] == digest(base / "metric-weekly.json")
            and q["choice_sha256"] == digest(base / "choice/review.json")
            and q["approval"] == manifest["approval"], "Unbound prior choices")
    edges = [dict(row, version=record["version"]) for row in q["edges"]]
    graph = dict(q, edges=edges, metric_version=record["version"],
                 metric_release_sha256=spec["metric_release_sha256"], metric_sha256=weekly)
    filter_peers(graph, set(grant["own"]), moved)
    return graph


@contextmanager
def locked(site):
    root = Path(site["graph"])
    with ExitStack() as stack:
        for file in [root / ".ytd-123.lock", *(root / c / ".lock" for c in sorted(site["markets"]))]:
            stream = stack.enter_context(file.open("a"))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def layout(site):
    root = Path(site["graph"])
    app = Path(site["app"])
    plan = read(site["plan"])
    jobs = plans(plan)
    require(jobs.keys() == site["markets"].keys() and plan["category"] == site["primary"],
            "Wrong category scope")
    events = {}
    for c, spec in jobs.items():
        events[c] = current(root / c)["event"]
        require(digest(root / c / "verified.json") == spec["metric_release_sha256"]
                and read(root / c / "verified.json")["event"] == events[c]
                and digest(root / "own-choices/current.json") == spec["own_choices_sha256"]
                and read(bundle(site, c) / "metric-weekly.json")["edition"]["version"]
                == read(root / c / "verified.json")["version"], "Mixed release")
    return dict(plan=plan, events=events, bundle=str((app / "active").resolve(strict=True)),
                choices=os.readlink(root / "own-choices/current.json"))


def service(site, action):
    script = Path(site["app"]) / "releases" / site["revision"] / "ops/activate"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    subprocess.run([str(script), action], env=env, check=True)


def point(site, target, gid):
    root = Path(site["graph"])
    for c, event in target["events"].items():
        cert = "verified-" + event + ".json"
        require(read(root / c / cert)["event"] == event, "Wrong seal")
        atomic(root / c / "current.json", dict(event=event))
        link(root / c / "verified.json", cert)
    link(root / "own-choices/current.json", target["choices"])
    atomic(Path(site["plan"]), target["plan"], gid)
    atomic(Path(site["state"]) / "checkpoint.json", target["checkpoint"])


def restore(site, tx, gid):
    app = Path(site["app"])
    previous = tx["before"]
    after = tx["after"]
    active = str((app / "active").resolve())
    require(read(site["plan"]) in (previous["plan"], after["plan"], tx["pinned"])
            and all(current(Path(site["graph"]) / c)["event"] in (event, after["events"][c])
                    for c, event in previous["events"].items()), "Newer publication, refusing rollback")
    if active != previous["bundle"]:
        require(str((app / "previous").resolve()) == previous["bundle"]
                and active == after.get("bundle", active)
                and all(digest(bundle(site, c) / "metric-weekly.json") == sha
                        for c, sha in tx["weekly"].items()), "MCP advanced independently")
        service(site, "rollback")
    point(site, previous, gid)
    require(layout(site)["bundle"] == previous["bundle"], "Rollback check failed")


def recover(site, manual):
    state = Path(site["state"])
    path = state / ("last.json" if manual else "transaction.json")
    with locked(site):
        tx = read(path)
        if manual:
            require(not (state / "transaction.json").exists() and
                    layout(site)["bundle"] == tx["after"]["bundle"], "Rollback target changed")
        restore(site, tx, grp.getgrnam(site["prices"]["user"]).gr_gid)
        path.rename(tx["path"] + "/reverted.json")
    return "reverted"


def switch(site, tx, gid):
    state = Path(site["state"])
    journal = state / "transaction.json"
    after = tx["after"]
    atomic(journal, tx)
    try:
        atomic(Path(site["plan"]), tx["pinned"], gid)
        service(site, site["revision"])
        after["bundle"] = str((Path(site["app"]) / "active").resolve())
        require(after["bundle"] != tx["before"]["bundle"] and
                all(digest(bundle(site, c) / "metric-weekly.json") == sha
                    and digest(bundle(site, c) / "own-choices.json") == tx["choices"][c]
                    for c, sha in tx["weekly"].items()), "Live MCP projection mismatch")
        from .verify import probe
        import asyncio
        result = asyncio.run(probe(site))
        write(Path(tx["path"]) / "live.json", result)
        point(site, after, gid)
        require(layout(site) == {k: v for k, v in after.items() if k != "checkpoint"}, "Pointer mismatch")
        atomic(journal, tx)
        os.replace(journal, state / "last.json")
    except BaseException:
        restore(site, tx, gid)
        journal.rename(Path(tx["path"]) / "reverted.json")
        raise


def publish(site, path, reports):
    root, state = Path(site["graph"]), Path(site["state"])
    gid = grp.getgrnam(site["prices"]["user"]).gr_gid
    stage = path / "stage"
    choice = stage / "choices"
    choice.mkdir(parents=True)
    before = layout(site)
    checkpoint = state / "checkpoint.json"
    before["checkpoint"] = read(checkpoint) if checkpoint.exists() else {}
    after = copy.deepcopy(before)
    del after["bundle"]
    jobs = plans(after["plan"])
    index = (root / "own-choices/current.json").resolve(strict=True)
    manifest = read(index)
    weekly = {}
    for c, spec in jobs.items():
        report = reports[c]
        require(before["events"][c] == report["previous"], "Stale candidate")
        if report["update"]:
            after["events"][c] = stage_graph(site, path / c, stage, spec, report, gid)
        if report["update"] or c not in after["checkpoint"]:
            after["checkpoint"][c] = dict(event=after["events"][c], input=str(path / c),
                                          semantic=digest(path / c / "semantic.json"))
        graph = project(site, c, spec, stage, index, manifest)
        write(choice / (c + ".json"), graph)
        weekly[c] = graph["metric_sha256"]
        manifest["categories"][c] = digest(choice / (c + ".json"))
    write(choice / "manifest.json", manifest)
    key = "refresh-" + path.name
    install(choice, root / "own-choices" / key, gid)
    after["choices"] = key + "/manifest.json"
    for spec in jobs.values():
        spec.update(own_choices=str(root / "own-choices/current.json"),
                    own_choices_sha256=digest(choice / "manifest.json"))
    pinned = copy.deepcopy(after["plan"])
    for spec in plans(pinned).values():
        spec["own_choices"] = str(root / "own-choices" / after["choices"])
    tx = dict(path=str(path), before=before, after=after, pinned=pinned, weekly=weekly,
              choices=manifest["categories"])
    with locked(site):
        require(layout(site) == {k: v for k, v in before.items() if k != "checkpoint"}
                and (Path(site["app"]) / "active/app/SOURCE_COMMIT").read_text().strip() == site["revision"],
                "Changed during staging")
        switch(site, tx, gid)
