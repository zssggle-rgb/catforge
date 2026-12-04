"""Build research-grounded category working graphs with separate targeting and product evidence."""
import argparse
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from category_link_views import write_table
from graph_material import records, save_batch, sha, write_lines
from review_category_graph import SCOPE, citation, load, verified


ROLE = {"audience": "positioning", "concern": "positioning", "scene": "claim", "task": "claim"}
DIM = {"audience": "客群", "scene": "场景", "task": "任务", "concern": "关注点"}
NEGATIVE = re.compile(r"(?:无法|不支持|不具备|不能|不需要|无需具备|缺乏|没有)$")


def validate(config, meta):
    if any(config[k] != meta[k] for k in ("project_id", "category_code")):
        raise ValueError("研究词典与 SKU 品类不一致")
    sources = config["sources"]
    if any(s["date"] > config["research_cutoff"] for s in sources.values()):
        raise ValueError("引用了研究截止日以后的来源")
    if config["research_cutoff"][:7] > meta["period"]:
        raise ValueError("不能用未来市场研究回放历史批次")
    dimensions = config["dimensions"]
    if set(dimensions) != set(ROLE):
        raise ValueError("市场词典需要客群、使用场景、任务和选购关注点")
    codes = {}
    for dim, items in dimensions.items():
        codes[dim] = {i["code"] for i in items}
        if len(items) > 20 or len(codes[dim]) != len(items) or len({i["name"] for i in items}) != len(items):
            raise ValueError(f"维度数量或唯一性无效 {dim}")
        for i in items:
            if (not i["terms"] or not all(i["terms"]) or not i["source_ids"]
                    or set(i["source_ids"]) - sources.keys()):
                raise ValueError(f"缺少适用原词或市场来源 {i['code']}")
    sell = {i["code"] for i in config["sellpoint_review"]}
    if (len(sell) != len(config["sellpoint_review"]) or len(sell) > 20
            or any(set(i["source_ids"]) - sources.keys() for i in config["sellpoint_review"])
            or any(set(i["support"]) - sell for i in dimensions["audience"])):
        raise ValueError("卖点市场复核或支撑引用无效")
    battles = config["battlefields"]
    if len(battles) > 20 or len({b["code"] for b in battles}) != len(battles):
        raise ValueError("战场数量或编码无效")
    for b in battles:
        if (any(b[k] not in codes[k] for k in ("audience", "scene", "task"))
                or not b["concerns"] or set(b["concerns"]) - codes["concern"]
                or not b["support"] or set(b["support"]) - sell):
            raise ValueError(f"战场引用无效 {b['code']}")


def match(row, item):
    for field in ("title", "description", "tag"):
        text = row["fields"].get(field, "")
        for word in item["terms"]:
            start = text.find(word)
            while start >= 0:
                if not NEGATIVE.search(text[max(0, start - 6):start]):
                    return {"evidence_id": row["evidence_id"], "field": field, "quote": text, "term": word}
                start = text.find(word, start + len(word))
    return None


def build(material: Path, sellpoints: Path, config_path: Path, out: Path):
    meta, sold = verified(material), verified(sellpoints)
    config = load(config_path)
    validate(config, meta)
    if (sold["dimension"] != "sellpoint" or any(sold[k] != meta[k] for k in SCOPE)
            or sold["material_sha256"] != sha(material / "manifest.json")):
        raise ValueError("卖点表和事实批次不对应")
    facts = {r["sku"]: r for r in records(material / "sku_facts.jsonl")}
    evidence = {r["evidence_id"]: r for r in records(material / "evidence.jsonl")}
    names = {d: {i["code"]: i for i in items} for d, items in config["dimensions"].items()}
    profiles = {sku: {d: {} for d in ROLE} for sku in facts}
    for row in evidence.values():
        profile = profiles[row["sku"]]
        for dim, items in names.items():
            if row["role"] == ROLE[dim]:
                for code, item in items.items():
                    hit = match(row, item)
                    if hit:
                        profile[dim].setdefault(code, []).append(hit)
    support = defaultdict(lambda: defaultdict(list))
    sellpoint_members = defaultdict(set)
    with (sellpoints / "逐条关联依据.tsv").open(encoding="utf-8-sig") as stream:
        for r in csv.DictReader(stream, delimiter="\t"):
            ref = {"evidence_id": r["来源编号"], "field": r["字段"], "quote": r["引文"]}
            citation(ref, evidence, r["SKU"])
            if evidence[ref["evidence_id"]]["role"] != "claim":
                raise ValueError("卖点依据没有指向厂家卖点原文")
            support[r["SKU"]][r["编码"]].append(ref)
            sellpoint_members[r["编码"]].add(r["SKU"])
    with (sellpoints / "通用项覆盖.tsv").open(encoding="utf-8-sig") as stream:
        counts = {r["编码"]: r for r in csv.DictReader(stream, delimiter="\t")}
    known = {i["code"] for i in config["sellpoint_review"]}
    if (set(counts) - known or sellpoint_members.keys() - counts.keys()
            or any(int(row["不同型号数"]) != len(sellpoint_members.get(code, ())) for code, row in counts.items())):
        raise ValueError("市场复核清单与实际卖点词典不对应")
    members = {d: defaultdict(list) for d in ROLE}
    for sku, profile in sorted(profiles.items()):
        for dim in ROLE:
            for code in profile[dim]:
                members[dim][code].append(sku)
    def generate(stage):
        dictionary, edges, audience, summary = [], [], [], []
        for dim, items in names.items():
            for code, item in items.items():
                if code not in members[dim]:
                    continue
                dictionary.append([DIM[dim], code, item["name"], item.get("definition", item["name"]),
                                   ",".join(item["source_ids"]), "、".join(item["terms"])])
        for sku, profile in sorted(profiles.items()):
            who = [sku, facts[sku]["brand"], facts[sku]["model"]]
            for dim in ROLE:
                items = profile[dim]
                for code, refs in items.items():
                    item = names[dim][code]
                    for ref in refs:
                        edges.append(who + [DIM[dim], code, item["name"], ",".join(item["source_ids"]),
                                            ref["evidence_id"], ref["field"], ref["term"], ref["quote"]])
                    if dim == "audience":
                        specific = {k: support[sku][k] for k in item["support"] if k in support[sku]}
                        if code in config.get("audience_support_terms", {}):
                            terms = config["audience_support_terms"][code]
                            specific = {k: [x for x in rows if any(t in x["quote"] for t in terms)]
                                        for k, rows in specific.items()}
                            specific = {k: rows for k, rows in specific.items() if rows}
                        if specific:
                            profile.setdefault("audience_support", {})[code] = specific
                        ids = sorted({r["evidence_id"] for rs in specific.values() for r in rs})
                        audience.append(who + [code, item["name"], refs[0]["quote"], refs[0]["evidence_id"],
                                               ",".join(specific), ",".join(ids),
                                               "有本款卖点支撑" if ids else "仅厂家定位"])
            if any(profile[d] for d in ROLE):
                summary.append(who + ["、".join(names[d][c]["name"] for c in profile[d]) for d in ROLE])
        write_table(stage / "市场来源.tsv", ["来源ID", "发布方与材料", "时间", "定位", "URL", "适用范围"],
                    ([key, s["title"], s["date"], s["location"], s["url"], s["scope"]] for key, s in config["sources"].items()))
        write_table(stage / "概念词典.tsv", ["图谱", "编码", "名称", "定义", "市场依据", "本款原词线索"], dictionary)
        write_table(stage / "逐款图谱.tsv", ["SKU", "品牌", "型号"] + [DIM[d] for d in ROLE], summary)
        write_table(stage / "概念反查型号.tsv", ["图谱","编码","名称","去重型号数","SKU"],
                    ([DIM[d], code, names[d][code]["name"], len(skus), "、".join(skus)]
                     for d in names for code, skus in sorted(members[d].items())))
        write_table(stage / "逐句归属.tsv", ["SKU","品牌","型号","图谱","编码","名称","市场依据","来源编号","字段","命中词","引文"], edges)
        write_table(stage / "客群与卖点支撑.tsv", ["SKU","品牌","型号","客群编码","目标客群","厂家定位","定位来源","支撑卖点","卖点来源","支撑状态"], audience)
        write_table(stage / "卖点市场对照.tsv", ["编码","原卖点","型号数","关系口径","市场依据","逐款核查"],
                    ([i["code"], counts[i["code"]]["通用项"], counts[i["code"]]["不同型号数"], i["basis"],
                      ",".join(i["source_ids"]), i["scope"]] for i in config["sellpoint_review"]
                     if i["code"] in sellpoint_members))
        write_lines(stage / "profiles.jsonl", (dict(sku=k, **v) for k,v in sorted(profiles.items())))
        return {**{k:meta[k] for k in SCOPE}, "version":config["version"], "config_sha256":sha(config_path),
                "material_sha256":sha(material / "manifest.json"), "sellpoints_sha256":sha(sellpoints / "manifest.json"),
                "review_status":"market_research_working_candidate", "skus":len(facts), "dimensions":{
                    d:{"items":len(members[d]), "sku_item_pairs":sum(len(p[d]) for p in profiles.values()),
                       "covered_skus":sum(bool(p[d]) for p in profiles.values())} for d in ROLE}}
    return save_batch(out, generate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("material", "sellpoints", "config_path", "out"):
        parser.add_argument("--" + key.replace("_", "-"), required=True, type=Path)
    print(json.dumps(build(**vars(parser.parse_args())), ensure_ascii=False))
