"""Run directed inter-brand comparisons on one category snapshot. Python standard library."""

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.sku_competition.matching import CROSS_FORM, budget, classify, comparison_scope, matches, product, rank, scoring_facts, size_scope, unique
from tools.sku_competition.reviewed_evidence import apply_reviews
from tools.value_battlefields.markets import cutpoints, positive, require


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def group(rows):
    index = defaultdict(list)
    for row in rows:
        index[row["SKU"]].append(row)
    return index


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def retail(folder, scope, market, roster):
    manifest = json.loads((folder / "manifest.json").read_bytes())
    require((manifest["category"], manifest["batch_key"]) == scope, "事实与画像快照不一致")
    path = folder / "nodes.jsonl"
    require(digest(path) == manifest["output_sha256"]["nodes"], "事实文件摘要不符")
    prices, quantities, refs, brands = {}, {}, {}, {}
    with path.open(encoding="utf8") as f:
        for line in f:
            node = json.loads(line)
            data = node["data"]
            sku = data.get("model_code")
            if sku not in roster:
                continue
            if node["kind"] == "sku":
                require(sku not in brands, "重复 SKU")
                brands[sku] = (data.get("registered_brand") or {}).get("brand_name")
            if (node["kind"] != "weekly_retail" or data["period_label"] != market["period"]
                    or data["channel"] not in market["channels"]):
                continue
            key = sku, data["channel"]
            require(key not in refs, "同周同渠道重复价格")
            refs[key] = node["id"]
            qty, amount = positive(data.get("quantity_units")), positive(data.get("amount_cny"))
            if qty and amount:
                quantities[key] = int(qty)
                require(quantities[key] == qty, "周销量须为整数")
                prices[key] = amount / qty
    require(brands == {sku: r["品牌"] for sku, r in roster.items()}, "事实品牌与市场名单不一致")
    for sku, row in roster.items():
        for ch in market["channels"]:
            known = positive(row[market["period"] + ch + "均价（元）"])
            price = prices.get((sku, ch))
            require((known is None and price is None) or
                    (known and price and abs(price - known) <= .011), f"{sku}/{ch} 周度价或缺失口径不一致")
    return prices, quantities, refs, manifest["output_sha256"]["nodes"]


def load(config_path, bindings_path):
    cfg = json.loads(config_path.read_bytes())
    bindings = json.loads(bindings_path.read_bytes())
    paths = {k: bindings_path.parent / v for k, v in bindings.items() if k != "brand" and v}
    market_path = config_path.parent / cfg["market_config"]
    market = json.loads(market_path.read_bytes())
    catalog = config_path.parent / cfg["criteria_config"]
    criteria = json.loads(catalog.read_bytes())
    require(criteria["category_code"] == cfg["category_code"] and criteria["project_id"] == cfg["project_id"],
            "关注点目录与配置范围不一致")
    cfg["labels"] = {g["code"]: g["name"] for g in criteria["groups"]}
    rows = read_csv(paths["roster"])
    roster = {r["SKU"]: r for r in rows}
    require(bool(roster) and len(roster) == len(rows), "名单为空或 SKU 重复")
    evidence = [group(read_csv(paths[k])) for k in ("reasons", "tasks", "scenes", "audiences")]
    require(all(set(e) <= roster.keys() for e in evidence), "购买依据含名单外 SKU")
    hashes = {k: digest(v) for k, v in paths.items() if v.is_file()}
    hashes.update(config=digest(config_path), market_config=digest(market_path), criteria=digest(catalog))
    profiles = {}
    snapshots = set()
    signature = hashlib.sha256()
    for sku in sorted(roster):
        row = roster[sku]
        blob = (paths["profiles"] / sku / "五维分析.json").read_bytes()
        signature.update(sku.encode() + hashlib.sha256(blob).digest())
        doc = json.loads(blob)
        require((doc["sku"], doc["brand"], doc["model"], doc["category_code"], doc["project_id"]) ==
                (sku, row["品牌"], row["型号"], cfg["category_code"], cfg["project_id"]), sku + " 画像身份不符")
        snapshots.add(doc["fact_snapshot"])
        profiles[sku] = product(row, doc, *(e[sku] for e in evidence), cfg)
    require(len(snapshots) == 1, "混合画像快照")
    hashes["profiles"] = signature.hexdigest()
    snapshot = snapshots.pop()
    review_path = paths.get("model_evidence")
    if review_path is None and cfg.get("reviewed_evidence_dir"):
        candidate = config_path.parent / cfg["reviewed_evidence_dir"] / (snapshot + ".json")
        if candidate.is_file():
            review_path = candidate
    if review_path is not None:
        apply_reviews(json.loads(review_path.read_bytes()), profiles, cfg, snapshot)
        hashes["model_evidence"] = digest(review_path)
    prices, quantities, refs, hashes["fact_nodes"] = retail(paths["facts"], (cfg["category_code"], snapshot), market, roster)
    references = defaultdict(list)
    checks = {}
    if "price_checks" in paths:
        for r in read_csv(paths["price_checks"]):
            sku = r["SKU"]
            require(sku in roster and sku not in checks and r["型号"] == roster[sku]["型号"], "价控核验表身份不符")
            checks[sku] = r[market["period"] + "有监测报价"]
        require(checks.keys() == roster.keys(), "价控核验表覆盖不全")
    for r in read_csv(paths["references"]) if "references" in paths else []:
        require(r["anchor"] in roster and r["peer"] in roster and r["kind"] in ("业务对照", "原声型号共现")
                and bool(r["evidence_id"]), "外部对照缺少型号或原行")
        references[r["anchor"], r["peer"]].append((r["kind"], r["evidence_id"]))
    base = group([{"SKU": r["基础市场"], "member": r["SKU"]} for r in rows])
    cuts = {name: cutpoints([[prices[i["member"], c] for i in items if (i["member"], c) in prices]
                             for c in market["channels"]], market) for name, items in base.items()}
    size_map = {}
    for ladder, steps in enumerate(cfg["size_ladders"]):
        for step, labels in enumerate(steps):
            for label in labels:
                require(label not in size_map, "规格重复")
                size_map[label] = (ladder, step)
    require(all(r["原始规格"] in size_map for r in rows), "新规格须配置相邻关系")
    return (bindings["brand"], paths["output"], cfg, market, profiles, prices, quantities, refs,
            references, cuts, size_map, snapshot, hashes, checks)


def compare(anchor, peer, scope, cfg, market, cuts, prices, ref_ids, references, checks, scope_note=""):
    ids = anchor.sku, peer.sku
    external = references.get(ids, [])
    business = any(kind == "业务对照" for kind, _ in external)
    chs = market["channels"]
    budgets = {c: budget(prices.get((ids[0], c)), prices.get((ids[1], c)), cuts, market) for c in chs}
    match, conflicts = matches(anchor, peer, cfg, business, cross_form=scope == CROSS_FORM)
    if scope == CROSS_FORM:
        match = [m for m in match if m.left.criterion in cfg["different_form"]["criteria"]]
    status, reason, qualified = classify(anchor, peer, scope, budgets, match, conflicts, external, cfg)
    # Report the scope of every admitted substitution. Several narrow responses need not
    # add up to a single competitor promise meeting the whole compound question.
    by_pair = defaultdict(list)
    for m in match:
        by_pair[m.left.question, m.right.question].append(m)
    scope_notes = []
    labels = cfg["labels"]
    for (qa, qb), pairs in by_pair.items():
        covered = {m.left.criterion for m in pairs}
        remaining = {k for k, rows in anchor.by_code.items() if k not in covered and any(r.question == qa for r in rows)}
        notes = f"{qa}↔{qb} " + "、".join(labels.get(k, k) for k in sorted(covered))
        if remaining:
            notes += "优先时可比，本题另有" + "、".join(labels.get(k, k) for k in sorted(remaining)) + "待核"
        scope_notes.append(notes)
    row = {"本品SKU": anchor.sku, "本品型号": anchor.row["型号"], "基础市场": anchor.row["基础市场"],
           "候选SKU": peer.sku, "候选品牌": peer.row["品牌"], "候选型号": peer.row["型号"],
           "候选基础市场": peer.row["基础市场"], "结论": status, "名次": "", "综合分": "",
           "认定或未认定原因": reason, "规格关系": scope, "规格可比条件及依据": scope_note,
           "本品画像复核来源": anchor.review_source, "候选画像复核来源": peer.review_source,
           "适用渠道": unique(qualified), "本品购买问题": unique(m.left.text for m in match),
           "候选购买问题": unique(m.right.text for m in match), "取舍条件": unique(m.condition for m in match),
           "逐题已证取舍": unique(scope_notes),
           "本品直接依据": unique(m.left.cite() for m in match), "候选直接依据": unique(m.right.cite() for m in match),
           "本品选择标准": unique(m.left.standard for m in match), "候选选择标准": unique(m.right.standard for m in match),
           "本品厂家引文": unique(m.left.quote for m in match), "候选厂家引文": unique(m.right.quote for m in match),
           "配套直接依据": unique(m.supporting for m in match),
           "本品核心问题": unique(x.name for rs in anchor.by_code.values() for x in rs if x.question in anchor.core),
           "候选核心问题": unique(x.name for rs in peer.by_code.values() for x in rs if x.question in peer.core),
           "本品价值主张": anchor.proposal, "候选价值主张": peer.proposal, "本品候选价值驱动因素": anchor.drivers,
           "候选价值驱动因素": peer.drivers,
           "共同战场": unique(sorted(set().union(*(m.left.fields & m.right.fields for m in match)))),
           "共同任务": unique(sorted(set().union(*(m.left.tasks & m.right.tasks for m in match)))),
           "共同场景": unique(sorted(set().union(*(m.left.scenes & m.right.scenes for m in match)))),
           "共同客群": unique(sorted(set().union(*(m.left.audiences & m.right.audiences for m in match)))),
           "历史对照或原声共现": unique(k + " " + s for k, s in external),
           "本品当周有监测报价": checks.get(anchor.sku, "未提供"), "候选当周有监测报价": checks.get(peer.sku, "未提供"),
           "价格比较": "已比较同周同渠道成交价" if any(v[0] is not None for v in budgets.values()) else "跳过，缺同周同渠道成交价"}
    features = scoring_facts(match)
    row["计分事实"] = unique(sorted(features))
    for ch in chs:
        for i, label in zip(ids, ("本品", "候选")):
            row[ch + label + "价"] = "" if (i, ch) not in prices else f"{prices[i,ch]:.2f}"
            row[ch + label + "价格依据"] = ref_ids.get((i, ch), "")
        row[ch + "预算"] = budgets[ch][2]
        row[ch + "分"] = ""
    return dict(row=row, channels=qualified, budgets=budgets, features=features)


def export_csv(path, rows, header):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def overview_report(brand, period, overview):
    ordered = sorted(overview, key=lambda r: (r["基础市场"], -r["认定"], r["本品SKU"]))
    lines = [f"# {brand}竞品核对 · {period}", "",
             "按同一购买问题、适用范围和双方直接证据认定。只在有同周同渠道成交价时核对预算。",
             "逐题已证取舍列标明客户优先考虑哪个利益时两款可比。完整购买意图、双方原文编号、渠道价格及计分事实见逐款竞品全榜。",
             "综合分按榜内两两比较的已证优势计分。三款都有同渠道价时加入价格，其余比较只用购买利益。同分并列。", "",
             "| 基础市场 | 本品型号 | 候选 | 认定 | 待核 | 排除 | 其中跳过价格的认定项 | 最高分候选（含并列） |",
             "|---|---|---:|---:|---:|---:|---:|---|"]
    for r in ordered:
        cells = [r[k] for k in ("基础市场", "本品型号", "候选", "认定", "待核", "排除", "认定且跳过价格")]
        cells.append(r["最高分竞品（含并列）"] or "—")
        lines.append("| " + " | ".join(str(x).replace("|", "／") for x in cells) + " |")
    return "\n".join(lines) + "\n"


def run(config, bindings):
    (brand, out, cfg, market, products, prices, quantities, refs, references, cuts, size_map,
     snapshot, hashes, checks) = load(config, bindings)
    anchors = [p for p in products.values() if p.row["品牌"] == brand]
    require(bool(anchors), "本品品牌没有 SKU")
    minimum = cfg.get("minimum_competitors", 3)
    require(type(minimum) is int and minimum > 0, "每款最低竞品数必须为正整数")
    family = {brand}.union(*(group for group in cfg["brand_groups"] if brand in group))
    results, overview = [], []
    peers = [p for p in products.values() if p.row["品牌"] not in family]
    for a in anchors:
        items = []
        allow_cross_form = not any(size_scope(a.row, b.row, size_map, market) == "同基础市场" for b in peers)
        for b in peers:
            scope, note = comparison_scope(a, b, size_map, market, cfg, allow_cross_form)
            if scope:
                items.append(compare(a, b, scope, cfg, market, cuts[a.row["基础市场"]], prices, refs, references, checks, note))
        admitted = [i for i in items if i["row"]["结论"] == "认定"]
        qty = {c: quantities.get((a.sku, c), 0) for c in market["channels"]}
        rank(admitted, qty)
        for item in admitted:
            r = item["row"]
            r.update(名次=item["rank"], 综合分=f"{item['score']:.2f}")
            r.update({c + "分": f"{s:.2f}" for c, s in item["scores"].items()})
        items.sort(key=lambda i: ({"认定": 0, "待核": 1, "排除": 2}[i["row"]["结论"]],
                                  i.get("rank", 0), i["row"]["候选SKU"]))
        rows = [i["row"] for i in items]
        results.extend(rows)
        counts = Counter(r["结论"] for r in rows)
        overview.append({"本品SKU": a.sku, "本品型号": a.row["型号"], "基础市场": a.row["基础市场"],
                         "本品价值主张": a.proposal, "候选": len(items), "认定": len(admitted),
                         "待核": counts["待核"], "排除": counts["排除"],
                         "有同期价格": "是" if any(qty.values()) else "否",
                         "当周有监测报价": checks.get(a.sku, "未提供"),
                         "认定且跳过价格": sum(r["价格比较"].startswith("跳过") for r in rows if r["结论"] == "认定"),
                         "最高分竞品（含并列）": unique(r["候选品牌"] + " " + r["候选型号"] for r in rows if r["名次"] == 1),
                         **{c+"本品销量": n for c, n in qty.items()}})
    out.mkdir(parents=True, exist_ok=True)
    header = list(results[0]) if results else ["本品SKU", "候选SKU", "候选型号", "结论", "名次", "综合分"]
    export_csv(out / "逐款竞品全榜.csv", [r for r in results if r["结论"] == "认定"], header)
    export_csv(out / "逐对候选核验.csv", results, header)
    export_csv(out / "本品汇总.csv", overview, list(overview[0]))
    (out / "品牌竞品概览.md").write_text(overview_report(brand, market["period"], overview), encoding="utf8")
    summary = dict(project_id=cfg["project_id"], category_code=cfg["category_code"], version=cfg["version"],
                   brand=brand, period=market["period"], snapshot=snapshot, price_bands=cuts, input_hashes=hashes,
                   anchors=len(anchors), candidates=len(results), statuses=dict(Counter(r["结论"] for r in results)),
                   uncovered=[r["本品SKU"] for r in overview if not r["认定"]],
                   minimum_competitors=minimum,
                   below_minimum={r["本品SKU"]: r["认定"] for r in overview if r["认定"] < minimum},
                   review_status="算法认定，待业务审阅", excluded_brand_group=sorted(family))
    (out / "运行摘要.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--bindings", type=Path, required=True)
    args = parser.parse_args()
    s = run(args.config, args.bindings)
    print(s["anchors"], s["candidates"], s["statuses"])
    if s["below_minimum"]:
        gaps = "、".join(f"{sku}({n}款)" for sku, n in s["below_minimum"].items())
        parser.exit(2, f"竞品覆盖不足 {s['minimum_competitors']} 款，须回查候选范围与事实依据：{gaps}\n")
