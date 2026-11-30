"""Build GBrain pages from reviewed AC profiles, SKU memberships and channel evidence.

Usage: python scripts/export_ac_battlefield_graph.py INPUT.json OUTPUT_DIR --sha256 REVIEWED_DIGEST
The input is a reviewed snapshot. This exporter validates it and never scores a SKU.
"""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path


def _sha(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def _page(graph, title, kind, page_type, lines, code=None):
    meta = {"type": page_type, "title": title, "record_kind": kind,
            **{k: graph[k] for k in ("project_id", "category_code", "version", "period", "review_date")},
            "review_status": "accepted_for_test"}
    if code:
        meta["battlefield_code"] = code
    return "\n".join(["---", *(f"{k}: {json.dumps(v, ensure_ascii=False)}" for k,v in meta.items()),
                      "---", "", "# "+title, "", *lines]) + "\n"


def _membership_index(graph):
    period = graph["period"]
    if (graph["project_id"], graph["category_code"]) != ("catforge-test", "AC"):
        raise ValueError("Unexpected project or category")
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period):
        raise ValueError("Invalid observation month")
    if not graph["profiles"] or not graph["skus"]:
        raise ValueError("Empty review")
    for k in graph["skus"]:
        if not re.fullmatch(r"AC\d+", k):
            raise ValueError(f"Invalid SKU: {k}")
    by_market = defaultdict(lambda: defaultdict(list))
    seen = set()
    for r in graph["evidence"]:
        c, k, channel = r["market"], r["sku"], r["channel"]
        key = c, k, channel
        if key in seen or k not in graph["skus"] or c not in graph["profiles"]:
            raise ValueError(f"重复或未知的战场、SKU 或渠道: {key}")
        if not r["basis"] or not r["source"] or not r["reason"] or not r["links"]:
            raise ValueError(f"缺少归属证据: {key}")
        price = Decimal(r["price"])
        if not price.is_finite() or price <= 0:
            raise ValueError(f"无效渠道价格: {key}")
        channels = {"专业电商": "specialist", "平台电商": "platform"}
        related = {f"sources/ac-params-{period}-{k.lower()}",
                   *(f"sources/ac-claim-{period}-{k.lower()}-slot{i}" for i in range(1, 14))}
        sale = f"sources/ac-sales-{period}-{k.lower()}-{channels.get(channel, '')}"
        if channel not in channels or sale not in r["links"] or set(r["links"]) - related - {sale}:
            raise ValueError(f"证据来源与 SKU 或渠道不符: {key}")
        seen.add(key)
        by_market[c][k].append(r)
    actual = defaultdict(set)
    for c, p in graph["profiles"].items():
        if not re.fullmatch(r"S\d{2}", c) or len(by_market[c]) != p["count"] or not by_market[c]:
            raise ValueError(f"审核版战场人数不符: {c}")
        for k in by_market[c]:
            actual[k].add(c)
    for k, s in graph["skus"].items():
        if not actual[k] or sorted(actual[k]) != sorted(s["markets"]):
            raise ValueError(f"SKU 双向归属不一致: {k}")
    return by_market


def build(graph):
    """Return complete pages and the exact directed membership sets used for verification."""
    markets = _membership_index(graph)
    period = graph["period"]
    batch = f"sources/ac-batch-{period}"
    pages, expected = {}, {}
    index_lines = [f"成交观察月份 {period}，归属复核日期 {graph['review_date']}。[[{batch}]]", "",
                   f"{len(markets)} 个价值战场，{len(graph['skus'])} 款独立 SKU，"
                   f"{sum(len(v) for v in markets.values())} 个不同的 SKU 与战场组合，"
                   f"{len(graph['evidence'])} 条逐渠道入围依据。",
                   "一款产品可以进入多个战场。按渠道保留成交均价及入围依据。归属用于刻画竞争范围，销量与销额分配另行研究。", ""]
    for c, profile in sorted(graph["profiles"].items()):
        name = profile["name"]
        slug = f"wiki/concepts/ac-battlefield-{c.lower()}"
        month = f"analysis/ac-battlefield-{period}-{c.lower()}"
        index_lines.append(f"- {c} {name} · {profile['count']} 款 · [[{slug}]] 画像 · [[{month}]] 成员与依据")
        definition = [f"购买情境　{profile['context']}", "", f"可比较的机型与匹数　{profile['form_hp']}",
                      f"渠道成交预算　{profile['budget']}", "", "## 购买者、需求与产品定位", ""]
        for dimension, nodes in profile["dimensions"].items():
            definition.append(dimension+"　"+"、".join(f"{n['name']} [[{n['slug']}]]" for n in nodes))
            definition.append("")
        definition.extend(["具体购买收益　"+"、".join(profile["benefits"]), "", "## 入围依据", "",
                           profile["rule"], "", "本款宣传和空间适配推定逐项注明。每款产品在各渠道按当月实际成交均价核对。"])
        pages[slug] = _page(graph, f"{c} {name}", "battlefield_definition", "concept", definition, c)
        listing = [f"战场画像 [[{slug}]]。本月有 {profile['count']} 款，每款在本战场计一次。", "",
                   "## 同规格渠道均价范围", ""]
        prices = defaultdict(list)
        detail = []
        for k, records in sorted(markets[c].items()):
            s = graph["skus"][k]
            priority = (f"[[sources/ac-sku-{k.lower()}]] {s['model']} · {s['form']} · 匹数档 {s['hp']}"
                        f" · 制冷适用面积 {s['area']}（{s['area_basis']}）")
            detail += ["", priority, f"本款参数 [[sources/ac-params-{period}-{k.lower()}]]；面积来源 {s['area_ref']}"]
            for r in sorted(records, key=lambda v: v["channel"]):
                prices[s["form"], s["hp"], r["channel"]].append(Decimal(r["price"]))
                refs = " ".join("[["+t+"]]" for t in r["links"])
                detail.append(f"- {r['channel']} {r['price']} 元 · {r['basis']} · {r['reason']} · {r['source']} {refs}")
        for (form, hp, ch), values in sorted(prices.items()):
            listing.append(f"- {form} · 匹数档 {hp} · {ch} · {min(values):,.2f} 至 {max(values):,.2f} 元")
        listing.extend(["", "## SKU 与逐渠道依据", *detail])
        pages[month] = _page(graph, f"{c} {name} · {period} 成员与证据", "battlefield_members", "analysis", listing, c)
        expected[month] = sorted(markets[c])
    index_lines += ["", "## 审核输入指纹", "",
                    *(f"- {k} SHA-256 {v}" for k,v in sorted(graph["source_hashes"].items()))]
    pages[f"analysis/ac-battlefields-{period}"] = _page(
        graph, f"空调价值战场市场地图 · {period}", "battlefield_index", "analysis", index_lines)
    return pages, expected


def export(input_path, target, approved_sha256):
    """Stage deterministic Markdown and a machine-readable link and membership manifest."""
    data = input_path.read_bytes()
    input_hash = hashlib.sha256(data).hexdigest()
    if input_hash != approved_sha256:
        raise ValueError("Input does not match the reviewed SHA-256")
    graph = json.loads(data)
    pages, members = build(graph)
    links = {}
    for slug, body in pages.items():
        filename = target / "pages" / (slug+".md")
        filename.parent.mkdir(parents=True, exist_ok=True)
        filename.write_text(body, encoding="utf-8")
        links[slug] = sorted(set(re.findall(r"\[\[([a-z0-9/-]+)\]\]", body)))
    counts = Counter(len(s["markets"]) for s in graph["skus"].values())
    manifest = {"version": graph["version"], "period": graph["period"], "project_id": graph["project_id"],
                "input_sha256": input_hash,
                "pages": {k:_sha(v) for k,v in pages.items()}, "links":links, "members":members,
                "membership_distribution": dict(sorted(counts.items())), "evidence_rows":len(graph["evidence"])}
    (target/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sha256", required=True, help="Digest of the independently reviewed input")
    args = parser.parse_args()
    export(args.input, args.output, args.sha256)
