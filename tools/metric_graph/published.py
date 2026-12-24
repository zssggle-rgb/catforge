"""Read back the current, audited graph or emit an MCP export seal next to its objects directory."""
import argparse
import hashlib
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from .graph import trace
from .indicators import SPECS
from .release import _checked, current
from .sources import configuration, eligible_peer, identities, read_extract, require, year_to_date
from .weekly import observations


def read_current(root: Path, category: str):
    cfg = configuration(category)
    directory = root / category
    record = current(directory)
    require(record is not None, "No active release")
    summary = record["summary"]
    require(record["approval"]["audit_sha256"] == hash_of(summary)
            and record["approval"]["review_status"] == "approved"
            and (summary["project_id"], summary["category_code"]) == (cfg.project, category), "Wrong release")
    digest = summary["manifest_digest"]
    files = _checked(directory / "objects" / digest, digest)
    manifest = json.loads(files["manifest.json"])
    require("pool" in manifest and manifest["batch_id"] == summary["batch_id"], "Missing pool release")
    require(current(directory)["event"] == record["event"], "Release changed during read")
    return record, files


def seal(record, files):
    summary = record["summary"]
    m = json.loads(files["manifest.json"])
    source = summary["sources"]["ranks"]
    directory = "objects/" + summary["manifest_digest"]
    require(source["purchase_manifest"] == m["purchase_manifest"], "Wrong purchase version")
    return dict(purpose="metric_graph_release", status="verified", project_id=m["project_id"],
                category_code=m["category_code"], instance=source["brain_id"], source_id=source["source_id"],
                version=m["batch_id"], publication=dict(metrics=directory), weeks=m["weeks"],
                input_sha256=m["input_sha256"], metrics=dict(weekly=m["weekly"]), event=record["event"],
                audit_sha256=hash_of(summary),
                files={directory + "/" + k: hashlib.sha256(v).hexdigest() for k, v in files.items()})


def read_metric(files, metric, filters):
    nodes, edges = ([json.loads(line) for line in files[key + ".jsonl"].splitlines()]
                    for key in ("nodes", "edges"))
    lineage = trace(nodes, edges, "metric:" + metric)
    spec = next((s for s in SPECS if s.code == metric), None)
    require(spec, "For base metrics use reconciliation.jsonl or the registered tool path")
    matches = []
    for line in files["measures.jsonl"].splitlines():
        r = json.loads(line)
        if r["family"] == spec.output and all(r["keys"].get(k) == v for k, v in filters.items()):
            matches.append(dict(keys=r["keys"], value=r["values"][metric], coverage=r["coverage"],
                                evidence_id=r["evidence_id"], evidence=r["evidence"]))
    return dict(lineage=lineage, observations=matches, matches=len(matches))


def _peer_index(group, members, rows, versions):
    extra = group["peer_increment"]
    approval = extra["approval"]
    require(extra["schema"] == "peer-purchase-v1" and extra["scope"] == group["scope"]
            and approval["decision"] == "approved" and approval["reference"].strip()
            and approval["relations_sha256"] and approval["report_sha256"], "Unapproved peer graph")
    stamp = versions["peer_choices"] = hash_of(extra)
    outgoing, incoming = {}, {}
    for edge in extra["edges"]:
        a, b = edge["anchor"], edge["peer"]
        require(a != b and (a, b) not in rows and a in members and members[a]["in_pool"] is True
                and (eligible_peer(members[a]) or members[a]["own"] is True)
                and b in members and (members[b]["own"] is True or eligible_peer(members[b]))
                and not (members[a]["own"] and members[b]["own"])
                and members[a]["brand_name"] != members[b]["brand_name"]
                and edge["version"] == extra["version"] and all(edge[k] == v for k, v in group["scope"].items())
                and all(edge["sources"][side]["model"] == members[k]["model_name"]
                        and edge["sources"][side]["sku"] == k for side, k in (("anchor", a), ("peer", b))),
                "Invalid peer relationship")
        rows[a, b] = dict(edge, evidence_id=f"{stamp}/{a}/{b}", review_status="已批准发布",
                          approval=approval["reference"])
        outgoing.setdefault(a, []).append(b)
        incoming.setdefault(b, []).append(a)
    require(outgoing and min(map(len, outgoing.values())) >= 3
            and extra["index"] == dict(outgoing=outgoing, incoming=incoming), "Invalid peer index")


def choice_index(root, category, record, files):
    """Read both directions of the base graph and its approved incremental releases."""
    versions = {"metric_event": record["event"]}
    rows = {}
    members = {r["model_code"]: r for r in map(json.loads, files["roster.jsonl"].splitlines())}
    for node in map(json.loads, files["nodes.jsonl"].splitlines()):
        if node["kind"] == "choice":
            row = node["data"]
            left, right = members.get(row["anchor"]), members.get(row["peer"])
            if left and right and (eligible_peer(right) or (eligible_peer(left) and right["own"] is True)):
                rows[row["anchor"], row["peer"]] = row
    pointer = root / "own-choices" / "current.json"
    if pointer.exists() or pointer.is_symlink():
        path = pointer.resolve(strict=True)
        manifest = json.loads(path.read_bytes())
        raw = (path.parent / (category + ".json")).read_bytes()
        stamp = hashlib.sha256(raw).hexdigest()
        group = json.loads(raw)
        require(manifest["categories"][category] == stamp and group["schema"] == "own-purchase-v1"
                and group["scope"]["category_code"] == category and group["approval"] == manifest["approval"]
                and group["status"] == group["approval"]["decision"] == manifest["status"] == "approved"
                and group["metric_version"] == record["summary"]["batch_id"]
                and group["metric_release_sha256"] == hashlib.sha256(
                    (root / category / "verified.json").read_bytes()).hexdigest(), "Stale or unapproved choice graph")
        if "peer_increment" in group:
            extra = group["peer_increment"]
            require(manifest["peer_hashes"][category] == hash_of(extra)
                    and manifest["peer_approval"] == extra["approval"], "Changed peer batch")
            own = {k: v for k, v in group.items() if k != "peer_increment"}
            stamp = hashlib.sha256((canonical(own) + "\n").encode()).hexdigest()
            _peer_index(group, members, rows, versions)
        else:
            require(category not in manifest.get("peer_hashes", {}), "Missing peer batch")
        versions["own_choices"] = stamp
        outgoing, incoming = {}, {}
        for detail in group["edges"]:
            a, b = detail["anchor"], detail["peer"]
            require((a, b) not in rows and members[a]["own"] is True and members[a]["in_pool"] is False
                    and members[b]["own"] is False and members[b]["in_pool"] is True
                    and detail["version"] == group["metric_version"]
                    and all(detail[k] == v for k, v in group["scope"].items()), "Invalid added choice")
            rows[a, b] = dict(detail, evidence_id=stamp + "/" + a + "/" + b,
                              review_status="已批准发布", approval=group["approval"]["reference"])
            outgoing.setdefault(a, []).append(b)
            incoming.setdefault(b, []).append(a)
        require(group["index"] == dict(outgoing=outgoing, incoming=incoming) and outgoing
                and min(map(len, outgoing.values())) >= 3 and pointer.resolve(strict=True) == path,
                "Invalid choice index")
    require(current(root / category)["event"] == record["event"], "Release changed during read")
    return versions, rows


def common_weeks(cfg, frozen, files, pairs):
    """Project current, approved own-to-competitor pairs onto a separate, reconciled YTD extract."""
    require(frozen.weeks == year_to_date(frozen.weeks[-1]), "Expected continuous weeks from week one")
    members = {r["model_code"]: r for r in map(json.loads, files["roster.jsonl"].splitlines())}
    roster = identities(frozen)
    keys = ("project_id", "category_code", "version", "own", "in_pool", "brand_name", "model_name")
    require(all(s in roster and roster[s]["status"] == "matched" and
                all(roster[s][k] == r[k] for k in keys) for s, r in members.items()), "Annual roster changed")
    _, ledger, _ = observations(cfg, frozen, roster)
    reported = defaultdict(set)
    for row in ledger:
        if row["sku"] in members and row["units"] is not None and Decimal(row["units"]) > 0:
            reported[row["sku"]].add((row["week"], row["channel"]))
    results = []
    for (a, b), pair in sorted(pairs.items()):
        if a not in members or members[a]["own"] is not True or not eligible_peer(members.get(b)):
            continue
        common = reported[a] & reported[b]
        channels = defaultdict(list)
        for w, channel in sorted(common):
            channels[channel].append(w)
        results.append(dict(anchor=a, peer=b, evidence_id=pair["evidence_id"], channels=dict(channels),
                            common_positive_weeks=len({w for w, _ in common})))
    return dict(project_id=cfg.project, category_code=cfg.category, input_sha256=frozen.digest,
                weeks=frozen.weeks, basis="current_pairs_retrospective", pairs=results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--category", required=True)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--seal", action="store_true")
    actions.add_argument("--metric")
    actions.add_argument("--choices", metavar="SKU")
    actions.add_argument("--year-coverage", type=Path, metavar="ANNUAL_INPUT")
    parser.add_argument("--where", action="append", default=[])
    args = parser.parse_args(argv)
    record, files = read_current(args.store, args.category)
    if args.seal:
        print(canonical(seal(record, files)))
    elif args.year_coverage:
        cfg = configuration(args.category)
        frozen = read_extract(args.year_coverage, cfg)
        versions, pairs = choice_index(args.store, args.category, record, files)
        print(canonical(dict(versions=versions, **common_weeks(cfg, frozen, files, pairs))))
    elif args.choices:
        versions, pairs = choice_index(args.store, args.category, record, files)
        print(canonical(dict(versions=versions, sku=args.choices,
                             outgoing=[v for (a, _), v in pairs.items() if a == args.choices],
                             incoming=[v for (_, b), v in pairs.items() if b == args.choices])))
    else:
        filters = dict(field.split("=", 1) for field in args.where)
        print(canonical(dict(event=record["event"], version=record["summary"]["batch_id"],
                             **read_metric(files, args.metric, filters))))


if __name__ == "__main__":
    main()
