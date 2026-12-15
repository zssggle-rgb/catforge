"""Read back the current, audited graph or emit an MCP export seal next to its objects directory."""
import argparse
import hashlib
import json
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from .graph import trace
from .indicators import SPECS
from .release import _checked, current
from .sources import configuration, require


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--category", required=True)
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--seal", action="store_true")
    actions.add_argument("--metric")
    parser.add_argument("--where", action="append", default=[])
    args = parser.parse_args(argv)
    record, files = read_current(args.store, args.category)
    if args.seal:
        print(canonical(seal(record, files)))
    else:
        filters = dict(field.split("=", 1) for field in args.where)
        print(canonical(dict(event=record["event"], version=record["summary"]["batch_id"],
                             **read_metric(files, args.metric, filters))))


if __name__ == "__main__":
    main()
