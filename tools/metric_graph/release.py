"""Read-only impact report and review-gated, per-category activation of independent packages."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from .bindings import read_receipt
from .evidence import Evidence
from .graph import SIGNATURES
from .indicators import SPECS
from .package import verify, write_package
from .sources import configuration, read_extract, require

WEEKLY = sorted(SIGNATURES)
OUTPUTS = {
    "scope": [*WEEKLY, "sku_identity"], "attributes": [*WEEKLY, "sku_identity"],
    "retail": WEEKLY, "manufacturer": ["claim"], "members": ["market_coverage"],
    "product": ["product_group"], "ranks": ["directed_choice"], "voc": ["feedback"],
    "voc_scope": ["feedback"], "identity": ["official_price"], "market_order": ["own_listing"],
    "checker": ["competitor_listing"], "tools": ["tool_bindings"], "inventory": ["sku_availability"],
}


def _source(rows, cutoff):
    return dict(digest=hash_of(rows), rows=len(rows), cutoff=cutoff)


def audit(result, frozen, report):
    manifest, nodes, edges, ledger = result
    sources = dict(report.get("sources", {}))
    for key, rows, field in (("scope", frozen.roster, "imported_at"), ("attributes", frozen.attributes, "write_time")):
        sources[key] = _source(rows, max((r[field] for r in rows if r[field]), default=None))
    sources["retail"] = _source(frozen.retail, max((r["week"] for r in ledger), default=None))
    sources["retail"]["requested_weeks"] = frozen.weeks
    sources["tools"] = _source([n["data"] for n in nodes if n["kind"] == "tool"
                                and n["data"]["status"] != "not_observed"], None)
    definitions = {n["id"]: n["data"]["digest"] for n in nodes if n["kind"] == "definition"}
    available = {key: sorted({n["data"]["sku"] for n in nodes if n["kind"] == "listing"
                              and n["data"]["source"] == key and not n["data"]["conflicting_quotes"]
                              and (n["data"]["page_cny"] or n["data"]["monitored_hand_cny"])})
                 for key in ("checker", "market_order")}
    weekly = {r["sku"] for r in ledger if r["units"] is not None}
    roster = {r["model_code"]: [r["own"], r["in_pool"]] for r in frozen.roster}
    missing = {k: OUTPUTS[k] for k in OUTPUTS if not sources.get(k, {}).get("rows")}
    if "pool" in report:
        for key in ("voc", "voc_scope"):
            missing.pop(key, None)
        sources["profiles"] = _source([n["data"] for n in nodes if n["kind"] == "profile"],
                                      max(n["data"]["period"] for n in nodes if n["kind"] == "profile"))
    gaps = Counter(r["reason"] for r in report.get("gaps", []))
    return dict(project_id=manifest["project_id"], category_code=manifest["category_code"],
                batch_id=manifest["batch_id"], manifest_digest=hash_of(manifest), sources=sources,
                supplement_digest=manifest.get("supplement_digest"),
                definitions=definitions, roster=roster, no_units=sorted(roster.keys() - weekly),
                missing=missing, exceptions=dict(gaps), price_skus=available,
                weeks=manifest["weeks"], weekly=manifest["weekly"], identities=manifest["identities"],
                domain=report.get("domain"), voc_skus=report.get("voc_skus", 0), daily=report.get("daily", {}))


def changes(before, after):
    require(all(before[k] == after[k] for k in ("project_id", "category_code")), "Mismatched release scope")
    old, new = before["definitions"], after["definitions"]
    require(all(old[k] == new[k] for k in old.keys() & new.keys()), "Definition change needs a new version")
    prior, current = before["sources"], after["sources"]
    changed = sorted(k for k in current.keys() | prior.keys() if prior.get(k) != current.get(k))
    impacted = {name for k in changed for name in OUTPUTS.get(k, [k])}
    if "profiles" in current or "profiles" in prior:
        for spec in SPECS:
            if set(changed) & {"scope", "profiles", *spec.sources} or set(spec.dependencies) & impacted or old != new:
                impacted.add(spec.code)
    if old != new:
        impacted.update(WEEKLY)
    left, right = before["roster"], after["roster"]
    return dict(sources=changed, outputs=sorted(impacted), added=sorted(right.keys() - left.keys()),
                removed=sorted(left.keys() - right.keys()),
                flags=sorted(k for k in left.keys() & right.keys() if left[k] != right[k]))


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _checked(folder, manifest_digest):
    require(not folder.is_symlink(), "Linked release directory")
    manifest = json.loads((folder/"manifest.json").read_bytes())
    require(hash_of(manifest) == manifest_digest, "Manifest changed")
    expected = manifest["files"]
    require({p.name for p in folder.iterdir()} == set(expected) | {"manifest.json"}, "Unexpected release entry")
    files = {}
    for path in folder.iterdir():
        require(path.is_file() and not path.is_symlink(), "Invalid release entry")
        data = path.read_bytes()
        if path.name != "manifest.json":
            require(_sha(data) == expected[path.name], "File changed since review")
        files[path.name] = data
    return files


def current(root):
    pointer = root/"current.json"
    if not pointer.exists():
        require(not pointer.is_symlink(), "Broken pointer")
        return None
    require(not pointer.is_symlink(), "Linked pointer")
    record = json.loads(pointer.read_bytes())
    require(re.fullmatch("[a-f0-9]{64}", record["event"]), "Invalid event")
    history = json.loads((root/"history"/record["event"]/"event.json").read_bytes())
    require(hash_of(history) == record["event"], "Invalid event history")
    return dict(history, event=record["event"])


def activate(root, folder, summary, approval, expected, action):
    """Caller supplies a verified summary and independent approval, never synthesized by the builder."""
    require(action in ("publish", "rollback"), "Invalid action")
    require(re.fullmatch("[a-f0-9]{64}", summary["manifest_digest"])
            and configuration(summary["category_code"]).project == summary["project_id"], "Invalid release scope")
    require(approval["action"] == action and approval["review_status"] == "approved"
            and approval["audit_sha256"] == hash_of(summary) and approval["previous"] == expected
            and approval["reviewer"].strip() and approval["reference"].strip(), "Review does not bind this release")
    root = root / summary["category_code"]
    root.mkdir(exist_ok=True, parents=True)
    with (root/".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        old = current(root)
        require((old["event"] if old else None) == expected, "Stale release pointer")
        digest = summary["manifest_digest"]
        target = root/"objects"/digest
        diff = changes(old["summary"], summary) if old else None
        if old:
            require(old["summary"]["manifest_digest"] != digest, "Already current")
        if action == "rollback":
            require(old and old["previous_manifest"] == digest, "Rollback must select the previous release")
        files = _checked(folder, digest)
        if not target.exists():
            require(action == "publish", "Rollback package is absent")
            write_package(target, files)
        require(_checked(target, digest) == files, "Stored package differs")
        history = dict(summary=summary, previous=expected, approval=approval, action=action, changes=diff,
                       previous_manifest=old["summary"]["manifest_digest"] if old else None,
                       recorded_at=datetime.now(timezone.utc).isoformat())
        event = hash_of(history)
        write_package(root/"history"/event, {"event.json": canonical(history).encode()})
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            pending = Path(tmp)/"current.json"
            pending.write_text(canonical(dict(event=event)) + "\n")
            os.replace(pending, root/"current.json")
        return event


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "publish", "rollback"))
    parser.add_argument("--category", required=True)
    for name in ("input", "out", "receipt", "evidence", "approval", "store", "compare"):
        parser.add_argument("--"+name, type=Path, required=name in ("input", "out"))
    parser.add_argument("--receipt-sha256")
    parser.add_argument("--approval-sha256")
    args = parser.parse_args(argv)
    cfg = configuration(args.category)
    frozen = read_extract(args.input, cfg)
    capture = read_receipt(args.receipt, args.receipt_sha256)
    evidence = Evidence.read(args.evidence)
    result = verify(args.out, cfg, frozen, capture, evidence)
    report = json.loads((args.out/"evidence.json").read_bytes()) if evidence else {}
    summary = audit(result, frozen, report)
    if args.action == "audit":
        diff = changes(json.loads(args.compare.read_bytes())["summary"], summary) if args.compare else None
        print(canonical(dict(summary=summary, audit_sha256=hash_of(summary), changes=diff)))
        return
    require(args.store and args.approval and args.approval_sha256, "Require a pinned approval and store")
    raw = args.approval.read_bytes()
    require(_sha(raw) == args.approval_sha256, "Approval file changed")
    approval = json.loads(raw)
    event = activate(args.store, args.out, summary, approval, approval["previous"], args.action)
    print(canonical(dict(event=event)))


if __name__ == "__main__":
    main()
