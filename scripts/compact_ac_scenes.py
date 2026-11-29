"""Summarize SKU-local scene evidence under reviewed sets of detail codes."""

import argparse
import csv
from collections import defaultdict
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from ac_demand_candidates import Definition, SCOPE, csv_file, definitions, matches, sha


def scene_groups(path, details):
    groups, owner, extra = {}, {}, {}
    versions = set()
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            version = row.get("version", "ac-scene-groups-v2")
            if not re.fullmatch(r"ac-scene-groups-v[1-9]\d*", version or ""):
                raise ValueError("Invalid scene grouping version")
            versions.add(version)
            code, name = row["code"], row["name"]
            if not re.fullmatch("[a-z][a-z0-9-]*", code) or code in groups or not name or name in groups.values():
                raise ValueError(f"Invalid or duplicate scene group: {code}")
            groups[code] = name
            for detail in row["details"].split(","):
                if detail not in details or detail in owner:
                    raise ValueError(f"Unknown or repeated detail: {detail}")
                owner[detail] = code
            label, pattern = row["additional_name"], row["additional_pattern"]
            if label == pattern == "-":
                continue
            if label in ("", "-") or pattern in ("", "-"):
                raise ValueError(f"Incomplete additional evidence rule: {code}")
            compiled = re.compile(pattern, re.I)
            key = "extra-" + code
            if key in details or compiled.search(""):
                raise ValueError(f"Invalid additional rule: {code}")
            extra[key] = Definition(key, "场景", label, label, "", compiled, "")
            owner[key] = code
    if set(details) - owner.keys():
        raise ValueError("Some original scene details have no group")
    if len(versions) != 1:
        raise ValueError("Expected a single scene grouping version")
    return groups, owner, extra, versions.pop()


def summarize(statements, rule_file, group_file, out):
    batch = json.loads(statements.read_text(encoding="utf-8"))
    if batch.get("version") != "ac-demand-statements-v1" or any(batch.get(k) != v for k, v in SCOPE.items()):
        raise ValueError("Unexpected statement snapshot")
    records = batch["records"]
    if not records or len({r["sku"] for r in records}) != len(records):
        raise ValueError("Empty or duplicate SKU batch")
    details = {c: r for c, r in definitions(rule_file).items() if r.dimension == "场景"}
    groups, owner, extra, version = scene_groups(group_file, details)
    all_rules = {**details, **extra}
    audit = dict(**SCOPE, version=version, period=batch["period"],
                 source_file_id=batch["source_file_id"], statements_sha256=sha(statements),
                 rules_sha256=sha(rule_file), groups_sha256=sha(group_file))
    previous, current, brands = defaultdict(set), defaultdict(set), defaultdict(set)
    rows = []
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        with (stage / "逐款场景原文.jsonl").open("w", encoding="utf-8") as evidence:
            for record in records:
                sku = record["sku"]
                original, added = set(), set()
                for hit in matches(record, all_rules):
                    key = hit["code"]
                    group = owner[key]
                    current[group].add(sku)
                    brands[group].add(record["brand"])
                    if key in extra:
                        added.add(key)
                    else:
                        original.add(key)
                        previous[group].add(sku)
                    evidence.write(json.dumps(dict(**audit, **hit, group_code=group, group_name=groups[group]),
                                              ensure_ascii=False) + "\n")
                member = {owner[key] for key in original | added}
                status = "原规则已有依据" if original else ("本次补识别" if added else "待核原文")
                rows.append([sku, record["brand"], record["model"], record["raw_row_id"],
                             "；".join(groups[g] for g in groups if g in member), status,
                             "；".join(details[k].name for k in sorted(original)),
                             "；".join(extra[k].name for k in sorted(added))])
        coverage = len(set().union(*current.values()))
        baseline = len(set().union(*previous.values()))
        csv_file(stage / "逐款场景归属.csv", ["SKU","品牌","型号","原表行ID","场景大类","场景归类状态","原匹配细节","补识别细节"], rows)
        csv_file(stage / "场景大类统计.csv", ["场景编码","场景大类","SKU数","品牌数","仅合并原细节时SKU数","纳入的具体情形"],
                 ([g, name, len(current[g]), len(brands[g]), len(previous[g]),
                   "；".join(rule.name for k, rule in all_rules.items() if owner[k] == g)]
                  for g, name in groups.items()))
        files = list(stage.iterdir())
        manifest = dict(**audit, skus=len(records), baseline_coverage=baseline, coverage=coverage,
                        group_counts={g:len(current[g]) for g in groups},
                        files={p.name:sha(p) for p in files})
        for p in files:
            p.replace(out / p.name)
        path = stage / "manifest.json"
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        path.replace(out / path.name)
    return manifest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("statements", "rules", "groups", "out"):
        cli.add_argument("--" + name, type=Path, required=True)
    args = cli.parse_args()
    manifest = summarize(args.statements, args.rules, args.groups, args.out)
    print(json.dumps(manifest["group_counts"], ensure_ascii=False))
