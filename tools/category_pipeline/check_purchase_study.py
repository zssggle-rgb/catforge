"""Verify internal purchase hypotheses against the sealed roster, profiles and channel weeks.

This verifies attribution, coverage and comparability, not the persuasiveness of an argument.
"""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from unicodedata import normalize

from check_action_replay import load_checked
from check_operating_decisions import close, ratio, require


def records(path):
    return map(json.loads, path.read_text(encoding="utf-8").splitlines())


def verify_product(product, graph):
    sku = product["sku"]
    require(sku == graph["identity"]["sku"], "串款")
    ctx = product.get("purchase")
    refs = defaultdict(set)
    for source in product["sources"]:
        for link in source["links"]:
            for h in link["reasons"]:
                refs[h, link["standard"]].add(source["evidence_id"])
    if not ctx:
        require(not refs, "有已核原文但遗漏画像")
        return
    require(ctx["sku"] == sku and ctx["review_status"] == "internal", "越过授权主体或用途")
    if ctx["position"]:
        pos = graph["position"]
        expected = [graph["passages"][r]["evidence_id"]+"/"+r for r in pos["refs"]]
        require(expected and ctx["position_refs"] == expected and ctx["position"] == pos["text"], "定位无出处")
    audiences = {v["evidence_id"]: v["description"] for v in graph.get("audiences", {}).values()}
    require(ctx["audience"].items() <= audiences.items(), "客群无依据")
    parents = {v.rsplit("/", 1)[0] for rows in refs.values() for v in rows}
    titles = {v["evidence_id"]:v.get("title") for v in graph["sources"].values()
              if v["kind"] == "selling_point" and v["evidence_id"] in parents}
    require(ctx["headings"].items() <= titles.items(), "原文标题越界")
    actual = {}
    for h, item in ctx["reasons"].items():
        origin = graph["reasons"][h]
        require(item["benefit"] == origin["text"] and item["role"] == origin["role"], "理由或角色被改写")
        for row in item["uses"]:
            code = row["standard"]
            need = graph["demand"][code]["need"]
            criterion = graph["standards"][code]
            require(row["question"] == (criterion.get("question") or need.get("question")) and
                    row["task"] == need.get("task") and row["scene"] == need.get("scene") and
                    row["criterion"] == criterion.get("compare"), "购买语境与原始需求不符")
            require(code in origin["standards"] and (h, code) not in actual, "路径重复或错位")
            actual[h, code] = set(row["evidence"])
    require(actual == refs, "路径漏读或补造")


def verify_market(market, pair, own, other, field):
    def metric(s, period, k=field):
        return sum(Decimal(x[k]) for x in s[period])

    def gap(a, b):
        x, y = [ratio(metric(s, slice(None), "revenue"), metric(s, slice(None), "units"), 1)
                for s in (a, b)]
        return None if x is None or y is None else x-y

    def windows(period):
        a, b = own[period], other[period]
        return [(a,b)] + [(a[:i]+a[i+1:], b[:i]+b[i+1:]) for i in range(len(a))]

    def share(a,b):
        x, y = metric(a, slice(None)), metric(b, slice(None))
        return ratio(x, x+y)
    before, now = slice(0, 4), slice(4, 8)
    left, right = windows(before), windows(now)
    values = [gap(*v) for v in right]
    direction = None
    if all(v is not None for v in values):
        direction = "A" if min(values) > Decimal(".005") else "B" if max(values) < Decimal("-.005") else None
    require(market["higher"] == direction, "成交价方向不稳")
    for k, w in enumerate((before, now)):
        close(str(market["own"][k]), metric(own, w))
        close(str(market["other"][k]), metric(other, w))
        close("未知" if market["gap"][k] is None else str(market["gap"][k]), gap(own[w], other[w]))
    shares = [share(*v) for v in left+right]
    if None in shares:
        require(market["shift"] is None and not market["weak"], "缺分母判定压力")
    else:
        changes = [share(*b)-share(*a) for a in left for b in right]
        for k, f in enumerate((min, max)):
            close(str(market["shift"][k]), f(changes))
        require(market["weak"] == (round(max(changes), 2) < 0), "抗波动判断不符")
        total = metric(own, now)+metric(other, now)
        close(str(market["delta"]), metric(own, now)-total*shares[0]/100)
    require(market["channel"] == pair["channel"], "渠道错位")


def verify_counters(pair, products):
    def canonical(text):
        return " ".join(normalize("NFKC", text).lower().split())

    def unique_fields(product):
        fields = defaultdict(list)
        for row in product["sources"]:
            if row["kind"] == "parameter" and row.get("field"):
                fields[row["field"]].append(row)
        return {k: v[0] for k, v in fields.items() if len(v) == 1}

    a, b = map(unique_fields, products)
    expected = {k: dict(field=k, label=a[k]["label"], a=a[k]["value"], b=b[k]["value"],
                        refs=[a[k]["evidence_id"], b[k]["evidence_id"]]) for k in a.keys() & b.keys()}
    require(len(pair["fields"]) == len(expected) and all(row == expected.get(row["field"])
            for row in pair["fields"]) and expected.keys() == {r["field"] for r in pair["fields"]}, "参数错配")
    require(pair["view"]["registration"] == [[r["label"], r["a"], r["b"]] for r in pair["fields"]],
            "模型参数改变")
    left, right = (p["purchase"]["headings"] for p in products)
    titles = {(i, j, x) for i, x in left.items() for j, y in right.items() if canonical(x) == canonical(y)}
    require(titles == {(*v["refs"], v["text"]) for v in pair["headings"]} and
            set(pair["view"].get("sharedManufacturerClaims", [])) == {v[2] for v in titles}, "共同标题遗漏或错配")


def verify_plan(plan, data, stats):
    inputs = data["decision_inputs"]
    own = data["own"]["identity"]["sku"]
    scope = plan["scope"]
    require(scope["sku"] == own and scope["edition"] == inputs["edition"] and
            scope["version"] == data["version"] and scope["weeks"] == inputs["weeks"]
            and data["scope"].items() <= scope.items(), "范围不符")
    other = {p["sku"]:p for p in inputs["products"] if p["sku"] != own}
    index = {p["sku"]:p for p in plan["index"]}
    require(index.keys() == other.keys() and len(index) == len(plan["index"]), "遗漏或新增对照")
    channels = {p["channel"] for p in inputs["panels"]}
    for row in index.values():
        require(all(m["channel"] in channels for m in row["markets"]), "新增未授权渠道")
    stats["directions"] += len(index)
    stats["direct"] += sum(bool(p["common"]) for p in index.values())
    for panel in inputs["panels"]:
        ch = panel["channel"]
        series = panel["series"]
        for sku, p in index.items():
            require((p["role"],p["model"]) == (other[sku]["role"],other[sku]["model"]), "对象关系不符")
            matched = [m for m in p["markets"] if m["channel"] == ch]
            valid = (own in panel["included"] and panel["comparable"] >= 2 and all(series[sku]) and
                     all(series[own]) and all(sum(Decimal(v["units"]) for v in a) > 0
                                             for a in (panel["totals"][:4],panel["totals"][4:])))
            require(len(matched) == int(valid), "跨期记录不完整")
            if matched:
                field = "revenue" if scope["goal"] == "销额" else "units"
                verify_market(matched[0], panel, series[own], series[sku], field)
                stats["markets"] += 1
        for role in {r["role"] for r in index.values()}:
            group = [r for r in index.values() if r["role"] == role]
            pairs = [(r, m) for r in group for m in r["markets"] if m["channel"] == ch]
            weak = [(r,m) for r,m in pairs if m["weak"]]
            flagged = [m["delta"] for r,m in weak if dict(kind="pressure",channel=ch) in r["focus"]]
            require(flagged == ([min(m["delta"] for _,m in weak)] if weak else []), "主要压力对象遗漏")
            prices = [(r,abs(m["gap"][1])) for r,m in pairs if m["gap"][1] is not None]
            require([v for r,v in prices if ch in r["priceReference"]] ==
                    ([min(v for _,v in prices)] if prices else []), "价格参照错位")
    members = {p["sku"]:p for p in inputs["products"]}
    require(set(plan["pairs"]) == {s for s,r in index.items() if r["focus"] and
                                 members[own].get("purchase") and other[s].get("purchase")}, "研究遗漏或越界")
    for sku, pair in plan["pairs"].items():
        require(pair["view"]["markets"] == index[sku]["markets"], "模型市场输入错位")
        verify_counters(pair, (members[own], members[sku]))
        for side, product in (("A", members[own]), ("B", members[sku])):
            original = product["purchase"]
            seen = pair[side.lower()]
            quotes = {s["evidence_id"]:s["value"] for s in product["sources"]}
            links = {s["evidence_id"]:s["links"] for s in product["sources"]}
            require(seen["sku"] == product["sku"] and seen["position"] == original["position"], "画像错配")
            require(set(seen["uses"]) == {side+h for h in original["reasons"]}, "模型遗漏理由")
            view = pair["view"][side]
            require(view["position"] == original["position"] and
                    set(view["audience"]) == set(original["audience"].values()) and
                    seen["uses"].keys() == view["reasons"].keys(), "模型画像不一致")
            for key, value in seen["uses"].items():
                reason = original["reasons"][key[1:]]
                require(value["benefit"] == reason["benefit"] and value["role"] == reason["role"], "理由错配")
                expected = {quotes[ref] for path in reason["uses"] for ref in path["evidence"]}
                model = view["reasons"][key]
                situations = {" · ".join(filter(None, (u["task"], u["scene"], u["criterion"] or u["question"])))
                              for u in reason["uses"]}
                require(expected == set(model["claims"]), "引文错配")
                require(situations == set(model["situations"]) and model["role"] == reason["role"] and
                        model["benefit"] == reason["benefit"], "模型购买语境错配")
                require(len(value["paths"]) == len(reason["uses"]), "引用路径缺失")
                for actual, path in zip(value["paths"], reason["uses"]):
                    fields = {f for ref in path["evidence"] for link in links[ref]
                              if link["standard"] == path["standard"] and key[1:] in link["reasons"]
                              for f in link["parameters"]}
                    require(set(actual["fields"]) == fields and actual["standard"] == path["standard"]
                            and set(actual["evidence"]) == set(path["evidence"]), "理由与登记参数错连")


def check_results(plans, paths):
    pairs = {pair["key"]:pair for p in plans for pair in p["pairs"].values()}
    require(len(pairs) == sum(len(p["pairs"]) for p in plans), "重复比较")
    stats = Counter()
    for fname in paths:
        for row in records(fname):
            require(row["id"] in pairs and row.get("result") and 1 <= len(row["attempts"]) <= 2,
                    "答复重复、缺失或越界")
            pair = pairs.pop(row["id"])
            r = row["result"]
            require((r["key"],r["subject"],r["partner"]) ==
                    (pair["key"],pair["a"]["sku"],pair["b"]["sku"]), "答复跨款")
            stats["pairs"] += 1
            stats["calls"] += len(row["attempts"])
            for k in ("entry","choice","premium"):
                stats[k] += len(r[k])
                for item in r[k]:
                    left, right = set(item["left"]), set(item["right"])
                    require((left or right) and left <= pair["a"]["uses"].keys()
                            and right <= pair["b"]["uses"].keys(), "选择依据越界")
                    require(k != "entry" or (left and right), "共同利益只有一方")
                    require(item["kind"] == k and item["status"] == (
                        "双边线索待核" if left and right else "单方线索待补"), "证据状态错误")
                    uses = [p for side, ids in (("a", left), ("b", right)) for h in ids
                            for p in pair[side]["uses"][h]["paths"]]
                    fields = {v for p in uses for v in p["fields"]}
                    origins = {v.rsplit("/", 1)[0] for p in uses for v in p["evidence"]}
                    require(item["counter"] == {
                        "equalFields": [v for v in pair["fields"] if v["field"] in fields and v["a"] == v["b"]],
                        "commonTitles": [t for t in pair["headings"] if origins.intersection(t["refs"])]},
                        "共同依据遗漏或误挂")
                    if k == "premium":
                        allowed = {"A" if left else "", "B" if right else ""}
                        require(item["applicable"] and item["applicable"] == [
                            dict(channel=m["channel"], side=m["higher"]) for m in pair["view"]["markets"]
                            if m["higher"] in allowed], "价差假设渠道或高价方错误")
    require(not pairs, "未覆盖全部重点配对")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs","baseline","pack","plans"):
        parser.add_argument("--"+name, required=True, type=Path)
    for name in ("baseline","pack"):
        parser.add_argument("--"+name+"-sha256", required=True)
    parser.add_argument("answers", nargs="*", type=Path)
    args = parser.parse_args()
    require(sha256(args.baseline.read_bytes()).hexdigest() == args.baseline_sha256, "基线改变")
    manifest = load_checked(args.pack/"manifest.json", args.pack_sha256)
    graph = load_checked(args.pack/"basis.json", manifest["files"]["basis.json"])["profiles"]
    plans = list(records(args.plans))
    stats = Counter()
    seen = set()
    for prior, fresh, plan in zip(records(args.baseline), records(args.inputs), plans, strict=True):
        data, old = fresh["data"], prior["data"]
        inputs = data["decision_inputs"]
        require(inputs["edition"] == manifest["edition"] and old["version"] == data["version"] and
                old["scope"] == data["scope"] and fresh["key"] == prior["key"], "资料混版")
        verify_plan(plan, data, stats)
        for p in inputs["products"]:
            verify_product(p, graph[p["sku"]])
            if p["sku"] not in seen:
                seen.add(p["sku"])
                stats["reasons"] += len((p.get("purchase") or {}).get("reasons", {}))
            p.pop("purchase", None)
        require(inputs == old["decision_inputs"], "擅改原始证据、周表或名单")
    stats["subjects"], stats["participants"] = len(plans), len(seen)
    if args.answers:
        stats.update(check_results(plans, args.answers))
    print(json.dumps(stats))


if __name__ == "__main__":
    main()
