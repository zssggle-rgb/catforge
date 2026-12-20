"""Independent roster-to-roster audit. Neither the emitted ranks nor reverse links seed the pool."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from statistics import median

from intake_check import require


def _ledger(data):
    ledger = defaultdict(dict)
    recent = set(data["markets"]["periods"]["recent"])
    for row in data["weekly"]:
        if row["period_label"] not in recent:
            continue
        try:
            q = Decimal(str(row["quantity_units"]))
            a = Decimal(str(row["amount_cny"]))
        except InvalidOperation:
            continue
        if q.is_finite() and a.is_finite() and q > 0 and a > 0:
            sku, ref = row["model_code"], (row["period_label"], str(row["channel"]))
            require(ref not in ledger[sku], "同期成交重复")
            ledger[sku][ref] = int(q), a / q
    return ledger


def _sources(data):
    ledger, fields, main = _ledger(data), defaultdict(dict), defaultdict(set)
    values, needs = data["values"], data["needs"]["questions"]
    valid = {d: set(row["members"]) for d, row in values["drivers"].items()}
    for fid, field in data["fields"]["fields"].items():
        driver = field["driver"]
        for sku, keys in field["members"].items():
            require(data["markets"]["members"][sku]["segment"] == field["segment"]
                    and driver not in fields[sku] and keys, "战场归属错误")
            for key in keys:
                item = values["questions"][key]
                direct = {p: edge["anchors"] for p, edge in needs[key]["links"]["edges"].items()
                          if edge["role"] == "直接回应"}
                require(key.rpartition("/")[0] == sku and key in valid[driver] and driver in item["codes"]
                        and direct == item["direct"] and direct and all(direct.values())
                        and item["whole"] == needs[key]["whole"], "竞品两端的原题、整机理由或厂家依据不符")
                if item["whole"]:
                    main[sku].add(driver)
            fields[sku][driver] = (fid, keys)
    return ledger, fields, main


def _joint(data, left, right, neighbor):
    """Only compare locally co-supported codes. Separate questions cannot lend each other tasks."""
    needs = data["needs"]["questions"]
    answer = []
    for driver in sorted(left.keys() & right.keys()):
        candidates = {}
        for a in left[driver][1]:
            for b in right[driver][1]:
                common = {k: sorted(set(needs[a]["codes"][k]) & set(needs[b]["codes"][k]))
                          for k in ("standards", "tasks", "concerns")}
                whole = bool(needs[a]["whole"])
                if neighbor and not (whole and common["standards"]):
                    continue
                if not common["standards"] and not (common["tasks"] and common["concerns"]):
                    continue
                key = (whole, bool(common["standards"]), bool(common["tasks"]), bool(needs[b]["whole"]), a, b)
                candidates[key] = dict(common, source=a, target=b, driver=driver,
                                       source_field=left[driver][0], target_field=right[driver][0])
        if candidates:
            answer.append(candidates[max(candidates)])
    return answer


def _price_pair(ledger, a, b, permits):
    common = sorted(ledger[a].keys() & ledger[b].keys())
    rows, gaps = [], []
    for key in common:
        qa, pa = ledger[a][key]
        qb, pb = ledger[b][key]
        eligible = permits(pa, pb)
        rows.append(dict(week=key[0], channel=key[1], source_units=qa, target_units=qb,
                         source_price=str(pa), target_price=str(pb), delta=str(pb - pa), eligible=eligible))
        if eligible:
            gaps.append(abs(pb - pa) / pa)
    return rows, gaps


def verify(result, data):
    if "purposes" in data:
        from peer_audit import verify as check
        return check(result, data, _ledger(data))
    skus = set(data["skus"])
    require(result["schema"] == "category-peers-v1" and result["review_status"] == "candidate"
            and result["confidence"] and result["scope"] == data["scope"]
            and all(result[k].keys() == skus for k in ("peers", "reverse", "pending", "choices")),
            "竞品版本或覆盖范围不符")
    markets = data["markets"]["members"]
    require(result["unplaced"] == sorted(s for s in skus if not markets[s]["segment"]), "未分段名单有误")
    cfg = data["config"]["market"]
    limit = cfg.get("boundary_gap")
    direct = Decimal(str(cfg.get("minimum_peer_price_ratio", 0)))
    neighbor = None if limit is None else Decimal(str(limit))
    ledger, fields, main = _sources(data)
    primary = set()
    for sku in skus:
        whole = data["docs"][sku]["groups"]["reasons"]["value"]["whole"]
        for _, keys in fields[sku].values():
            for key in keys:
                q = data["values"]["questions"][key]
                if any(whole[h]["role"] == "核心" and q["direct"].keys() & set(whole[h]["points"])
                       for h in q["whole"]):
                    primary.add(key)
    inverse = defaultdict(set)
    counts = Counter(skus=len(skus), direct=0, conditional=0, pending=0, empty=0)
    for sku in sorted(skus):
        edges = result["peers"][sku]
        ranked = {edge["sku"]: edge for edge in edges}
        require(len(ranked) == len(edges) and ranked.keys() == result["choices"][sku].keys() and sku not in ranked,
                "重复竞品、自指或选择图脱节")
        source = markets[sku]
        expected, pending, frontier = {}, {}, {}
        for target in skus - {sku}:
            other = markets[target]
            if not source["segment"] or not other["segment"]:
                continue
            adjacent = source["segment"] != other["segment"]
            if adjacent and (neighbor is None or source["spec"] != other["spec"]
                             or source["capacity_band"] != other["capacity_band"]
                             or abs(source["price_band"] - other["price_band"]) != 1):
                continue
            def permits(a, b):
                low, high = sorted((a, b))
                return high / low - 1 <= neighbor if adjacent else low / high >= direct

            if not permits(Decimal(source["price"]), Decimal(other["price"])):
                pending[target] = "budget"
                continue
            evidence = _joint(data, fields[sku], fields[target], adjacent)
            if not evidence:
                pending[target] = ("unmatched_question" if fields[sku].keys() & fields[target].keys()
                                   else "no_shared_driver")
                continue
            rows, gaps = _price_pair(ledger, sku, target, permits)
            if not gaps:
                pending[target] = "budget" if rows else "no_common_period"
                continue
            shared = [] if adjacent else sorted(p["source_field"] for p in evidence)
            kind = "conditional" if adjacent else "direct"
            keys = {p["source"] for p in evidence}
            focused = sum(bool(data["needs"]["questions"][k]["whole"]) for k in keys)
            score = [int(not adjacent), focused, len(keys), len(gaps), -round(median(gaps) * 10000)]
            x, y = (data["roster"][s].get("brand_name") for s in (sku, target))
            brand = ("same" if x == y else "other") if x and y else "unknown"
            require(target in ranked, "可比候选遗漏")
            item = ranked[target]
            joint = [p for p in evidence if {p["source"], p["target"]} <= primary]
            require(item["joint_primary"] == sorted(p["driver"] for p in joint), "双方主推理由不一致")
            if joint and not adjacent and brand == "other":
                frontier[target] = (len({p["source"] for p in joint}), -score[-1])
            require(item["fields"] == shared and item["proofs"] == evidence and item["observed"] == rows
                    and item["kind"] == kind and item["brand"] == brand and item["score"] == score,
                    "同场、双方支撑、同期量价或顺序依据不符")
            choice = result["choices"][sku][target]
            require(choice == dict(status="candidate", preserve=[p["driver"] for p in evidence],
                                   condition="accept_adjacent_budget" if adjacent else "same_budget",
                                   target_claims=sorted(main[target].difference(fields[sku])),
                                   recheck=sorted(main[sku].difference(fields[target]))), "未核选择关系或得失被改写")
            expected[target] = score
            inverse[target].add(sku)
            counts[kind] += 1
        require(result["pending"][sku] == pending and ranked.keys() == expected.keys(), "竞品池或未决范围不符")
        ordered = sorted(sorted(expected), key=expected.get, reverse=True)
        require([e["sku"] for e in edges] == ordered, "榜单次序错误")
        first = {}
        shortlist = set()
        best = None
        for depth in sorted({k for k, _ in frontier.values()}, reverse=True):
            subset = {t: gap for t, (n, gap) in frontier.items() if n == depth}
            minimum = min(subset.values())
            if best is None or minimum < best:
                shortlist.update(t for t, gap in subset.items() if gap == minimum)
                best = minimum
        counts["focused"] += len(shortlist)
        counts["no_focus"] += int(not shortlist)
        for pos, edge in enumerate(edges, 1):
            require(edge["focus"] is (edge["sku"] in shortlist), "优先关注对象与相对价格或双方主推不符")
            require(edge["rank"] == first.setdefault(tuple(edge["score"]), pos), "并列名次错误")
        counts["pending"] += len(pending)
        counts["empty"] += int(not edges)
    require(all(result["reverse"][s] == sorted(inverse[s]) for s in skus), "反查遗漏或新增了反向认可")
    return dict(counts)
