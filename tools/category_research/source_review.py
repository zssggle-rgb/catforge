"""Trace research vocabulary back to original claims and populated product attributes."""
import json
import re
from collections import defaultdict

from research import markdown_table, require


def trace(state, data):
    cards = {f["id"]: f for f in data["knowledge"] if f.get("aliases")}
    fields = {f["field"]: f for f in data["field_review"]}
    expected = set(state["review_fields"])
    require(set(fields) == expected and len(fields) == len(data["field_review"]), "参数处置须逐项覆盖配置且唯一")
    known_ids = {f["id"] for f in data["knowledge"]}
    require(all(set(f["knowledge_ids"]) <= known_ids for f in fields.values()), "参数释义编号无效")
    patterns = {k: [re.compile((r"(?<![a-z])" if a[0].isascii() and a[0].isalpha() else "") +
                               re.escape(a) + (r"(?![a-z])" if a[-1].isascii() and a[-1].isalpha() else ""),
                               re.I) for a in c["aliases"]] for k,c in cards.items()}
    lines, hits, observed = [], defaultdict(list), defaultdict(set)
    unlinked = 0
    for sku, product in state["review_products"].items():
        claims = []
        for item in product["statements"]:
            if item["kind"] != "selling_point":
                continue
            text = " ".join(str(item.get(key) or "") for key in ("title", "description"))
            found = {}
            for key, card in cards.items():
                if card.get("brands") and not {product.get("brand"),product.get("sub_brand")} & set(card["brands"]):
                    continue
                exprs = patterns[key]
                matched = [a for a,rx in zip(card["aliases"],exprs) if rx.search(text)]
                if matched:
                    found[key] = matched
                    hits[key].append((sku, item["row_id"], item["slot"]))
            if not found:
                unlinked += 1
            # A phrase match is a retrieval aid. Preserve the remainder of compound statements.
            clauses = [s.strip() for s in re.split(r"[，。；;！!?？]", str(item.get("description") or "")) if s.strip()]
            residual = [s for s in clauses if not any(rx.search(s) for k in found for rx in patterns[k])]
            claims.append(dict(**item, term_mentions=found, clauses_without_terms=residual))
        for field in product["parameters"]:
            observed[field].add(sku)
        lines.append(dict(sku=sku, model=product["model"], brand=product["brand"], sub_brand=product.get("sub_brand"),
                          context=[s for s in product["statements"] if s["kind"] != "selling_point"],
                          claims=claims, attributes=product["parameters"]))
    for key, card in cards.items():
        require(hits[key] or any(key in f["knowledge_ids"] and observed[f["field"]] for f in fields.values()),
                f"{key} 缺少本批卖点或配置原值")
    for field, f in fields.items():
        require(not f["knowledge_ids"] or observed[field], f"空字段 {field} 不应生成释义")
    return lines, hits, unlinked


def supplements(state, data):
    rows, hits, unlinked = trace(state, data)
    sources = {s["id"]: s for s in data["sources"]}
    def refs(card):
        return "、".join(f'[{r["source_id"]}]({sources[r["source_id"]]["location"]})'
                       if sources[r["source_id"]]["location"].startswith("https://") else r["source_id"]
                       for r in card["evidence_refs"])
    cards = [f for f in data["knowledge"] if f.get("aliases")]
    count = sum(len(r["claims"]) for r in rows)
    require(count == state["scope"]["fact_nodes"].get("selling_point", count), "卖点栏目未覆盖事实清单")
    terms = ["# 卖点与配置释义", f'覆盖 {len(rows)} 款、{count} 条卖点原文。{count-unlinked} 条提到了词表中的至少一个术语。每款的完整定位、每条原文和其余未关联句保存在逐款索引内。词语出现仅供回查。',
             markdown_table(["原词", "通用还是品牌叫法", "是什么意思", "选品怎么看好坏", "本批出处举例", "证据"], [
                 [c["title"], c["term_scope"], c["result"], c["comparison"], "、".join(f"{sku} 行{rid} 栏{slot}" for sku,rid,slot in hits[c["id"]][:2])
                  or "配置原值", refs(c)] for c in cards])]
    fields = ["# 配置字段与源表核对", markdown_table(["字段", "用途", "字段解释或数据问题", "可回查知识"],
              [[f["field"],f["disposition"],f["result"],"、".join(f["knowledge_ids"])] for f in data["field_review"]])]
    for f in data["sample_checks"]:
        fields.append(f'## {f["title"]}\n\n{f["result"]}\n\n{f["use"]}')
    pairs = ["# 品牌术语与跨品牌功能对照",
             "每行比较一项功能。配置栏保留各款的登记原值，具体部件与指标回查同款原话。功能开关与文案出现出入时保留两处记录。"]
    def endpoint(sample):
        attrs = "、".join(f"{k}={v if v is not None else '未登记'}" for k,v in sample["attributes"].items())
        return (f'{sample["brand"]} {sample["model"]}（{sample["sku"]}，行{sample["row_id"]} 栏{sample["slot"]}）'
                f'　{"、".join(sample["feature_specs"])}　属性表：{attrs or "具体部件和数值取自卖点原文"}')
    for card in cards:
        if "benchmark" in card:
            pair = card["benchmark"]
            pairs.append("## " + card["title"] + " · " + pair["axis"])
            if pair.get("gap"):
                pairs.append(pair["gap"])
            else:
                pairs.append(markdown_table(["对照端", "原文与配置"], [
                    [name, endpoint(sample)] for name, sample in zip(("本款", "对方"), pair["samples"])]))
            pairs.append(pair["basis"])
    return {"卖点与配置释义.md":"\n\n".join(terms)+"\n","数据核对.md":"\n\n".join(fields)+"\n",
            "品牌术语与跨品牌功能对照.md":"\n\n".join(pairs)+"\n",
            "逐款原文索引.jsonl":"".join(json.dumps(row, ensure_ascii=False)+"\n" for row in rows)}
