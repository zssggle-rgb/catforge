"""Directional comparison candidates. Leave previously approved choices and ranks untouched."""
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from statistics import median

from intake_check import require


def _prices(data):
    windows = set(data["markets"]["periods"]["recent"])
    result = defaultdict(dict)
    for row in data["weekly"]:
        sku, week = row["model_code"], row["period_label"]
        if week not in windows:
            continue
        try:
            q, a = Decimal(str(row["quantity_units"])), Decimal(str(row["amount_cny"]))
        except InvalidOperation:
            continue
        if not (q.is_finite() and a.is_finite() and q > 0 and a > 0):
            continue
        key = week, str(row["channel"])
        require(key not in result[sku], "同款同周同渠道成交重复")
        result[sku][key] = (int(q), a / q)
    return result


def _index(data):
    """One entry per SKU/driver. Keep the exact evidence-bearing question references."""
    supported, priorities = defaultdict(dict), defaultdict(set)
    values, needs = data["values"], data["needs"]["questions"]
    markets = data["markets"]["members"]
    for code, field in sorted(data["fields"]["fields"].items()):
        driver = field["driver"]
        eligible = set(values["drivers"][driver]["members"])
        for sku, keys in field["members"].items():
            require(field["segment"] == markets[sku]["segment"] and driver not in supported[sku],
                    "战场机型错位或重复")
            for key in keys:
                value = values["questions"][key]
                require(key.rpartition("/")[0] == sku and key in eligible and driver in value["codes"]
                        and value["direct"] and all(value["direct"].values()) and key in needs,
                        "战场缺少本款直接证据")
                if value["whole"]:
                    priorities[sku].add(driver)
            supported[sku][driver] = code, keys
    return supported, priorities


def _proof(data, driver, left, right, adjacent):
    questions, needs = data["values"]["questions"], data["needs"]["questions"]
    best = None
    for a in left[1]:
        for b in right[1]:
            ca, cb = needs[a]["codes"], needs[b]["codes"]
            standards, tasks, concerns = [sorted(set(ca[axis]).intersection(cb[axis]))
                                          for axis in ("standards", "tasks", "concerns")]
            whole = bool(questions[a]["whole"])
            if adjacent:
                if not (whole and standards):
                    continue
            elif not (standards or (tasks and concerns)):
                continue
            priority = (whole, bool(standards), bool(tasks), bool(questions[b]["whole"]), a, b)
            if not best or priority > best[0]:
                best = priority, dict(driver=driver, source=a, target=b, source_field=left[0], target_field=right[0],
                                      standards=standards, tasks=tasks, concerns=concerns)
    return best[1] if best else None


def _within(a, b, limits):
    return min(a, b) * limits[0] >= max(a, b) * limits[1]


def _overlap(left, right, ratio):
    observed, gaps = [], []
    for week, channel in sorted(left.keys() & right.keys()):
        n, a = left[week, channel]
        m, b = right[week, channel]
        eligible = _within(a, b, ratio)
        observed.append(dict(week=week, channel=channel, source_units=n, target_units=m, source_price=str(a),
                             target_price=str(b), delta=str(b - a), eligible=eligible))
        if eligible:
            gaps.append(abs(b - a) / a)
    return observed, gaps


def _limits(cfg):
    direct = Decimal(str(cfg.get("minimum_peer_price_ratio", 0)))
    gap = cfg.get("boundary_gap")
    require(0 <= direct <= 1 and (gap is None or Decimal(str(gap)) >= 0), "预算可比阈值无效")
    return (1, direct), None if gap is None else (1 + Decimal(str(gap)), 1)


def _primary(data, sku):
    whole = data["docs"][sku]["groups"]["reasons"]["value"]["whole"]
    return {sku + "/" + ref for reason in whole.values() if reason["role"] == "核心"
            for ref in reason["standards"]
            if set(reason["points"]) & data["values"]["questions"][sku + "/" + ref]["direct"].keys()}


def _focus(sku, edges, primary):
    """Prioritize cross-brand peers, retaining ties and tradeoffs without filling a quota."""
    scores = {}
    for e in edges:
        target = e["sku"]
        both = [p for p in e["proofs"] if p["source"] in primary[sku] and p["target"] in primary[target]]
        e["joint_primary"] = sorted(p["driver"] for p in both)
        e["focus"] = False
        if both and e["brand"] == "other" and e["kind"] == "direct":
            scores[target] = (len({p["source"] for p in both}), e["score"][-1])
    for e in edges:
        if e["sku"] in scores:
            count, proximity = scores[e["sku"]]
            e["focus"] = not any(n >= count and gap >= proximity and (n > count or gap > proximity)
                                 for n, gap in scores.values())


def generate(data, ask, workers):
    if "purposes" in data:
        from peer_purposes import generate as compare
        return compare(data, _prices(data), _limits(data["config"]["market"]))
    skus = sorted(data["skus"])
    scope, roster, markets = data["scope"], data["roster"], data["markets"]["members"]
    require(all(data[k]["scope"] == scope for k in ("values", "fields", "markets")), "竞品候选批次不符")
    prices = _prices(data)
    support, priorities = _index(data)
    primary = {s: _primary(data, s) for s in skus}
    limits = _limits(data["config"]["market"])
    groups = defaultdict(list)
    for sku in skus:
        m = markets[sku]
        if m["segment"]:
            groups[m["spec"], m["capacity_band"]].append(sku)

    peers, choices, pending, reverse = ({s: [] for s in skus}, {s: {} for s in skus},
                                        {s: {} for s in skus}, {s: [] for s in skus})
    for sku in skus:
        source = markets[sku]
        if not source["segment"]:
            continue
        for target in groups[source["spec"], source["capacity_band"]]:
            other = markets[target]
            distance = abs(source["price_band"] - other["price_band"])
            if sku == target or distance > 1 or limits[distance] is None:
                continue
            ratio = limits[distance]
            a, b = Decimal(source["price"]), Decimal(other["price"])
            if not _within(a, b, ratio):
                pending[sku][target] = "budget"
                continue
            drivers = support[sku].keys() & support[target].keys()
            proofs = [_proof(data, d, support[sku][d], support[target][d], distance) for d in sorted(drivers)]
            proofs = [p for p in proofs if p]
            if not proofs:
                pending[sku][target] = "unmatched_question" if drivers else "no_shared_driver"
                continue
            observed, gaps = _overlap(prices[sku], prices[target], ratio)
            if not gaps:
                pending[sku][target] = "budget" if observed else "no_common_period"
                continue
            fields = sorted(p["source_field"] for p in proofs if p["source_field"] == p["target_field"])
            require(bool(fields) != bool(distance), "共同战场与价格分档冲突")
            keys = {p["source"] for p in proofs}
            focused = sum(bool(data["values"]["questions"][k]["whole"]) for k in keys)
            score = [1 - distance, focused, len(keys), len(gaps), -round(10000 * median(gaps))]
            x, y = roster[sku].get("brand_name"), roster[target].get("brand_name")
            brand = "unknown" if not x or not y else "same" if x == y else "other"
            peers[sku].append(dict(sku=target, fields=fields, brand=brand, proofs=proofs, observed=observed,
                                   kind="conditional" if distance else "direct", score=score))
            # These are claims to examine, not advantages inferred from an absent feature.
            choices[sku][target] = dict(status="candidate", preserve=[p["driver"] for p in proofs],
                                        condition="accept_adjacent_budget" if distance else "same_budget",
                                        target_claims=sorted(priorities[target] - support[sku].keys()),
                                        recheck=sorted(priorities[sku] - support[target].keys()))
            reverse[target].append(sku)
        # Equal priorities are ties. The target ID only makes display order deterministic.
        peers[sku].sort(key=lambda edge: edge["score"], reverse=True)
        _focus(sku, peers[sku], primary)
        for i, edge in enumerate(peers[sku]):
            prior = peers[sku][i - 1] if i else None
            edge["rank"] = prior["rank"] if prior and edge["score"] == prior["score"] else i + 1
    return dict(schema="category-peers-v1", scope=scope, review_status="candidate",
                confidence="仅比较同周同渠道成交和厂家材料。单方主张需向另一方核实，不推断功能缺失、官方调价或销量转移。",
                score_order=["同档优先", "本款关联整机理由的问题数", "本款受支持问题数", "可比周渠道数", "相对价差中位数负基点"],
                peers=peers, choices=choices, reverse=reverse, pending=pending,
                unplaced=[s for s in skus if not markets[s]["segment"]])
