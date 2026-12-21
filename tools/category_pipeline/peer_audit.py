"""Rebuild the comparison universe from sealed market members, quotes and retail cells."""
from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations

from intake_check import require


def _parameters(source):
    return {q: row for q, row in source["parameters"].items()
            if row["raw"] is not None and str(row["raw"]).strip().lower() not in {"", "-", "null", "unknown", "未知"}}


def _sources(graph, data):
    purposes = data["purposes"]
    params = {k: _parameters(v) for k, v in data["comparison"]["products"].items()}
    for s, node in graph["nodes"].items():
        m, r = data["markets"]["members"][s], data["roster"][s]
        doc, product = data["docs"][s], purposes["products"][s]
        whole = doc["groups"]["reasons"]["value"]["whole"]
        require(node["own"] is r.get("own") and node["brand"] == r.get("brand_name")
                and node["model"] == r["model_name"] and node["parameters"] == params[s]
                and node["segment"] == m["segment"] and node["price"] == m["price"]
                and node["units"] == m["recent"]["units"], "归属、配置或成交错位")
        scope = purposes["segments"].get(m["segment"])
        group = set(scope["total"]["skus"]) & purposes["products"].keys() if scope else set()
        leads, options = {}, []
        axes = defaultdict(list, {q: [] for q in data["facets"]})
        for i, link in sorted(product["links"].items()):
            if link["level"] == "option":
                options.append(i)
            if link["level"] != "lead":
                continue
            core = []
            for w in link["evidence"]:
                h = w["reason"]
                if whole[h]["role"] != "核心" or w["recovered"]:
                    continue
                refs = sorted({e for e in whole[h]["sources"] if doc["passages"].get(e, [None, ""])[1]})
                require(refs and refs == w["refs"], "主打原文错位")
                core.append(dict(reason=h, refs=refs))
            require(core, "主打无凭据")
            leads[i] = core
            for q in set(link["config"]):
                axes[q].append(i)
        conditions = {q: topics for q, topics in axes.items()
                      if len({params[k][q]["raw"] for k in group if q in params[k]}) > 1}
        require(leads == node["lead"] and options == node["options"] and conditions == node["conditions"],
                "目的、主打或条件不一致")
        if "tracking" in data:
            proofs = {}
            for q in options:
                proofs[q] = [dict(reason=e["reason"], refs=e["refs"])
                             for e in product["links"][q]["evidence"] if e["refs"]
                             and (e["recovered"] or whole[e["reason"]]["role"] in {"核心", "重要"})]
            require(proofs == node.get("option_evidence"), "备选引用缺失或错位")


def _prices(ledger, s, k, rule, recent, same):
    ceiling = rule.get("boundary_gap")
    minimum = Decimal(str(rule.get("minimum_peer_price_ratio", 0)))
    rows, eligible, history = [], False, defaultdict(list)
    for w, channel in sorted(ledger[s].keys() & ledger[k].keys()):
        n, a = ledger[s][w, channel]
        m, b = ledger[k][w, channel]
        lo, hi = sorted((a, b))
        close = lo >= hi * minimum if ceiling is None else lo * (1 + Decimal(str(ceiling))) >= hi
        eligible |= lo >= hi * minimum if same else close
        rows.append(dict(week=w, channel=channel, source_price=str(a), target_price=str(b),
                         source_units=n, target_units=m, eligible=close, delta=str(b - a)))
        history[channel].append((w, b - a, close))
    weeks = sorted({x["week"] for x in rows if x["eligible"]})
    pressure = sorted(c for c, points in history.items()
                      if any(w == recent[-1] and delta < 0 and ok for w, delta, ok in points)
                      and any(w != recent[-1] and delta >= 0 for w, delta, _ in points))
    return rows, eligible, weeks, pressure


def _pairs(group, selected, nodes, s, k):
    result = []
    for i, j in combinations(sorted(selected), 2):
        a, b = (set(group["fields"][q]["lead"]["skus"]) for q in (i, j))
        if a <= b or b <= a:
            continue
        for sku in (s, k):
            left, right = nodes[sku]["lead"][i], nodes[sku]["lead"][j]
            if not any(x["reason"] != y["reason"] and not set(x["refs"]).intersection(y["refs"])
                       for x in left for y in right):
                break
        else:
            result.append([i, j])
    return result


def _expect(data, ledger, nodes, s, k):
    markets = data["markets"]
    left, right = (markets["members"][z] for z in (s, k))
    a, b = nodes[s], nodes[k]
    group = data["purposes"]["segments"][left["segment"]]
    same = left["segment"] == right["segment"]
    joint = set(a["lead"]) & set(b["lead"])
    if not joint:
        if set(a["options"]).intersection(b["lead"]) or set(b["options"]).intersection(a["lead"]):
            return "option_only"
        return "no_joint_lead"
    selected = set()
    sizes = []
    for segment in {left["segment"], right["segment"]}:
        market = data["purposes"]["segments"][segment]
        sizes.append(len(market["total"]["skus"]) - len(market["market_only"]))
        selected.update(q for q in joint if len(market["fields"][q]["extended"]["skus"]) < sizes[-1])
    fields = set(a["conditions"])
    present = fields.intersection(a["parameters"], b["parameters"])
    waived = {q for q in present if a["parameters"][q]["raw"] != b["parameters"][q]["raw"]}
    missing = fields - present
    if not selected and max(sizes) > 1 and not present - waived:
        return "common_only"
    rule = data["config"]["market"]
    ceiling = rule.get("boundary_gap")
    if not same and ceiling is None:
        return "budget"
    rows, eligible, weeks, pressure = _prices(ledger, s, k, rule, markets["periods"]["recent"], same)
    if not rows:
        return "no_common_period"
    lo, hi = sorted((Decimal(left["price"]), Decimal(right["price"])))
    regular = eligible and (lo >= hi * Decimal(str(rule.get("minimum_peer_price_ratio", 0))) if same else
                            left["capacity_band"] == right["capacity_band"]
                            and abs(left["price_band"] - right["price_band"]) <= 1
                            and lo * (1 + Decimal(str(ceiling))) >= hi)
    if not regular and not weeks:
        return "budget"
    if not same and ((not selected and max(sizes) > 1) or (waived and len(selected) == 1)):
        return "weak_boundary"
    if not regular and (missing or waived):
        return "price_only"
    if left["capacity_band"] != right["capacity_band"] and (waived or missing or not fields):
        return "different_scale"
    own = a["own"] is b["own"] is True or bool(a["brand"] and a["brand"] == b["brand"])
    labels = ["internal"] if own else []
    signal = "none"
    if pressure or (weeks and not same):
        labels.append("price")
        signal = "observe"
    channels = {r["channel"] for r in rows if r["week"] == markets["periods"]["recent"][-1]}
    pairs = _pairs(group, selected, nodes, s, k) if same else []
    matches = selected.intersection(q for topics in a["conditions"].values() for q in topics)
    prices_reversed = Decimal(left["price"]) <= Decimal(right["price"]) and len(weeks) > 1
    if (pressure and set(pressure) == channels and not own and not missing and not waived
            and prices_reversed and (pairs or matches)
            and all(z["brand"] and z["own"] is not None for z in (a, b))):
        signal = "alert"
    if regular:
        drop = all(a["conditions"][q] and joint.isdisjoint(a["conditions"][q]) for q in waived)
        labels.append("direct" if drop and not missing else "functional")
    tier = "compare" if regular else "watch"
    if missing or any(not x["brand"] or x["own"] is None for x in (a, b)):
        tier = "review"
    elif not own and regular and same and len(weeks) > 1:
        if not waived and matches:
            tier = "key"
        elif pairs:
            tier = "repeated"
    return dict(sku=k, kinds=labels, shared=sorted(joint), independent=pairs, relax=sorted(waived),
                unknown=sorted(missing), recheck=sorted(set(a["lead"]) - joint),
                alternatives=sorted(set(b["lead"]) - joint), observed=rows, close_weeks=weeks,
                pressure=pressure, price_signal=signal, priority=tier, displaced_by=[])


def _shortlist(expected, nodes):
    eligible = {k: e for k, e in expected.items() if e["priority"] in {"key", "repeated"}}
    cohorts = defaultdict(dict)
    for k, e in eligible.items():
        if nodes[k]["units"] is not None:
            cohorts[tuple(e["relax"])][k] = (nodes[k]["units"], len(e["close_weeks"]))
    for pool in cohorts.values():
        for k, point in pool.items():
            eligible[k]["displaced_by"] = [z for z, other in pool.items()
                                           if point != other and all(a <= b for a, b in zip(point, other))]
    retained = {k: set(v["relax"]) for k, v in eligible.items()
                if v["priority"] == "repeated" and not v["displaced_by"]}
    for v in eligible.values():
        if v["priority"] == "repeated":
            v["displaced_by"] = sorted(v["displaced_by"] + [k for k, q in retained.items()
                                                           if q < set(v["relax"])])
        if v["displaced_by"]:
            v["priority"] = "compare"


def verify(result, data, ledger):
    keys = set(data["skus"])
    members = data["markets"]["members"]
    schema = "category-purpose-peers-v3" if "tracking" in data else "category-purpose-peers-v2"
    require(result["schema"] == schema and ("tracking" in data) == ("tracking" in result)
            and result["review_status"] == "candidate"
            and result["source"] == data["pin"] and result["confidence"]
            and result["scope"] == data["scope"] == data["purposes"]["scope"] == data["markets"]["scope"]
            and all(set(result[q]) == keys for q in ("nodes", "peers", "reverse", "pending"))
            and result["unplaced"] == sorted(k for k in keys if not members[k]["segment"]), "竞品覆盖或来源不符")
    _sources(result, data)
    counts = Counter(skus=len(keys), unplaced=len(result["unplaced"]))
    if "tracking" in data:
        from peer_tracking_check import verify as verify_tracking
        counts.update(verify_tracking(result["tracking"], data, result["nodes"]))
    inverse = defaultdict(list)
    for s in sorted(keys):
        expected, pending = {}, {}
        for k in sorted(keys - {s}):
            if not (members[s]["segment"] and members[k]["segment"] and members[k]["spec"] == members[s]["spec"]):
                continue
            item = _expect(data, ledger, result["nodes"], s, k)
            if isinstance(item, str):
                pending[k] = item
            else:
                expected[k] = item
                inverse[k].append(s)
        _shortlist(expected, result["nodes"])
        if "tracking" in data:
            for item in result["tracking"]["main"][s]:
                k = item["sku"]
                if k in expected:
                    continue
                require(k in pending and item["independent"][2] > 0, "入榜对手没有竞争依据")
                a, b = (set(result["nodes"][z]["lead"]) for z in (s, k))
                exact = a & b and not item["changes"] and not item["unknown"]
                rule = dict(boundary_gap=data["tracking"]["price_gap"])
                rows, _, close, _ = _prices(ledger, s, k, rule, data["markets"]["periods"]["recent"], False)
                expected[k] = dict(sku=k, recalled=pending.pop(k), kinds=["direct" if exact else "functional"],
                                   shared=sorted(a & b), independent=[], relax=item["changes"],
                                   unknown=item["unknown"], recheck=sorted(a - b), alternatives=sorted(b - a),
                                   observed=rows, close_weeks=close, pressure=[], price_signal="none",
                                   displaced_by=[], priority="review" if item["unknown"] or not item["current"]
                                   else "compare")
                inverse[k].append(s)
                counts["recalled"] += 1
        for item in expected.values():
            counts.update(item["kinds"] + [item["priority"]])
            counts["pressure"] += bool(item["pressure"])
            counts["alert"] += item["price_signal"] == "alert"
        require(result["peers"][s] == [expected[k] for k in sorted(expected)] and result["pending"][s] == pending,
                f"遗漏、误升或双端依据、价差与条件错误 {s}")
        counts["pending"] += len(pending)
        counts["edges"] += len(expected)
        counts["with_primary"] += any(x["priority"] in ("key", "repeated") for x in expected.values())
    require(all(result["reverse"][s] == inverse[s] for s in keys), "反查错位")
    if "tracking" in data:
        counts["with_strong_signal"] = counts.pop("with_primary")
        counts["with_primary"] = len(keys) - counts["no_rank"]
    return dict(counts)
