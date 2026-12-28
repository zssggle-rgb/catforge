"""Prepare expanded releases in a private shadow directory, without moving a pointer."""
import copy
from pathlib import Path
import shutil

from tools.fact_graph.review import hash_of
from tools.metric_graph.published import read_current, seal
from tools.metric_graph.release import activate, current
from tools.metric_graph.sources import require
from . import engine, release
from .engine import digest, write
from .expert_switch import pin
from .sources import read


def recheck(root, work, rule):
    audit = read(work / "audit.json")
    report = read(work / "report.json")
    prior = current(root)
    cfg = engine.configuration(work.name)
    raw = engine.read_extract(work / "input.jsonl", cfg)
    evidence = engine.Evidence.read(work / "pool.ev")
    result = engine.verify(work / "graph", cfg, raw, read(work / "sdk.json"), evidence)
    summary = engine.audit(result, raw, read(work / "graph/evidence.json"))
    delta = engine.changes(prior["summary"], summary)
    require(rule["scope"] == "checked_category" and rule["reference"].strip()
            and rule["review_status"] == "approved" and work.name in rule["categories"]
            and report["previous"] == audit["previous"] == prior["event"]
            and delta == audit["changes"] and not delta["removed"]
            and delta["flags"] == report.get("reassigned", [])
            and all(prior["summary"]["roster"][s] == [False, True] and summary["roster"][s] == [True, True]
                    for s in delta["flags"])
            and delta["added"] == report["added"] and not summary["weekly"]["quarantined"]
            and summary == audit["summary"] and hash_of(summary) == audit["audit_sha256"]
            and not summary["missing"] and not summary["no_units"]
            and summary["weeks"] == prior["summary"]["weeks"]
            and all(r["units"] is not None and r["revenue"] is not None for r in result[3]),
            "Invalid category scope or ledger proof")
    return summary, dict(action="publish", reviewer="category_stage.recheck", review_status="approved",
                         reference=rule["reference"] + " / " + hash_of([rule, report]),
                         previous=prior["event"], audit_sha256=audit["audit_sha256"])


def metric(site, work, stage, spec, rule):
    code = work.name
    src = Path(site["graph"]) / code
    summary, decision = recheck(src, work, rule)
    old = decision["previous"]
    dest = stage / code
    shutil.copytree(src / "history" / old, dest / "history" / old)
    shutil.copyfile(src / "current.json", dest / "current.json")
    activate(stage, work / "graph", summary, decision, old, "publish")
    record, files = read_current(stage, code)
    cert = dest / ("verified-" + record["event"] + ".json")
    write(cert, seal(record, files))
    spec.update(metric_release=str(cert), metric_release_sha256=digest(cert))
    return record["event"]


def expand(spec, previous, report):
    added = set(report["added"])
    moved = set(report.get("reassigned", []))
    require(moved <= set(previous["competitors"]) and moved <= set(report["grant"]["own"])
            and not added.intersection(previous["own"] + previous["competitors"]), "Unexpected role change")
    extra = set(spec.get("supplemental_competitors", []))
    if extra & moved:
        spec["supplemental_competitors"] = sorted(extra - moved)
        spec["supplemental_pool_own"] = sorted(set(spec.get("supplemental_pool_own", [])) | (extra & moved))
    expert = spec.get("expert_members", {})
    promoted = set(expert.get("competitors", [])) & moved
    original = moved - extra - promoted
    if original:
        spec["promoted_candidates"] = sorted(set(spec.get("promoted_candidates", [])) | original)
    members = {}
    for k in ("own", "competitors"):
        new = set(report["grant"][k])
        old = (set(previous[k]) | moved) if k == "own" else (set(previous[k]) - moved)
        require(old <= new and new - old == new & added, "Grant reassignment")
        prior = set(expert.get(k, []))
        members[k] = sorted(((prior | promoted) if k == "own" else (prior - promoted)) | (new - old))
    require(not set(members["own"]) & set(members["competitors"])
            and added <= set(members["own"] + members["competitors"]), "Overlapping roles")
    if any(members.values()):
        spec["expert_members"] = members


def prepare(site, policy, work, run, codes):
    stage = run / "stage"
    choices = stage / "choices"
    choices.mkdir(parents=True)
    before = release.layout(site)
    before["checkpoint"] = read(Path(site["state"]) / "checkpoint.json")
    after = copy.deepcopy(before)
    jobs = release.plans(after["plan"])
    root = Path(site["graph"])
    index = (root / "own-choices/current.json").resolve(strict=True)
    manifest = read(index)
    bundle = run / "bundle"
    shutil.copytree(before["bundle"], bundle, symlinks=True, ignore=shutil.ignore_patterns("app"))
    for code in sorted(codes):
        folder = work / code
        spec = jobs[code]
        report = read(folder / "report.json")
        event = metric(site, folder, stage, spec, policy["category_refresh"])
        after["events"][code] = event
        after["checkpoint"][code] = dict(event=event, input=str(folder), semantic=digest(folder / "semantic.json"))
        dest = bundle / ("" if code == site["primary"] else code)
        data = read(dest / "release.json")
        expand(spec, data["grant"], report)
        q = release.project(site, code, spec, stage, index, manifest, approved=report["grant"],
                            reassigned=report.get("reassigned", []))
        write(choices / (code + ".json"), q)
        write(dest / "own-choices.json", q)
        shutil.copyfile(stage / ("export-" + code) / "metric-weekly.json", dest / "metric-weekly.json")
        data["grant"].update(report["grant"])
        for k in ("supplemental_competitors", "supplemental_pool_own"):
            if k in spec:
                data[k] = spec[k]
        if "expert_members" in spec:
            data["expert_members"] = sorted(sum(spec["expert_members"].values(), []))
        data.update(metric_weekly_sha256=q["metric_sha256"], own_choices_sha256=digest(dest / "own-choices.json"))
        manifest["categories"][code] = data["own_choices_sha256"]
        if "peer_increment" in q:
            refresh_peer_digest(manifest, code, q["peer_increment"])
        write(dest / "release.json", data)
        spec["metric_release"] = str(root / code / Path(spec["metric_release"]).name)
        print("Staged", code, event, flush=True)
    primary = read(bundle / "release.json")
    for code in jobs:
        if code not in codes:
            shutil.copyfile(index.parent / (code + ".json"), choices / (code + ".json"))
        require(digest(choices / (code + ".json")) == manifest["categories"][code], "Choice manifest drift")
        if code != site["primary"]:
            primary["category_releases"][code] = digest(bundle / code / "release.json")
    write(bundle / "release.json", primary)
    write(choices / "manifest.json", manifest)
    after["choices"] = "category-" + run.name + "/manifest.json"
    for spec in jobs.values():
        spec.update(own_choices=str(root / "own-choices/current.json"), own_choices_sha256=digest(choices / "manifest.json"))
    write(run / "layout.json", dict(before=before, after=after, codes=sorted(codes)))


def refresh_peer_digest(manifest, code, peer):
    from tools.fact_graph.review import hash_of
    previous = manifest["peer_hashes"][code]
    checksum = hash_of(peer)
    if checksum != previous:
        change = peer["role_filter"]
        require(change["source_sha256"] == previous and change["reason"] == "both_own"
                and change["excluded"] and change["promoted"], "Unbound role projection")
        manifest["peer_hashes"][code] = checksum


def refs(site, run, plan, tx):
    plan = copy.deepcopy(plan)
    for code, record in plan["categories"].items():
        record["release"] = pin(run / "bundle" / ("" if code == site["primary"] else code) / "release.json")
        if code in tx["codes"]:
            event = tx["after"]["events"][code]
            record["metric"] = pin(run / "stage" / code / ("verified-" + event + ".json"))
    return plan
