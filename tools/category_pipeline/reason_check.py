"""Business acceptance from frozen source material, not the generator's totals."""
from collections import Counter
from decimal import Decimal

from intake_check import require
from reason_challenge import cues


def opponents(data, s):
    ranks = {r["sku"]: r["rank"] for r in data["main"][s]}
    members, prices = data["members"], data["cells"]
    policy = data["market"]["price_cuts"]
    cuts = [Decimal(str(v)) for v in (policy.get(members[s]["spec"], []) if isinstance(policy, dict) else policy)]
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
            if isinstance(policy, dict) and (not l["spec"] or l["spec"] != r["spec"]):
                continue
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
    priority = graph["schema"] == "reason-comparison-v2"
    require((priority or graph["schema"] == "reason-comparison-v1") and graph["scope"] == data["scope"]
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
                        and set(trial) <= ({"prior", "slots", "challenge", "review", "echoes"}
                                           | ({"business", "shared_excerpt"} if priority else set())), "证据来源或旧路径不符")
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
                first, second = vote["relation"], vote["reverse"]
                require(first in ("同", "部", "异", "疑") and second in ("同", "部", "异", "疑"), "判读无效")
                if first == second == "异":
                    action = "撤回"
                elif first not in ("同", "部") or second not in ("同", "部"):
                    action = "待核"
                elif first == second == "同" and not conflict:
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
        if priority:
            check_dispatch(product, item, counts, data["docs"])
    require(not receipts, "判读跨范围")
    return dict(counts)


def check_dispatch(product, source, counts, docs):
    ledger, rows, pool = product["dispatch"], product["reasons"], product["pool"]
    inherited = {tuple(k) for k in ledger["inherited"]}
    sent = set(inherited)
    require(len(sent) == len(ledger["inherited"]), "重复历史检查")
    risks = {}
    for t in pool:
        reasons = []
        for h, r in sorted(rows.items()):
            tokens = {v for _, _, terms in r["trials"][t].get("echoes", []) for v in terms}
            if r["role"] == "核心" and (tokens & cues(r["hypothesis"])[0] or
                                      any(c.isdigit() for token in tokens for c in token)):
                reasons.append(h)
        if len(reasons) > 1:
            risks[t] = reasons
    require(product["counterexamples"] == risks, "同一对照的共同线索遗漏或拼接")
    counts["joint_leads"] += len(risks)
    main = {t for t in pool if pool[t]["rank"] is not None}
    gaps = {h for h, r in rows.items() if main and r["role"] == "核心"
            and any(h in f["active"] for f in source["fields"].values())
            and not any(r["trials"][t]["prior"] for t in main)}
    guards = {(h, t): v for h, t, v, _ in ledger["guards"]}
    require(len(guards) == len(ledger["guards"]) and guards.keys() <= inherited, "复查来源不符")
    counts["guarded"] += len(guards)
    def text(t, trial):
        return list(dict.fromkeys(docs[t]["passages"][ref][1] for ref in list(trial["challenge"]) +
                    [k for slot in trial["slots"] for k, val in sorted(docs[t]["passages"].items()) if val[0] == slot]))
    for wave in ledger["waves"]:
        previous = set(sent)
        for h, t, kind in wave:
            require((h, t) not in sent and h in rows and t in pool, "重复送判或越界")
            row = rows[h]
            seen = [u for u in main if (h, u) in sent]
            trial = row["trials"][t]
            if t not in main:
                require(kind == ("joint" if h in risks.get(t, []) else "outside") and trial.get("echoes")
                        and row["role"] == "核心", "榜外范围错误")
            elif kind == "coverage":
                require(row["role"] == "核心" and trial["prior"] and not any(u == t for _, u in sent),
                        "主要方向补查须为有旧关联且从未送判的核心项")
            elif h in gaps:
                if not seen:
                    require(kind in ("first", "weak"), "首查归类错误")
                else:
                    prior = row["trials"][seen[0]]
                    require(kind == "retry" and len(seen) == 1 and (h, seen[0]) in previous
                            and prior.get("review", {}).get("action") not in ("保留", "收窄")
                            and text(t, trial) != text(seen[0], prior), "重复纠错或无新增证据")
            else:
                require(kind == ("partial" if row["role"] == "核心" else "important")
                        and not trial["prior"], "补查范围错误")
            sent.add((h, t))
            counts["sent_" + kind] += 1
    counts["main_directions"] += len(main)
    counts["main_checked"] += len({t for _, t in sent} & main)
    def partial(h, t):
        vote = rows[h]["trials"][t].get("review", {})
        action = vote.get("action")
        second = guards.get((h, t))
        return rows[h]["role"] == "核心" and action in ("收窄", "保留") and (
            second == "部" or (action == "收窄" and second in (None, "同")))

    for h, row in rows.items():
        choices, checked, useful = set(), set(), set()
        for t, trial in row["trials"].items():
            key = h, t
            available = bool(row["refs"] and (trial["slots"] or trial["challenge"]))
            state = "未排入" if available else "未召回"
            if available:
                choices.add(t)
            if key in sent:
                require(available, "无原文仍送判")
                state = trial.get("review", {}).get("action", "判读无效")
                checked.add(t)
            else:
                require("review" not in trial, "无送判记录")
            if key in guards:
                require(state in ("收窄", "保留") and t in main and guards[key] in ("异", "疑", "部", "同"),
                        "复查越界")
                if guards[key] in ("异", "疑"):
                    state = "待核"
                elif guards[key] == "部":
                    state = "收窄"
            repeated = state == "收窄" and row["role"] == "核心" and any(
                partial(other, t) and trial["review"]["excerpt"] == related["trials"][t]["review"]["excerpt"]
                and set(row["refs"]).isdisjoint(related["refs"]) for other, related in rows.items())
            require(trial.get("shared_excerpt", False) is repeated, "不同利益重复用证")
            if repeated:
                state = "待核"
                counts["shared_excerpt"] += 1
            require(trial["business"] == state, "判读状态或证据边界错误")
            if state in ("收窄", "保留"):
                useful.add(t)
            counts["status_" + state] += 1
            sent.discard(key)
        if h in gaps:
            counts["gaps"] += 1
            counts["eligible"] += bool(main & choices)
            counts["sent_gap"] += bool(main & checked)
            counts["supported_gap"] += bool(main & useful)
            counts["outside_only"] += bool(useful and not main & useful)
    require(not sent, "送判记录孤立")
