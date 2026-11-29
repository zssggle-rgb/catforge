"""Rebuild AC audience memberships using only the manufacturer's target statements."""

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re

from ac_audience_review import SLOT_FIELDS, SCOPE, digest, write_json
from audit_ac_dimensions import profile_evidence


VERSION = "ac-slot3-memberships-v1"


def rebuild_memberships(source: Path, rules_file: Path, baseline: Path) -> dict:
    old = json.loads(baseline.read_text(encoding="utf-8"))
    definitions = json.loads(rules_file.read_text(encoding="utf-8"))
    period = old["period"]
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period) or old["index"] != f"analysis/ac-audiences-{period}":
        raise ValueError("Expected an AC monthly audience manifest")
    groups = {d["code"]: d for d in definitions}
    if not groups or len(groups) != len(definitions) or groups.keys() != old["segments"].keys():
        raise ValueError("Audience dictionary must match the approved segment codes")
    expressions = {}
    for code, d in groups.items():
        if not re.fullmatch(r"AC-SEG-[A-Z0-9-]+", code) or d["label"] != old["segments"][code]["label"]:
            raise ValueError(f"Audience identity mismatch: {code}")
        expressions[code] = [re.compile(term) for term in d["patterns"]]
        if not expressions[code] or any(expr.search("") for expr in expressions[code]):
            raise ValueError(f"Empty slot3 expression: {code}")

    rows, target_inputs = {}, {}
    row_ids = set()
    counts, display_counts = Counter(), Counter()
    with source.open(encoding="utf-8-sig", newline="") as stream:
        for raw in csv.DictReader(stream):
            sku, row_id = raw["型号编码"], raw["原表行ID"]
            if (not re.fullmatch(r"AC[0-9]+", sku) or sku in rows or raw["期次"] != period
                    or not re.fullmatch(r"[0-9]+", row_id) or row_id in row_ids):
                raise ValueError(f"Unexpected or duplicate source key: {sku}")
            row_ids.add(row_id)
            targets = [(3, field, raw[field]) for field in SLOT_FIELDS]
            target_inputs[sku] = [row_id, *(text for _, _, text in targets)]
            hits = []
            for code, patterns in expressions.items():
                for pattern in patterns:
                    cue = profile_evidence(targets, pattern, row_id)
                    if cue:
                        hits.append({**cue, "code": code, "label": groups[code]["label"],
                                     "method": "manufacturer_slot3", "confidence": "matched_target_text"})
                        counts[code] += 1
                        break
            hits.sort(key=lambda h: (not groups[h["code"]].get("explicit_context", False),
                                     SLOT_FIELDS.index(h["field"]), h["start"], h["code"]))
            display = hits[0]["code"] if hits else None
            if display:
                display_counts[display] += 1
            rows[sku] = {"sku": sku, "brand": raw["品牌"], "model": raw["型号"], "raw_row_id": row_id,
                         "target_statement": " / ".join(dict.fromkeys(t for _, _, t in targets if t.strip() not in ("", "-"))),
                         "memberships": hits, "display_code": display}
    if not rows or rows.keys() != old["skus"].keys() or len(rows) != old["sku_count"]:
        raise ValueError("Old and new SKU cohorts differ")
    segments, changes = [], {}
    for code, group in groups.items():
        previous = {sku for sku, codes in old["skus"].items() if code in codes}
        if len(previous) != old["segments"][code]["sku_count"]:
            raise ValueError(f"Baseline membership count mismatch: {code}")
        current = {sku for sku, row in rows.items() if any(h["code"] == code for h in row["memberships"])}
        changes[code] = {"old": len(previous), "new": len(current), "added": sorted(current - previous),
                         "removed": sorted(previous - current)}
        segments.append({"code": code, "label": group["label"], "label_note": group["label_note"],
                         "definition": group["definition"], "sku_count": counts[code],
                         "display_count": display_counts[code]})
    if sum(item["old"] for item in changes.values()) != old["membership_count"]:
        raise ValueError("Baseline membership total mismatch")
    missing = sorted(sku for sku, row in rows.items() if not row["memberships"])
    target_bytes = json.dumps(target_inputs, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return {**SCOPE, "version": VERSION, "period": period, "source_sha256": digest(source),
            "slot3_sha256": hashlib.sha256(target_bytes).hexdigest(), "rules_sha256": digest(rules_file),
            "baseline_manifest_sha256": digest(baseline), "changes": changes, "sku_count": len(rows),
            "covered_skus": len(rows) - len(missing), "uncovered_skus": missing, "segments": segments,
            "rows": [rows[s] for s in sorted(rows)]}


def write_delta_reports(out: Path, data: dict, support_rows: list[dict]) -> None:
    indexed = {(r["sku"], r["segment_code"]): r for r in support_rows}
    sku_rows = {r["sku"]: r for r in data["rows"]}
    supported = Counter(r["segment_code"] for r in support_rows if r["promises"])
    lines = ["# 厂家目标客群与旧名单对照", "",
             f"{data['period']}，覆盖 {data['covered_skus']}/{data['sku_count']} 款。一款可以归属多个客群。",
             "", "| 客群 | 旧名单 | slot3 新名单 | 新增 | 移出 | 有直接卖点 | 尚未匹配直接卖点 |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    with (out / "客群归属变动明细.csv").open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(["变化", "SKU", "品牌", "型号", "标准客群", "原表行ID", "slot3 归属原文",
                         "命中短语", "独立卖点关联状态"])
        for group in sorted(data["segments"], key=lambda g: (-g["sku_count"], g["code"])):
            code, label = group["code"], group["label"]
            diff = data["changes"][code]
            if diff["new"] != group["sku_count"] or diff["old"] + len(diff["added"]) - len(diff["removed"]) != diff["new"]:
                raise ValueError(f"Inconsistent membership delta for {code}")
            lines.append(f"| {label} | {diff['old']} | {diff['new']} | {len(diff['added'])} | {len(diff['removed'])} | "
                         f"{supported[code]} | {diff['new'] - supported[code]} |")
            for action, skus in (("新增", diff["added"]), ("移出", diff["removed"])):
                for sku in skus:
                    row = sku_rows[sku]
                    current = indexed.get((sku, code))
                    writer.writerow([action, sku, row["brand"], row["model"], label, row["raw_row_id"],
                                     current["target_text"] if current else row["target_statement"],
                                     current["target"]["quote"] if current else "",
                                     current["status"] if current else "未归入本客群"])
    (out / "13类客群新旧对照.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "rules", "baseline", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    write_json(args.out, rebuild_memberships(args.source, args.rules, args.baseline))
