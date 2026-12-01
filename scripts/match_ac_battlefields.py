"""Recompute AC SKU battlefield memberships from source facts and graph snapshots."""

import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile

from ac_battlefields.membership import match_batch
from ac_battlefields.fit import compile_profiles
from ac_battlefields.purchases import purchase_profiles
from ac_battlefields.snapshot import digest, read_json, read_snapshot

ASSETS = Path(__file__).with_name("ac_battlefields")
EVIDENCE_FIELDS = ("sku", "model", "channel", "price", "market", "basis", "source", "reason")


def fingerprints(skus, evidence):
    # Match the reviewed TSV wire format, including BOM and CRLF.
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t")
    writer.writerow(["SKU", "型号", "渠道", "十月均价元", "战场", "证据类型", "来源", "依据"])
    for row in sorted(evidence, key=lambda r: (r["sku"], r["channel"], r["market"])):
        writer.writerow([row[field] for field in EVIDENCE_FIELDS])
    index = "\n".join(k + "\t" + ",".join(sorted(s["markets"])) for k, s in sorted(skus.items())) + "\n"
    return {
        "sku_markets_sha256": hashlib.sha256(index.encode()).hexdigest(),
        "channel_evidence_sha256": hashlib.sha256(stream.getvalue().encode("utf-8-sig")).hexdigest(),
    }


def run(inputs, output, profiles, sku=None, verify=None, fit_policy=None):
    if sku and verify:
        raise ValueError("全量审核清单只能用于完整品类复算")
    rules = read_json(profiles)
    if (rules["project_id"], rules["category_code"]) != ("catforge-test", "AC"):
        raise ValueError("画像项目或品类不符")
    snapshot = read_snapshot(inputs, rules["period"])
    rules_hash = digest(profiles)
    approved = read_json(verify) if verify else None
    # Old signed receipts reproduce the prior eight-column membership contract.
    current = approved is None or "purchases_sha256" in approved["receipt"]
    graph_fit = approved is None or "fit_policy_sha256" in approved["receipt"]
    policy_path = fit_policy or ASSETS / "profile-fit.json"
    catalog = compile_profiles(rules, snapshot.labels, read_json(policy_path)) if graph_fit else None
    skus, evidence = match_batch(snapshot, rules, sku, purchase_evidence=current, catalog=catalog)
    hashes = fingerprints(skus, evidence)
    receipt = dict(
        skus=len(skus),
        covered=sum(bool(s["markets"]) for s in skus.values()),
        sku_markets=sum(len(s["markets"]) for s in skus.values()),
        channel_evidence=len(evidence),
        **hashes,
    )
    if current:
        catalog = catalog or purchase_profiles(rules, snapshot.labels)
        payload = json.dumps(evidence, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        receipt["purchases_sha256"] = hashlib.sha256(payload).hexdigest()
        payload = json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        receipt["purchase_profiles_sha256"] = hashlib.sha256(payload).hexdigest()
    if graph_fit:
        receipt["fit_policy_sha256"] = digest(policy_path)
        all_decisions = json.dumps(skus, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        receipt["decisions_sha256"] = hashlib.sha256(all_decisions).hexdigest()
    if approved:
        if (
            approved["period"] != snapshot.period
            or approved["profiles_sha256"] != rules_hash
            or approved["source_sha256"] != snapshot.source_hashes
        ):
            raise ValueError("输入源、画像或月份与审核版不符")
        if approved["receipt"] != receipt:
            raise ValueError("全量型号归属或逐渠道证据与审核版不同: " + json.dumps(receipt))
    result = {
        **{k: rules[k] for k in ("project_id", "category_code", "period", "version")},
        "review_status": "matches_reviewed_batch" if verify else "candidate",
        "source_sha256": snapshot.source_hashes,
        "profiles_sha256": rules_hash,
        "entry_contract": "ac-graph-fit-v1" if graph_fit else ("ac-purchases-v1" if current else "legacy"),
        **({"purchase_profiles": catalog} if current else {}),
        "receipt": receipt,
        "skus": skus,
        "evidence": evidence,
    }
    # Publish a complete result on success; failed validation leaves the previous file intact.
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False, mode="w", encoding="utf-8") as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, output)
    finally:
        tmp.unlink(missing_ok=True)
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--inputs",
        type=Path,
        required=True,
        help="Paths to three source CSVs, three graph snapshots and model supplements",
    )
    parser.add_argument("--profiles", type=Path, default=ASSETS / "profiles.json")
    parser.add_argument("--fit-policy", type=Path, default=ASSETS / "profile-fit.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sku", help="One SKU; channel quartiles still use the complete cohort")
    parser.add_argument(
        "--verify", type=Path, help="Compare all computed memberships and evidence with an approved receipt"
    )
    args = parser.parse_args()
    print(json.dumps(run(args.inputs, args.output, args.profiles, args.sku, args.verify, args.fit_policy), ensure_ascii=False))
