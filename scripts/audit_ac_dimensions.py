"""Audit audience, usage scenario and concern coverage with three independent denominators."""

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

from ac_audience_normalize import CLAUSE, EXCLUSION
from ac_audience_review import digest, write_json


DIMENSIONS = ("客群", "场景", "关注点")
LEVELS = ("目标原文明示", "其他槽位明示", "原文推导", "证据不足")
SLOTS = {1: "核心定位", 2: "差异化定位", 3: "目标人群",
         **{i + 3: f"商详TOP{i}" for i in range(1, 6)},
         **{i: f"其余卖点槽位{i}" for i in range(9, 14)}}


def statements(row):
    records = []
    for slot, prefix in SLOTS.items():
        seen = set()
        for suffix in (("标签", "标题", "说明") if slot == 3 else ("标题", "说明")):
            field = prefix + suffix
            raw = row[field]
            if raw.strip() not in ("", "-") and raw not in seen:
                records.append((slot, field, raw))
                seen.add(raw)
    return records


def read_profile_rules(path):
    rules = json.loads(path.read_text(encoding="utf-8"))
    codes = set()
    for rule in rules:
        if not all(rule.get(key, "").strip() for key in ("code", "label", "reason")) or not rule.get("pairs"):
            raise ValueError("Each audience profile needs a code, label, reason and two evidence patterns")
        if rule["code"] in codes:
            raise ValueError("Duplicate audience profile code")
        codes.add(rule["code"])
        for pair in rule["pairs"]:
            for key in ("target", "claim"):
                pair[key] = re.compile(pair.get(key, ""))
                if pair[key].search(""):
                    raise ValueError("Audience profile evidence must match a nonempty phrase")
    return rules


def profile_evidence(records, pattern, row_id, exclude_text=None):
    for slot, field, raw in records:
        if raw == exclude_text:
            continue
        for match in pattern.finditer(raw):
            if not match[0] or EXCLUSION.search(CLAUSE.split(raw[:match.start()])[-1]):
                continue
            return {"field": field, "quote": match[0], "original": raw, "start": match.start(),
                    "end": match.end(), "evidence_id": f"model_point_comparison:{row_id}:slot{slot}"}
    return None


def infer_profiles(rules, target, claims, row_id):
    matches = []
    field_order = {rec[1]: index for index, rec in enumerate(target)}
    for rule in rules:
        for pair in rule["pairs"]:
            cue = profile_evidence(target, pair["target"], row_id)
            if cue is None:
                continue
            support = profile_evidence(claims, pair["claim"], row_id, exclude_text=cue["original"])
            if support is not None:
                matches.append({**cue, "code": rule["code"], "label": rule["label"], "reason": rule["reason"],
                                "method": "positioning_profile", "claim_evidence": support})
                break
    # Pick one display candidate by the order of the target description, retaining all alternatives.
    return sorted(matches, key=lambda m: (field_order[m["field"]], m["start"]))


def audit(source, members_file, definitions_file, rules_file, profiles_file=None):
    data = json.loads(members_file.read_text(encoding="utf-8"))
    if data["category_code"] != "AC":
        raise ValueError("Expected an AC audience batch")
    if data["source_file_id"] != digest(source) or data["dictionary_sha256"] != digest(definitions_file):
        raise ValueError("Source or audience dictionary hash differs from the frozen batch")
    definitions = {d["code"]: d for d in json.loads(definitions_file.read_text(encoding="utf-8"))}
    member_rows = {r["sku"]: r for r in data["rows"]}
    if len(member_rows) != len(data["rows"]):
        raise ValueError("Duplicate SKU in audience batch")
    rules = json.loads(rules_file.read_text(encoding="utf-8"))
    scopes = {"target", "claims", "both", "infer_target", "infer_claims"}
    for rule in rules:
        if rule["dimension"] not in DIMENSIONS or rule["scope"] not in scopes:
            raise ValueError("Unknown dimension or source scope")
        if rule["dimension"] == "关注点" and rule["scope"] in {"claims", "both"}:
            raise ValueError("A product claim alone cannot confirm a target user's concern")
        rule["regex"] = re.compile(rule["pattern"])
        if not rule["label"].strip() or rule["regex"].search(""):
            raise ValueError("Each rule needs a label and a nonempty evidence span")
    counts = {dim: Counter() for dim in DIMENSIONS}
    profile_rules = read_profile_rules(profiles_file) if profiles_file else []
    fill_counts = Counter()
    seen_skus, output = set(), []
    with source.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            sku = row["型号编码"]
            if sku in seen_skus or sku not in member_rows or row["期次"] != data["period"]:
                raise ValueError(f"Unexpected SKU or period for {sku}")
            seen_skus.add(sku)
            records = statements(row)
            target = [rec for rec in records if rec[0] == 3]
            hits = {dim: {level: {} for level in LEVELS} for dim in DIMENSIONS}

            def add(dim, level, label, rec, start, end):
                slot, field, raw = rec
                hits[dim][level].setdefault(label, {
                    "label": label, "field": field, "quote": raw[start:end], "original": raw,
                    "start": start, "end": end,
                    "evidence_id": f"model_point_comparison:{row['原表行ID']}:slot{slot}"})

            for member in member_rows[sku]["memberships"]:
                definition = definitions[member["code"]]
                if definition["facet"] not in {"使用方", "人群或家庭特征"}:
                    continue
                for evidence in member["evidence"]:
                    rec = target[evidence["statement"]]
                    start, end = evidence["start"], evidence["end"]
                    if rec[2][start:end] != evidence["quote"]:
                        raise ValueError(f"Untraceable audience evidence for {sku}")
                    add("客群", LEVELS[0], definition["label"], rec, start, end)
            for rule in rules:
                scope = rule["scope"]
                for rec in records:
                    is_target = rec[0] == 3
                    if scope != "both" and scope.removeprefix("infer_") != ("target" if is_target else "claims"):
                        continue
                    for match in rule["regex"].finditer(rec[2]):
                        if not match[0] or EXCLUSION.search(CLAUSE.split(rec[2][:match.start()])[-1]):
                            continue
                        level = LEVELS[2] if scope.startswith("infer_") else LEVELS[0 if is_target else 1]
                        add(rule["dimension"], level, rule["label"], rec, match.start(), match.end())
                        break
            dimensions = {}
            for dim, levels in hits.items():
                best = next((level for level in LEVELS if levels[level]), LEVELS[-1])
                dimensions[dim] = {"best_evidence": best,
                                   "by_level": {k: list(v.values()) for k, v in levels.items() if v}}
                if dim == "客群" and profiles_file:
                    claims = [rec for rec in records if rec[0] != 3]
                    candidates = infer_profiles(profile_rules, target, claims, row["原表行ID"])
                    dimensions[dim]["positioning_candidates"] = candidates
                    if best == "证据不足" and candidates:
                        selected = candidates[0]
                        best = "原文推导"
                        dimensions[dim].update(best_evidence=best, by_level={best: [selected]},
                                               supplemented_with=selected["code"])
                        fill_counts[selected["code"]] += 1
                counts[dim][best] += 1
            output.append({"sku": sku, "brand": row["品牌"], "model": row["型号"], "dimensions": dimensions})
    if seen_skus != set(member_rows) or not seen_skus:
        raise ValueError("Inputs do not cover the same nonempty SKU set")
    result = {"category_code": "AC", "project_id": data["project_id"], "period": data["period"],
            "version": "ac-independent-dimensions-v1", "review_status": "pending",
            "source_sha256": data["source_file_id"], "rules_sha256": digest(rules_file),
            "audience_mapping_sha256": digest(members_file), "sku_count": len(output),
            "counts": {d: {k: counts[d][k] for k in LEVELS} for d in DIMENSIONS}, "rows": output}
    if profiles_file:
        result.update(version="ac-independent-dimensions-v2", profile_rules_sha256=digest(profiles_file),
                      supplemented_audience_counts=dict(fill_counts))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("source", "members", "definitions", "rules", "out"):
        parser.add_argument("--" + key, required=True, type=Path)
    parser.add_argument("--profiles", type=Path, help="Optional paired-evidence audience inference rules")
    args = parser.parse_args()
    result = audit(args.source, args.members, args.definitions, args.rules, args.profiles)
    write_json(args.out, result)
    print(json.dumps(result["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
