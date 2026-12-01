"""Build a single reviewable AC audience taxonomy and verify coverage after filtering."""

import argparse
import csv
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from ac_audience_review import SCOPE, digest, write_json
from audit_ac_dimensions import infer_profiles, read_profile_rules, statements


def build_segments(source, rules_file, period, min_skus=10, expected_skus=None):
    if min_skus < 1 or not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period):
        raise ValueError("Expected a positive threshold and YYYY-MM period")
    rules = read_profile_rules(rules_file)
    if not rules or len({r["label"] for r in rules}) != len(rules):
        raise ValueError("Audience labels must be nonempty and unique")
    explicit_context = {r["code"] for r in rules if r.get("explicit_context") is True}
    members = defaultdict(set)
    seen_skus, seen_ids, rows = set(), set(), []
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for record in csv.DictReader(stream):
            sku, row_id = record["型号编码"], record["原表行ID"]
            if record["期次"] != period or not re.fullmatch(r"AC[0-9]+", sku):
                raise ValueError(f"Unexpected SKU or period: {sku!r}")
            if sku in seen_skus or row_id in seen_ids or row_id.strip() in ("", "-"):
                raise ValueError(f"Duplicate or missing source key for {sku}")
            seen_skus.add(sku)
            seen_ids.add(row_id)
            raw = statements(record)
            target = [r for r in raw if r[0] == 3]
            selling = [r for r in raw if r[0] != 3]
            matches = infer_profiles(rules, target, selling, row_id)
            for match in matches:
                members[match["code"]].add(sku)
            rows.append({"sku": sku, "brand": record["品牌"], "model": record["型号"],
                         "raw_row_id": row_id, "memberships": matches})
    if not rows or (expected_skus is not None and len(rows) != expected_skus):
        raise ValueError(f"Unexpected input size: {len(rows)} SKU")

    eligible = {code for code, skus in members.items() if len(skus) >= min_skus}
    display_counts, uncovered = Counter(), []
    for row in rows:
        # infer_profiles already orders target mentions. Stable sorting preserves that final tie-break.
        matches = [m for m in row["memberships"] if m["code"] in eligible]
        matches.sort(key=lambda m: (m["code"] not in explicit_context,
                                    int(m["claim_evidence"]["evidence_id"].rsplit(":slot", 1)[1])))
        row["memberships"] = matches
        row["display_code"] = matches[0]["code"] if matches else None
        if matches:
            display_counts[row["display_code"]] += 1
        else:
            uncovered.append(row["sku"])
    segments = [{"code": r["code"], "label": r["label"], "definition": r["reason"],
                 **({"label_note": r["label_note"]} if "label_note" in r else {}),
                 "sku_count": len(members[r["code"]]), "display_count": display_counts[r["code"]]}
                for r in rules if r["code"] in eligible]
    segments.sort(key=lambda r: (-r["sku_count"], r["code"]))
    return {**SCOPE, "version": "ac-single-level-audiences-v1", "period": period,
            "source_sha256": digest(source), "rules_sha256": digest(rules_file), "min_skus": min_skus,
            "sku_count": len(rows), "covered_skus": len(rows) - len(uncovered), "uncovered_skus": uncovered,
            "segments": segments, "rows": sorted(rows, key=lambda r: r["sku"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "rules", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--period", required=True)
    parser.add_argument("--min-skus", type=int, default=10)
    parser.add_argument("--expect-skus", type=int)
    args = parser.parse_args()
    result = build_segments(args.source, args.rules, args.period, args.min_skus, args.expect_skus)
    write_json(args.out, result)
    print(json.dumps({k: result[k] for k in ("sku_count", "covered_skus", "uncovered_skus", "segments")},
                     ensure_ascii=False))
    if result["uncovered_skus"]:
        raise SystemExit("Visible segments do not cover the full batch; inspect uncovered_skus")


if __name__ == "__main__":
    main()
