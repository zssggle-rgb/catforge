"""Extract SKU-local statements, then group scene, task and concern candidates for review."""

import argparse
from collections import defaultdict
import csv
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from export_ac_claim_family_graph import MISSING, SLOTS


DIMENSIONS = ("场景", "任务", "关注点")
SENTENCE = re.compile(r"[^。；;！？!?\n]+")
SCOPE = dict(project_id="catforge-test", category_code="AC", review_status="candidate")
DENIED = re.compile(r"(?:不支持|不适合|不适用(?:于)?|无法实现|未配备|不具备|不面向)[^，,、。；;]{0,8}$")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class Statement:
    slot: int
    field: str
    start: int
    text: str


def collect(source, period, out):
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period):
        raise ValueError("Invalid period")
    seen, row_ids, records = set(), set(), []
    prefixes = dict(sorted({**SLOTS, 3: "目标人群"}.items()))
    with source.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        for r in reader:
            sku, row_id = r["型号编码"], r["原表行ID"]
            if (r["期次"] != period or not re.fullmatch(r"AC\d+", sku) or not row_id.isdigit()
                    or sku in seen or row_id in row_ids):
                raise ValueError("Unexpected month or duplicate/invalid source key")
            seen.add(sku)
            row_ids.add(row_id)
            statements = []
            for slot, prefix in prefixes.items():
                suffixes = ("标签", "标题", "说明") if slot == 3 or slot >= 9 else ("标题", "说明")
                for suffix in suffixes:
                    field = prefix + suffix
                    value = r[field]
                    if value.strip().lower() in MISSING:
                        continue
                    for match in SENTENCE.finditer(value):
                        text = match[0].strip()
                        if text:
                            start = match.start() + len(match[0]) - len(match[0].lstrip())
                            statements.append(asdict(Statement(slot, field, start, text)))
            records.append(dict(sku=sku, brand=r["品牌"], model=r["型号"], raw_row_id=row_id, statements=statements))
    if not records:
        raise ValueError("Empty manufacturer batch")
    batch = dict(**SCOPE, version="ac-demand-statements-v1", period=period, source_file_id="sha256:" + sha(source),
                 records=sorted(records, key=lambda r: r["sku"]))
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as temp:
        path = Path(temp) / "statements.json"
        path.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
        path.replace(out)


@dataclass(frozen=True)
class Definition:
    code: str
    dimension: str
    name: str
    meaning: str
    exclude: str
    pattern: re.Pattern
    scene: str


def definitions(path):
    result = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for r in csv.DictReader(stream, delimiter="\t"):
            scene = "" if r["scene"] == "-" else r["scene"]
            rule = Definition(r["code"], r["dimension"], r["name"], r["meaning"], r["exclude"],
                              re.compile(r["pattern"], re.I), scene)
            if (rule.code in result or not re.fullmatch(r"[a-z][a-z0-9-]*", rule.code) or rule.pattern.search("")
                    or rule.dimension not in DIMENSIONS or not rule.name or not rule.meaning or not rule.exclude):
                raise ValueError(f"Invalid candidate definition: {rule.code}")
            result[rule.code] = rule
    if ({r.dimension for r in result.values()} != set(DIMENSIONS) or
            len({(r.dimension, r.name) for r in result.values()}) != len(result)):
        raise ValueError("Missing dimension or duplicate name")
    for rule in result.values():
        if rule.dimension == "任务" and (rule.scene not in result or result[rule.scene].dimension != "场景"):
            raise ValueError(f"Unknown task scene: {rule.code}")
        if rule.dimension != "任务" and rule.scene:
            raise ValueError("Only tasks have a scene reference")
    return result


def matches(record, rules):
    for s in record["statements"]:
        for rule in rules.values():
            if rule.dimension == "关注点" and s["slot"] != 3:
                continue
            for m in rule.pattern.finditer(s["text"]):
                if DENIED.search(s["text"][:m.start()]):
                    continue
                if rule.scene and not any(
                    m.start() <= sc.start() and sc.end() <= m.end()
                    and not DENIED.search(s["text"][:sc.start()])
                    for sc in rules[rule.scene].pattern.finditer(s["text"])
                ):
                    continue
                yield dict(sku=record["sku"], brand=record["brand"], model=record["model"],
                           raw_row_id=record["raw_row_id"], dimension=rule.dimension, code=rule.code,
                           name=rule.name, scene_code=rule.scene, evidence_id=f"model_point_comparison:{record['raw_row_id']}:slot{s['slot']}",
                           slot=s["slot"], field=s["field"], start=s["start"] + m.start(), end=s["start"] + m.end(),
                           original=s["text"], quote=m[0], source_role="厂家目标描述" if s["slot"] == 3 else "厂家卖点",
                           confidence="原文匹配，归属待审")
                break


def csv_file(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as stream:
        writer = csv.writer(stream)
        writer.writerow(fields)
        writer.writerows(rows)


def propose(statements, rule_file, out):
    batch = json.loads(statements.read_text(encoding="utf-8"))
    if any(batch.get(k) != v for k, v in SCOPE.items()) or batch.get("version") != "ac-demand-statements-v1":
        raise ValueError("Wrong statement snapshot")
    records = batch["records"]
    rules = definitions(rule_file)
    indexes = defaultdict(dict)
    memberships = defaultdict(set)
    audit = dict(**SCOPE, period=batch["period"], version="ac-demand-candidates-v1", source_file_id=batch["source_file_id"],
                 statements_sha256=sha(statements), definitions_sha256=sha(rule_file))
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=out) as tmp:
        stage = Path(tmp)
        with (stage / "逐款原文依据.jsonl").open("w", encoding="utf-8") as evidence:
            for record in records:
                for h in matches(record, rules):
                    evidence.write(json.dumps(dict(**audit, **h), ensure_ascii=False) + "\n")
                    memberships[h["sku"], h["dimension"]].add(h["code"])
                    indexes[h["code"]].setdefault(h["sku"], h)
        labels = {d: sorted((r for r in rules.values() if r.dimension == d and indexes[r.code]),
                            key=lambda r: (-len(indexes[r.code]), r.code)) for d in DIMENSIONS}
        cover = {d: sum(bool(memberships[r["sku"], d]) for r in records) for d in DIMENSIONS}
        summary = []
        repeated = {}
        lines = ["# 空调场景、用户任务和关注点候选", "",
                 f"{batch['period']} 线上空调，共 {len(records)} 款、{len({r['brand'] for r in records})} 个品牌。"
                 "按每类内的不同型号统计；同款可归入多类。名称和逐款归属均待审核。", "",
                 "场景和任务读取目标定位及卖点；关注点只统计目标人群栏中写明的取向。"
                 "任务要求同一条原文同时交代情境和目标。证据只说明厂家定位或宣传。"
                 "场景含卖点明确针对的使用条件；产品的承诺与实际使用、购买原因分别核验。", "",
                 "跨品牌复现指本批至少两个品牌有依据，同品牌多款及单款线索另外计数。", ""]
        for dim in DIMENSIONS:
            lines.extend([f"## {dim}", "", f"{len(labels[dim])} 类，命中 {cover[dim]} 款，"
                          f"本轮未匹配 {len(records)-cover[dim]} 款。", "",
                          "| 候选名称 | SKU | 品牌 | 复现范围 | 归入含义 | 排除或易混例 | 一处原文 |",
                          "|---|---:|---:|---|---|---|---|"])
            repeated[dim] = {"跨品牌复现": 0, "同品牌多款": 0, "单款线索": 0}
            for rule in labels[dim]:
                hits = list(indexes[rule.code].values())
                brands = len({h["brand"] for h in hits})
                scope = "跨品牌复现" if brands > 1 else ("同品牌多款" if len(hits) > 1 else "单款线索")
                repeated[dim][scope] += 1
                example = min(hits, key=lambda h: (len(h["quote"]) < 5, abs(len(h["quote"])-16), h["sku"]))
                excerpt = f"{example['brand']} {example['sku']} · slot{example['slot']}「{example['quote']}」"
                summary.append([dim, rule.code, rule.name, rule.scene, len(hits), brands, scope, rule.meaning, rule.exclude, excerpt])
                lines.append(f"| {rule.name} | {len(hits)} | {brands} | {scope} | {rule.meaning} | {rule.exclude} | {excerpt.replace('|','｜')} |")
            lines.append("")
        (stage / "三维候选分类.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        csv_file(stage / "候选定义及数量.csv", ["维度","候选编码","名称","关联场景编码","SKU数","品牌数","复现范围","含义","边界","代表原文"], summary)
        csv_file(stage / "逐款归属.csv", ["SKU","品牌","型号","原表行ID",*DIMENSIONS],
                 ([r["sku"],r["brand"],r["model"],r["raw_row_id"],
                   *["；".join(x.name for x in labels[d] if x.code in memberships[r["sku"],d]) or "本轮未匹配"
                     for d in DIMENSIONS]] for r in records))
        files = sorted(stage.iterdir())
        manifest = dict(**audit, skus=len(records), covered=cover, recurrence=repeated, classes={d:len(labels[d]) for d in DIMENSIONS},
                        files={p.name:sha(p) for p in files})
        for p in files:
            p.replace(out / p.name)
        path = stage / "manifest.json"
        path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        path.replace(out / path.name)
    return manifest


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    collect_cli = sub.add_parser("collect")
    for name in ("source", "out"):
        collect_cli.add_argument("--" + name, type=Path, required=True)
    collect_cli.add_argument("--period", required=True)
    group_cli = sub.add_parser("propose")
    for name in ("statements", "rules", "out"):
        group_cli.add_argument("--" + name, type=Path, required=True)
    args = cli.parse_args()
    if args.action == "collect":
        collect(args.source, args.period, args.out)
    else:
        print(json.dumps(propose(args.statements, args.rules, args.out)["covered"], ensure_ascii=False))
