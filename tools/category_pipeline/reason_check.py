"""Business acceptance from frozen source material, not the generator's totals."""
from collections import Counter
from decimal import Decimal

from intake_check import require
from reason_challenge import cues
from reason_comparison import terms


def opponents(data, s):
    ranks = {r["sku"]: r["rank"] for r in data["main"][s]}
    members, prices = data["members"], data["cells"]
    cuts = [Decimal(str(v)) for v in data["market"]["price_cuts"]]
    result = {}
    for t in prices:
        if s == t:
            continue
        l, r = members[s], members[t]
        same = bool(l["segment"] and l["segment"] == r["segment"])
        near = bool(l["segment"] and r["segment"] and l["spec"] and l["spec"] == r["spec"])
        if data["market"].get("capacity_cuts"):
            near = near and l["capacity_band"] is not None and l["capacity_band"] == r["capacity_band"]
        days, lower, higher, cells = set(), 0, 0, 0
        for key in prices[s].keys() & prices[t].keys():
            a, b = prices[s][key], prices[t][key]
            if not any(min(a, b) < cut <= max(a, b) for cut in cuts):
                days.add(key[0])
            lower += b < a
            higher += b > a
            cells += 1
        if t in ranks or same or (near and len(days) >= 2):
            a, b = data["nodes"][s], data["nodes"][t]
            result[t] = dict(rank=ranks.get(t), segment=same, overlap=sorted(days), cells=cells,
                             lower=lower, higher=higher, same_brand=bool(a.get("brand") and
                             a["brand"] == b.get("brand")), internal=a.get("own") is True and b.get("own") is True)
    return result


def legacy(graph, s, t):
    result = {}
    if t in graph["pairs"][s]:
        for q, shared in graph["pairs"][s][t]["axes"].items():
            for branch, codes in ((graph, shared["both"]),
                                  (graph["benefits"], graph["benefits"]["pairs"][s][t].get(q, []))):
                for code in codes:
                    path = branch["products"][s]["fields"][q]["paths"][code]
                    for h in path["reasons"]:
                        if h in graph["products"][s]["fields"][q]["active"]:
                            result.setdefault(h, set()).add(code)
    return result


def sources(data, sku):
    doc = data["docs"][sku]
    slots = doc["groups"]["facts"]["value"]["source_slots"]
    return {r: slot for r, (slot, text) in doc["passages"].items() if text and text.strip()
            and slots[slot]["kind"] != "audience_text" and slots[slot].get("evidence_id")}


def counter_index(data, sku, allowed):
    pairs = {}
    for ref in sorted(allowed):
        phrases, measures = cues(data["docs"][sku]["passages"][ref][1])
        for token in phrases | measures:
            pairs.setdefault(token, ref)
    return pairs


def verify(graph, data, skus, votes):
    require(graph["schema"] == "reason-comparison-v1" and graph["scope"] == data["scope"]
            and graph["source"] == data["pin"] and graph["confidence"] == "claims_only"
            and graph["review_status"] == "candidate" and sorted(graph["products"]) == sorted(skus),
            "范围或来源不符")
    receipts = {(s, h, t): v for s, h, t, v in votes}
    require(len(receipts) == len(votes), "重复判读")
    source = data["graph"]
    refs = {s: sources(data, s) for s in data["docs"]}
    counter = {s: counter_index(data, s, keys) for s, keys in refs.items()}
    counts = Counter(products=len(skus))
    for s, product in graph["products"].items():
        item = source["products"][s]
        pool = opponents(data, s)
        require(pool == product["pool"] and product["conflicts"] == item["conflicts"]
                and product["source_sha256"] == item["source_sha256"], "反例范围、原文版本、顺位或冲突变化")
        counts["pool"] += len(pool)
        counts["main"] += len(source["pairs"][s])
        paths = {t: legacy(source, s, t) for t in pool}
        whole = data["docs"][s]["groups"]["reasons"]["value"]["whole"]
        require(set(whole) == product["reasons"].keys() | product["auxiliary"].keys()
                and not (product["reasons"].keys() & product["auxiliary"].keys()), "理由缺失或重复")
        for h, raw in whole.items():
            expected = sorted(set(raw["sources"]) & refs[s].keys())
            if raw["role"] not in ("核心", "重要"):
                require(product["auxiliary"][h] == expected, "遗漏辅助理由")
                counts["auxiliary"] += 1
                continue
            row = product["reasons"][h]
            require(raw["role"] == row["role"] and row["hypothesis"] == raw["text"] and row["refs"] == expected
                    and row["trials"].keys() == pool.keys(), "购买理由或对照遗漏")
            tag = "core" if row["role"] == "核心" else "important"
            local = counter_index(data, s, expected)
            counts[tag] += 1
            checked, supported, before, main_hit = False, False, False, False
            for t, trial in row["trials"].items():
                slots, extra = trial["slots"], trial["challenge"]
                require(len(slots) <= 2 and set(slots) <= set(refs[t].values()) and len(extra) <= 2
                        and set(extra) <= refs[t].keys() and trial["prior"] == sorted(paths[t].get(h, []))
                        and set(trial) <= {"prior", "slots", "challenge", "review", "echoes"}, "证据来源或旧路径不符")
                links = [(k, x, y) for x, y, tokens in trial.get("echoes", []) for k in tokens]
                require(sorted(links) == sorted((k, local[k], counter[t][k]) for k in local.keys() & counter[t].keys()),
                        "对照原文交集遗漏或串款")
                counts["literal_leads"] += bool(links)
                counts["trials"] += 1
                main = pool[t]["rank"] is not None
                if main:
                    before |= bool(trial["prior"])
                    counts[tag + "_main"] += 1
                    counts[tag + "_prior"] += bool(trial["prior"])
                vote = receipts.pop((s, h, t), None)
                if not vote:
                    require("review" not in trial, "未经复核的相似度判定")
                    counts["leads" if slots or extra else "unmatched"] += 1
                    continue
                conflict = any(source["products"][i]["conflicts"] for i in (s, t))
                excerpt = vote["excerpt"]
                texts = [data["docs"][s]["passages"][r][1] for r in expected]
                literal = len(excerpt) >= 3 and any(excerpt in text for text in texts)
                shared = terms(excerpt) & terms("｜".join(texts))
                basis = shared & (terms(raw["text"]) | terms(vote["topic"]))
                if vote["relation"] == "异":
                    action = "撤回"
                elif vote["relation"] == "疑" or not (literal or basis):
                    action = "待核"
                elif literal and vote["relation"] == "同" and not conflict:
                    action = "保留"
                else:
                    action = "收窄"
                require(trial["review"] == dict(action=action, conflicts=conflict, excerpt=excerpt,
                        left=vote["left"], right=vote["right"], check=vote["boundary"])
                        and vote["left"] and set(vote["left"]) <= set(expected) and vote["right"]
                        and all(r in refs[t] and (r in extra or refs[t][r] in slots) for r in vote["right"])
                        and len(vote["excerpt"]) >= 2 and all(vote["excerpt"] in data["docs"][t]["passages"][r][1]
                        for r in vote["right"]) and vote["topic"]
                        and (vote["relation"] != "部" or vote["boundary"]), "判读越界或错接")
                checked = True
                hit = action in ("保留", "收窄")
                supported |= hit
                main_hit |= hit and main
                counts[action] += 1
                counts["read"] += 1
                counts["beyond_slots"] += hit and any(refs[t][r] not in slots for r in vote["right"])
                counts["outside"] += hit and not main
                if main:
                    counts[tag + "_read_main"] += 1
                    counts[tag + "_new_main"] += hit and not trial["prior"]
            counts[tag + "_checked"] += checked
            counts[tag + "_hit"] += supported
            counts[tag + "_legacy"] += before
            counts[tag + "_main_hit"] += main_hit
            counts[tag + "_new"] += not before and supported
    require(not receipts, "判读跨范围")
    return dict(counts)
