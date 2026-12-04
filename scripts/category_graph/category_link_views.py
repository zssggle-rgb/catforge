"""Produce browsable SKU/concept tables with batch-bound evidence corrections."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from graph_material import records, save_batch, sha
from review_category_graph import ROLE, SCOPE, citation, load, verified


def write_table(path, headers, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(headers)
        writer.writerows(rows)


def build(material: Path, review: Path, links: Path, decisions: Path, out: Path) -> dict:
    base = verified(links)
    verified(material)
    catalog_manifest = verified(review)
    catalog = load(review / "catalog.json")
    ledger = load(decisions)
    for field in (*SCOPE, "dimension", "version", "catalog_sha256", "material_sha256"):
        if base[field] != catalog_manifest[field] or base[field] != ledger[field]:
            raise ValueError(f"关联、词典与复核记录范围不一致 {field}")
    if (sha(material / "manifest.json") != base["material_sha256"]
            or sha(review / "catalog.json") != base["catalog_sha256"]
            or sha(links / "manifest.json") != ledger["links_sha256"]):
        raise ValueError("复核记录与输入批次指纹不一致")
    names = {item["code"]: item["name"] for item in catalog["items"]}
    facts = {row["sku"]: row for row in records(material / "sku_facts.jsonl")}
    evidence = {r["evidence_id"]: r for r in records(material / "evidence.jsonl")
                if r["role"] in ROLE[base["dimension"]]}
    pairs = {}
    for row in records(links / "sku_item_evidence.jsonl"):
        key = (row["evidence_id"], row["item_code"])
        if key in pairs or row["item_code"] not in names or row["sku"] not in facts:
            raise ValueError(f"重复或无效的原始关联 {key}")
        citation(row, evidence, row["sku"])
        pairs[key] = (row["field"], row["quote"], row["confidence"])

    original_ids = {eid for eid, _ in pairs}
    pending = {r["evidence_id"] for r in records(links / "unmatched.jsonl")}
    if original_ids & pending or original_ids | pending != evidence.keys():
        raise ValueError("原始已关联与待判清单不能对回全部原文")
    seen = set()
    for note in ledger["decisions"]:
        key = (note["evidence_id"], note["item_code"])
        action = note["action"]
        if (key in seen or note["item_code"] not in names or not note["reason"].strip()
                or note["sku"] not in facts or action not in ("add", "remove", "hold", "verify")
                or (action == "add" and key in pairs) or (action != "add" and key not in pairs)):
            raise ValueError(f"重复、缺依据或与原始关系冲突的复核 {key}")
        citation(note, evidence, note["sku"])
        seen.add(key)
        if action in ("remove", "hold"):
            del pairs[key]
        else:
            pairs[key] = (note["field"], note["quote"], "evidence_review")

    by_sku = defaultdict(lambda: defaultdict(list))
    by_item = {code: defaultdict(list) for code in names}
    for eid, code in sorted(pairs):
        sku = evidence[eid]["sku"]
        by_sku[sku][code].append(eid)
        by_item[code][sku].append(eid)
    by_origin = defaultdict(list)
    for eid, row in evidence.items():
        by_origin[row["sku"]].append(eid)
    matched = {eid for eid, _ in pairs}
    def identity(sku):
        return [sku, facts[sku]["brand"], facts[sku]["model"]]

    def generate(stage):
        write_table(stage / "逐款画像.tsv", ["SKU", "品牌", "型号", "通用项数", "已关联原文数", "待判原文数", "通用项"],
                    (identity(sku) + [len(by_sku[sku]), sum(e in matched for e in by_origin[sku]),
                     sum(e not in matched for e in by_origin[sku]), "、".join(names[c] for c in names if c in by_sku[sku])]
                     for sku in sorted(by_sku)))
        write_table(stage / "通用项覆盖.tsv", ["编码", "通用项", "不同型号数", "不同品牌数", "原文关联数"],
                    ([code, name, len(by_item[code]), len({facts[s]["brand"] for s in by_item[code]}),
                     sum(map(len, by_item[code].values()))] for code, name in names.items() if by_item[code]))
        write_table(stage / "通用项反查型号.tsv", ["编码", "通用项", "SKU", "品牌", "型号", "原文数", "来源编号"],
                    ([code, names[code]] + identity(sku) + [len(ids), "、".join(ids)]
                     for code in names for sku, ids in sorted(by_item[code].items())))
        write_table(stage / "逐条关联依据.tsv", ["SKU", "品牌", "型号", "编码", "通用项", "来源编号", "字段", "引文", "依据类型"],
                    (identity(evidence[eid]["sku"]) + [code, names[code], eid, *pairs[eid, code]]
                     for eid, code in sorted(pairs, key=lambda key: (evidence[key[0]]["sku"], key))))
        write_table(stage / "待判原文.tsv", ["SKU", "品牌", "型号", "来源编号", "原标签", "标题", "描述"],
                    (identity(row["sku"]) + [eid, *(row["fields"].get(f, "") for f in ("tag", "title", "description"))]
                     for eid, row in sorted(evidence.items()) if eid not in matched))
        write_table(stage / "复核明细.tsv", ["SKU", "品牌", "型号", "编码", "通用项", "处理", "来源编号", "字段", "引文", "理由"],
                    (identity(n["sku"]) + [n["item_code"], names[n["item_code"]], n["action"], n["evidence_id"],
                     n["field"], n["quote"], n["reason"]] for n in ledger["decisions"]))
        return {**{k: base[k] for k in (*SCOPE, "version", "dimension", "catalog_sha256", "material_sha256")},
                "review_status": "candidate_links_with_evidence_review", "links_sha256": ledger["links_sha256"],
                "decisions_sha256": sha(decisions), "skus": len(facts), "covered_skus": sum(bool(by_sku[s]) for s in facts),
                "evidence_links": len(pairs), "sku_item_pairs": sum(map(len, by_item.values())),
                "matched_statements": len(matched), "unmatched_statements": len(evidence) - len(matched)}
    return save_batch(out, generate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("material", "review", "links", "decisions", "out"):
        parser.add_argument("--" + key, required=True, type=Path)
    try:
        print(json.dumps(build(**vars(parser.parse_args())), ensure_ascii=False))
    except (ValueError, KeyError, OSError) as error:
        parser.exit(1, f"关联复核失败：{error}\n")
