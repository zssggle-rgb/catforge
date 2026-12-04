"""Check that the seven browsable graphs have only attributable, connected nodes."""
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from category_link_views import write_table
from graph_material import records, save_batch, sha
from market_profiles import DIM, ROLE
from review_category_graph import SCOPE, citation, load, verified


def table(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream, delimiter="\t")


def check(condition, message):
    if not condition:
        raise ValueError(message)


def indexed(rows, key):
    by_id = {}
    for row in rows:
        code = row[key]
        check(code and code not in by_id, f"缺少或重复的 {key} {code}")
        by_id[code] = row
    return by_id


def verify(material, sellpoints, profiles, comparisons, competitors, out, config_path):
    folders = dict(material=material, sellpoints=sellpoints, profiles=profiles,
                   comparisons=comparisons, competitors=competitors)
    manifests = {k: verified(path) for k, path in folders.items()}
    hashes = {k: sha(path / "manifest.json") for k, path in folders.items()}
    meta = manifests["material"]
    for name, manifest in manifests.items():
        check(all(manifest[k] == meta[k] for k in SCOPE), f"批次范围不一致 {name}")
    for child, parents in (("sellpoints", ("material",)), ("profiles", ("material", "sellpoints")),
                           ("comparisons", ("material", "profiles"))):
        for parent in parents:
            check(manifests[child][parent + "_sha256"] == hashes[parent], f"输入版本不一致 {parent} → {child}")
    check(manifests["competitors"]["source_files"]["manifest.json"] == hashes["comparisons"],
          "竞品图引用了不同的比较批次")
    check(sha(config_path) == manifests["profiles"]["config_sha256"] == manifests["comparisons"]["config_sha256"],
          "画像与战场匹配配置不一致")
    fields = indexed(load(config_path)["battlefields"], "code")
    facts = indexed(records(material / "sku_facts.jsonl"), "sku")
    evidence = indexed(records(material / "evidence.jsonl"), "evidence_id")
    source_ids = set(indexed(table(profiles / "市场来源.tsv"), "来源ID"))
    audit = []

    # Each node count is computed from actual edges, independently of the manifest totals.
    def summarize(label, members):
        skus = {sku for ids in members.values() for sku in ids}
        check(skus <= facts.keys() and all(members.values()), f"{label} 有孤立概念或未知型号")
        audit.append([label, len(members), sum(map(len, members.values())), len(skus)])

    def quote(sku, ref, role):
        row = evidence.get(ref["evidence_id"])
        check(row and row["role"] == role, f"证据角色错误或来源缺失 {ref['evidence_id']}")
        citation(ref, evidence, sku)

    sells = defaultdict(set)
    sell_refs = defaultdict(set)
    for row in table(sellpoints / "逐条关联依据.tsv"):
        sku, code, eid = row["SKU"], row["编码"], row["来源编号"]
        quote(sku, dict(evidence_id=eid, field=row["字段"], quote=row["引文"]), "claim")
        sells[code].add(sku)
        sell_refs[sku, code].add(eid)
    coverage = indexed(table(sellpoints / "通用项覆盖.tsv"), "编码")
    check({c: int(r["不同型号数"]) for c,r in coverage.items()} == {c:len(s) for c,s in sells.items()},
          "卖点覆盖表含零关联项或与逐条原文不一致")
    reverse = {(r["SKU"], r["编码"]): set(r["来源编号"].split("、"))
               for r in table(sellpoints / "通用项反查型号.tsv")}
    check(reverse == sell_refs, "卖点反查与原文不一致")
    sell_market = indexed(table(profiles / "卖点市场对照.tsv"), "编码")
    check(set(sell_market) == set(sells), "市场卖点表和有效卖点不一致")
    summarize("卖点", sells)

    books = indexed(records(profiles / "profiles.jsonl"), "sku")
    check(books.keys() == facts.keys(), "计算底表的型号分母不一致")
    labels = {label: dim for dim, label in DIM.items()}
    refs = defaultdict(set)
    for row in table(profiles / "逐句归属.tsv"):
        sku, dim, code = row["SKU"], labels[row["图谱"]], row["编码"]
        quote(sku, dict(evidence_id=row["来源编号"], field=row["字段"], quote=row["引文"]), ROLE[dim])
        check(row["命中词"] in row["引文"] and set(row["市场依据"].split(",")) <= source_ids,
              "逐句归属缺少命中词或市场出处")
        refs[sku, dim, code].add(row["来源编号"])
    book_refs = {(sku, dim, code): {r["evidence_id"] for r in rs}
                 for sku, profile in books.items() for dim in ROLE for code, rs in profile[dim].items()}
    check(book_refs == refs, "逐款关系与逐句证据不一致")
    supported = {}
    for sku, book in books.items():
        for code, groups in book.get("audience_support", {}).items():
            check((sku, "audience", code) in refs and groups, "缺少有效客群定位或卖点支撑")
            ids = set()
            for sell, rs in groups.items():
                linked = {r["evidence_id"] for r in rs}
                check(linked and linked <= sell_refs.get((sku, sell), set()), "支撑未指向本款卖点")
                ids.update(linked)
            supported[sku, code] = (set(groups), ids)
    audience_rows = {(r["SKU"],r["客群编码"]):r for r in table(profiles / "客群与卖点支撑.tsv")}
    check(audience_rows.keys() == {(s,c) for s,d,c in refs if d == "audience"}, "客群明细与定位边不一致")
    for key, row in audience_rows.items():
        check(row["定位来源"] in refs[key[0],"audience",key[1]], "客群定位缺少本款证据")
        support = tuple(set(filter(None,row[column].split(","))) for column in ("支撑卖点", "卖点来源"))
        check(support == supported.get(key, (set(), set())), "客群卖点支撑明细不一致")

    items = defaultdict(lambda: defaultdict(set))
    for sku, dim, code in refs:
        items[dim][code].add(sku)
    dictionary = {(labels[r["图谱"]],r["编码"]):r["名称"] for r in table(profiles / "概念词典.tsv")}
    inverse = {(labels[r["图谱"]],r["编码"]): r for r in table(profiles / "概念反查型号.tsv")}
    names = {(d,c) for d in ROLE for c in items[d]}
    check(dictionary.keys() == inverse.keys() == names, "概念词典或反查索引含孤立项或缺项")
    display = indexed(table(profiles / "逐款图谱.tsv"), "SKU")
    check(display.keys() == {s for s,d,c in refs}, "逐款图谱存在无关系型号或缺项")
    display_names = defaultdict(list)
    for sku,dim,code in refs:
        display_names[sku,dim].append(dictionary[dim,code])
    for sku, row in display.items():
        for dim,label in DIM.items():
            check(row[label] == "、".join(display_names[sku,dim]), "逐款画像与有效概念不一致")
    for dim, code in names:
        row, measured = inverse[dim,code], items[dim][code]
        check(set(row["SKU"].split("、")) == measured and int(row["去重型号数"]) == len(measured),
              f"型号反查不一致 {dim}/{code}")
    for dim, label in DIM.items():
        summarize(label, items[dim])

    battle_members = defaultdict(set)
    for row in table(comparisons / "战场成员.tsv"):
        sku, field = row["SKU"], row["战场码"]
        check(row["判定"] == "入围" and sku not in battle_members[field], "战场成员无效或重复")
        rule = fields[field]
        check(row["定位来源"] in refs.get((sku, "audience", rule["audience"]), ())
              and any((sku,"concern",c) in refs for c in rule["concerns"]), "战场缺少对应的客群或关注点")
        support = books[sku].get("audience_support", {}).get(rule["audience"], {})
        joint = {r["evidence_id"] for code in rule["support"] for r in support.get(code, [])}
        joint &= refs.get((sku,"scene",rule["scene"]), set()) & refs.get((sku,"task",rule["task"]), set())
        check(joint and joint == set(row["共同场景任务卖点来源"].split(",")), "战场入围的场景、任务与卖点缺少共同依据")
        battle_members[field].add(sku)
    roster = load(comparisons / "竞品名单.json")
    check(set(roster) == facts.keys(), "比较池的型号分母不一致")
    check({(s,f) for s,r in roster.items() for f in r["markets"]}
          == {(s,f) for f,skus in battle_members.items() for s in skus}, "战场成员与比较池不一致")
    check(manifests["comparisons"]["memberships"] == {f:len(s) for f,s in battle_members.items()},
          "战场统计含孤立项或缺项")
    summarize("战场", battle_members)

    nodes = indexed(records(competitors / "sku_competitors.jsonl"), "sku")
    directed, ranked = set(), set()
    for edge in records(competitors / "competitor_edges.jsonl"):
        a,b = edge["target_sku"],edge["competitor_sku"]
        check(a != b and (a,b) not in directed and edge["battlefields"], "无效的竞品对或缺少共同战场")
        for field in edge["battlefields"]:
            check({a,b} <= battle_members.get(field, set()), "竞品两端缺少共同战场成员关系")
            ranked.add((a,b,field))
        directed.add((a,b))
    check(set(nodes) == {s for pair in directed for s in pair}, "竞品型号有孤立节点或缺少端点")
    check(directed == {(s,b) for s,r in nodes.items() for b in r["competitors"]}
          == {(a,s) for s,r in nodes.items() for a in r["competitor_of"]}
          == {(s,b) for s,r in roster.items() for b in r["passed"]}, "竞品正反向索引不一致")
    check(ranked == {(r["目标SKU"],r["对手SKU"],r["战场"]) for r in table(competitors / "逐对竞品.tsv")},
          "逐对竞品明细与竞品边不一致")
    audit.append(["竞品",len(nodes),len(directed),len(nodes)])

    def generate(stage):
        write_table(stage / "七图关联核验.tsv", ["图谱","有效通用项或竞品型号数","实际关系数","去重关联型号数"], audit)
        return {**{k:meta[k] for k in SCOPE}, "version":manifests["profiles"]["version"],
                "source_manifests":hashes, "sku_denominator":len(facts), "checks":"passed"}
    return save_batch(out, generate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("material","sellpoints","profiles","comparisons","competitors","out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--config-path", type=Path, required=True)
    print(json.dumps(verify(**vars(parser.parse_args())), ensure_ascii=False))
