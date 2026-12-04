"""Compare refrigerator offers for a shared purchase purpose and a common channel."""
import argparse
import csv
import gzip
import io
import json
import re
from bisect import bisect_left
from collections import Counter, defaultdict
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from category_link_views import write_table
from competitor_graph import COMPARISONS, EVIDENCE, ROSTER
from graph_material import clean, records, save_batch, sha
from review_category_graph import SCOPE, load, verified


@contextmanager
def zipped(path):
    with path.open("wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, filename="") as compressed:
        with io.TextIOWrapper(compressed, encoding="utf-8", newline="") as stream:
            yield stream


def volume_evidence(fact, rows):
    raw = str((fact["parameters"] or {}).get("b15", ""))
    if not raw.isdigit() or int(raw) <= 0:
        return None
    # Require an independently located litre claim. Never use a model-number suffix as volume.
    rx = re.compile(r"(?:整机(?:总)?容[量积]|总容[积量])\s*(?:达|为|约|高达)?\s*(\d+)\s*(?:L|升)"
                    + r"|(?<![\d.])(\d+)\s*(?:升|L)(?:整机|海量总|超大总|总容[积量]|大容量|超大容量)", re.I)
    seen = {}
    for row in rows:
        for field in ("title", "description"):
            text = row["fields"].get(field, "")
            for mt in rx.finditer(text):
                if re.search(r"(?:冷冻|冷藏|变温|抽屉)(?:区|室|舱)?$", text[max(0, mt.start()-4):mt.start()]):
                    continue
                n = int(mt[1] or mt[2])
                seen.setdefault(n, {"litres": n, "field": field, "evidence_id": row["evidence_id"], "quote": mt[0]})
    return seen.get(int(raw)) if len(seen) == 1 else None


NUMBER = r"(\d+(?:\.\d+)?)\s*(mm|cm|毫米|厘米)"
DIMENSIONS = {
    "depth_mm": [r"(?:机身深度|整机深度|机身厚度|箱体深度)\s*(?:仅为|为|仅|约)?\s*" + NUMBER,
                 NUMBER + r"(?:纤薄机身|超薄机身|机身厚度|箱体厚度|超薄平嵌|超薄零嵌)"],
    "width_mm": [r"(?:机身宽度|整机宽度|机身宽)\s*(?:仅为|为|仅|约)?\s*" + NUMBER,
                 NUMBER + r"(?:超窄机身|窄机身|机身宽度|宽机身)"],
    "area_m2": [r"(?:占地面积|占地)\s*(?:仅约|仅为|约|仅|为)?\s*(\d+\.\d+)\s*(平方米|平米|㎡|m²)"],
}


def installation_evidence(rows):
    found = {}
    for key, patterns in DIMENSIONS.items():
        values = {}
        for row in rows:
            for field in ("title","description"):
                for pattern in patterns:
                    for match in re.finditer(pattern, row["fields"].get(field, ""), re.I):
                        value = Decimal(match[1]) * (10 if match[2].lower() in ("cm","厘米") else 1)
                        if value > 0:
                            values.setdefault(value, {"value": format(value.normalize(), "f"), "field":field,
                                                      "evidence_id":row["evidence_id"], "quote":match[0]})
        # Multiple incompatible measurements can refer to enclosure/door/body or different models.
        if len(values) == 1:
            found[key] = next(iter(values.values()))
    return found


def channel_prices(fact):
    result = {}
    for row in fact["trades"]:
        key = clean(row["channel"])
        if key in result:
            raise ValueError(f"重复渠道 {fact['sku']} {key}")
        if key and row["amount"] is not None and row["quantity"] is not None and min(row["amount"], row["quantity"]) > 0:
            result[key] = {"avg": Decimal(str(row["amount"])) / Decimal(str(row["quantity"])),
                           "source_rows": row["raw_row_ids"]}
    return result


def entry(battle, profile, params, volume, evidence):
    a, sc, task = (battle[k] for k in ("audience", "scene", "task"))
    if a not in profile["audience"]:
        return "缺该购买需求的定位", {}
    if not any(c in profile["concern"] for c in battle["concerns"]):
        return "缺同款关注点", {}
    scenes = {r["evidence_id"] for r in profile["scene"].get(sc, [])}
    tasks = {r["evidence_id"] for r in profile["task"].get(task, [])}
    supports = profile.get("audience_support", {}).get(a, {})
    sell = {r["evidence_id"] for code in battle["support"] for r in supports.get(code, [])}
    shared = sorted(scenes & tasks & sell)
    if not shared:
        return "缺同一原文中的场景、任务与卖点支撑", {}
    kind = battle["technical_condition"]
    if kind == "built_in" and params.get("refrigerator_type") not in {"零嵌","平嵌","自由嵌入式"}:
        return "嵌入形态与结构化规格待核", {}
    if kind == "volume" and (not volume or volume["litres"] <= 500):
        return "缺大于500升的本款整机容积双源证据", {}
    if kind == "ice" and params.get("ice_maker") not in {"内嵌式", "外置式"}:
        return "制冰主张与制冰装置规格待核", {}
    # Keep the joint claim as well as a separate targeting statement for each member.
    row = evidence[shared[0]]
    return "入围", {"targeting": profile["audience"][a][0], "joint_ids": shared,
                   "claim": {"evidence_id": shared[0], "quote": row["fields"].get("description") or row["fields"].get("title") or row["fields"]["tag"]}}


def compare(left, right, kind, bounds):
    if kind in {"space","built_in"}:
        keys = ["depth_mm"] if kind == "built_in" else ["width_mm","area_m2"]
        observed = [k for k in keys if k in left["dimensions"] and k in right["dimensions"]]
        if not observed:
            return "待核", "缺双方可对照的同口径机身或占地标称值", {}
        if (kind == "built_in" and left["fit_type"] != right["fit_type"]
                or any(left["dimensions"][k]["value"] != right["dimensions"][k]["value"] for k in observed)):
            return "同场观察", "嵌装形态或标称空间条件有别", {}
    if not left["volume"] or not right["volume"] or not left["door"] or not right["door"]:
        return "待核", "门型或有双源依据的总容积缺失", {}
    if left["door"] != right["door"] or bisect_left(bounds["capacity_upper_l"], left["volume"]["litres"]) != bisect_left(bounds["capacity_upper_l"], right["volume"]["litres"]):
        return "同场观察", "门型或容积段不同", {}
    if kind == "ice" and left["ice"] != right["ice"]:
        return "同场观察", "制冰装置类型不同", {}
    common = sorted(left["prices"].keys() & right["prices"].keys())
    if not common:
        return "待核", "缺共同成交渠道", {}
    matched = {c:(left["prices"][c]["avg"], right["prices"][c]["avg"]) for c in common
               if bisect_left(bounds["price_upper_yuan"], left["prices"][c]["avg"]) ==
               bisect_left(bounds["price_upper_yuan"], right["prices"][c]["avg"])}
    return ("通过", "同用途、同细分门型、同容积段、同渠道同价段", matched) if matched else ("同场观察", "共同渠道成交价段不同", {})


def build(material: Path, profiles: Path, config_path: Path, out: Path):
    config, meta, receipt = load(config_path), verified(material), verified(profiles)
    if (meta["category_code"] != "REFRIGERATOR" or any(meta[k] != receipt[k] for k in SCOPE)
            or receipt["config_sha256"] != sha(config_path) or receipt["material_sha256"] != sha(material / "manifest.json")):
        raise ValueError("冰箱、定位图和市场配置的范围或指纹不一致")
    books = {r["sku"]:r for r in records(profiles / "profiles.jsonl")}
    facts = {r["sku"]:r for r in records(material / "sku_facts.jsonl")}
    if facts.keys() != books.keys():
        raise ValueError("型号分母不一致")
    evidence = {r["evidence_id"]:r for r in records(material / "evidence.jsonl") if r["role"] == "claim"}
    by_sku = defaultdict(list)
    for row in evidence.values():
        by_sku[row["sku"]].append(row)
    specs, roster, members, decisions = {}, {}, defaultdict(dict), []
    for sku, fact in sorted(facts.items()):
        p = fact["parameters"] or {}
        volume = volume_evidence(fact, by_sku[sku])
        specs[sku] = {"volume":volume,"door":clean(p.get("door_diverse")),"ice":clean(p.get("ice_maker")),
                      "dimensions":installation_evidence(by_sku[sku]),"fit_type":clean(p.get("refrigerator_type")),
                      "prices":channel_prices(fact)}
        roster[sku] = {"brand":fact["brand"],"model":fact["model"],"markets":{}, "passed":[]}
        for b in config["battlefields"]:
            state, trace = entry(b, books[sku], p, volume, evidence)
            code = b["code"]
            decisions.append([sku,fact["brand"],fact["model"],code,b["name"],state,
                              trace.get("targeting",{}).get("evidence_id",""),",".join(trace.get("joint_ids",[]))])
            if state == "入围":
                members[code][sku] = trace
                roster[sku]["markets"][code] = {"passed":[]}

    def generate(stage):
        states = Counter()
        columns = ["SKU","品牌","型号","战场码","战场","判定","定位来源","共同场景任务卖点来源"]
        write_table(stage / "战场成员.tsv", columns, (row for row in decisions if row[5] == "入围"))
        write_table(stage / "战场入围依据.tsv", columns, decisions)
        with zipped(stage / EVIDENCE) as f:
            for sku, spec in specs.items():
                f.write(json.dumps(dict(sku=sku, **spec, markets={k: ms[sku] for k,ms in members.items() if sku in ms}),
                                   ensure_ascii=False, default=str) + "\n")
        with zipped(stage / COMPARISONS) as f:
            writer = csv.writer(f, delimiter="\t", lineterminator="\n")
            writer.writerow("目标 战场 对手 状态 原因 名次 可算分 未知分 目标可比价 对手可比价 渠道 证据 各通过渠道成交价".split())
            for battle in config["battlefields"]:
                code, kind = battle["code"], battle["technical_condition"]
                pool = members[code]
                for target, lhs in pool.items():
                    entries = []
                    for peer, rhs in pool.items():
                        if target == peer or facts[target]["brand"] == facts[peer]["brand"]:
                            continue
                        state, reason, prices = compare(specs[target], specs[peer], kind, config["comparison"])
                        channel = min(prices, key=lambda k: (abs(prices[k][0] - prices[k][1]), k)) if prices else ""
                        x,y = prices.get(channel, (None,None))
                        gap = abs(x-y) if prices else Decimal("Infinity")
                        proof = {"purchase_matches":{code:{"label":battle["name"],"target":lhs,"peer":rhs}}} if prices else {}
                        entries.append((gap,peer,state,reason,x,y,channel,proof,prices))
                    passed = roster[target]["markets"][code]["passed"]
                    for gap,peer,state,reason,x,y,channel,proof,prices in sorted(entries, key=lambda t:(t[0],t[1])):
                        states[state] += 1
                        if prices:
                            passed.append(peer)
                        writer.writerow([target,code,peer,state,reason,len(passed) if prices else "","","",
                                         round(x,2) if prices else "",round(y,2) if prices else "",channel,
                                         json.dumps(proof,ensure_ascii=False),json.dumps(prices,ensure_ascii=False,default=str)])
        for v in roster.values():
            v["passed"] = sorted({s for m in v["markets"].values() for s in m["passed"]})
        (stage / ROSTER).write_text(json.dumps(roster, ensure_ascii=False, sort_keys=True))
        return {**{k:meta[k] for k in SCOPE},"version":config["version"],"rule_version":config["version"],
                "config_sha256":sha(config_path),"profiles_sha256":sha(profiles / "manifest.json"),
                "material_sha256":sha(material / "manifest.json"),"review_status":"market_comparison_candidate",
                "confidence":"manufacturer_positioning_and_common_channel","targets":len(roster),"pool_skus":len(roster),
                "memberships":{code:len(products) for code, products in members.items() if products},
                "states":dict(states),"pair_rows":sum(states.values()),"unique_passed":sum(len(v["passed"]) for v in roster.values())}
    return save_batch(out, generate)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("material","profiles","config_path","out"):
        parser.add_argument("--" + key.replace("_", "-"), required=True, type=Path)
    print(json.dumps(build(**vars(parser.parse_args())), ensure_ascii=False))
