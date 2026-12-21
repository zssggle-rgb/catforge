"""Directional candidates over signed purchase purposes. Never consume a prior rank."""
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from typing import NotRequired, TypedDict

from intake import require
from peer_links import _overlap, _within


class Evidence(TypedDict):
    reason: str
    refs: list[str]


class Node(TypedDict):
    own: bool | None
    brand: str | None
    model: str
    segment: str | None
    parameters: dict
    lead: dict[str, list[Evidence]]
    options: list[str]
    option_evidence: NotRequired[dict[str, list[Evidence]]]
    conditions: dict[str, list[str]]
    price: str | None
    units: int | None


class Relation(TypedDict):
    sku: str
    recalled: NotRequired[str]
    kinds: list[str]
    shared: list[str]
    independent: list[list[str]]
    relax: list[str]
    unknown: list[str]
    recheck: list[str]
    alternatives: list[str]
    observed: list[dict]
    pressure: list[str]
    close_weeks: list[str]
    price_signal: str
    displaced_by: list[str]
    priority: str


def _known(value):
    return value is not None and str(value).strip().casefold() not in ("", "-", "null", "unknown", "未知")


def _node(data, sku, varying):
    row = data["roster"][sku]
    m = data["markets"]["members"][sku]
    links = data["purposes"]["products"][sku]["links"]
    params = data["comparison"]["products"][sku]["parameters"]
    lead, options = {}, []
    conditions = {q: [] for q in data["facets"] if q in varying}
    for topic, link in sorted(links.items()):
        core = [dict(reason=w["reason"], refs=w["refs"]) for w in link["evidence"]
                if w["role"] == "核心" and not w["recovered"] and w["refs"]]
        if core and link["level"] == "lead":
            lead[topic] = core
            for q in sorted(set(link["config"]) & varying):
                conditions.setdefault(q, []).append(topic)
        elif link["level"] == "option":
            options.append(topic)
    return Node(own=row.get("own"), brand=row.get("brand_name"), model=row["model_name"],
                segment=m["segment"], price=m["price"], units=m["recent"]["units"],
                parameters={k: v for k, v in params.items() if _known(v["raw"])},
                lead=lead, options=options, conditions=conditions)


def _independent(a, b, common, segment):
    # Overlap in one source passage cannot create two independent reasons.
    def separate(node, i, j):
        return any(x["reason"] != y["reason"] and set(x["refs"]).isdisjoint(y["refs"])
                   for x in node["lead"][i] for y in node["lead"][j])

    pools = {i: set(segment["fields"][i]["lead"]["skus"]) for i in common}
    return [[i, j] for i, j in combinations(common, 2)
            if pools[i] - pools[j] and pools[j] - pools[i]
            and separate(a, i, j) and separate(b, i, j)]


def _compare(data, nodes, prices, limits, s, k):
    a, b = nodes[s], nodes[k]
    market = data["markets"]
    left, right = (market["members"][i] for i in (s, k))
    segment = data["purposes"]["segments"][a["segment"]]
    both = sorted(a["lead"].keys() & b["lead"].keys())
    if not both:
        backup = set(a["options"]) & b["lead"].keys() or set(b["options"]) & a["lead"].keys()
        return "option_only" if backup else "no_joint_lead"
    # A lone member cannot establish ubiquity. For a boundary check consult both cohorts.
    same = a["segment"] == b["segment"]
    groups = [segment] if same else [segment, data["purposes"]["segments"][b["segment"]]]
    specific = [i for i in both if any(
        set(group["total"]["skus"]) - set(group["market_only"]) - set(group["fields"][i]["extended"]["skus"])
        for group in groups)]
    sparse = all(len(x["total"]["skus"]) - len(x["market_only"]) == 1 for x in groups)
    unknown, relax = [], []
    for q in sorted(a["conditions"]):
        if q not in a["parameters"] or q not in b["parameters"]:
            unknown.append(q)
        elif a["parameters"][q]["raw"] != b["parameters"][q]["raw"]:
            relax.append(q)
    if not specific and not sparse and not (a["conditions"].keys() - set(unknown + relax)):
        return "common_only"
    peers = _independent(a, b, specific, segment) if same else []
    ratio = limits[0 if same else 1]
    if not ratio:
        return "budget"
    observed, gaps = _overlap(prices[s], prices[k], limits[1] or ratio)
    if not observed:
        return "no_common_period"
    regular = (left["capacity_band"] == right["capacity_band"]
               and abs(left["price_band"] - right["price_band"]) <= 1
               and _within(Decimal(a["price"]), Decimal(b["price"]), ratio)
               and any(_within(Decimal(o["source_price"]), Decimal(o["target_price"]), ratio)
                       for o in observed))
    if not regular and not gaps:
        return "budget"
    if not same and ((not specific and not sparse) or (relax and len(specific) == 1)):
        return "weak_boundary"
    if not regular and (unknown or relax):
        return "price_only"
    if left["capacity_band"] != right["capacity_band"] and (relax or unknown or not a["conditions"]):
        return "different_scale"
    close = [o for o in observed if o["eligible"]]
    last = market["periods"]["recent"][-1]
    pressure = [o["channel"] for o in close if o["week"] == last and Decimal(o["delta"]) < 0
                and any(z["channel"] == o["channel"] and z["week"] != last
                        and Decimal(z["delta"]) >= 0 for z in observed)]
    weeks = sorted({o["week"] for o in close})
    internal = (a["own"] is True and b["own"] is True) or (a["brand"] and a["brand"] == b["brand"])
    kinds = ["internal"] if internal else []
    # Price proximity alone does not describe a change in competitive pressure.
    signal = "none"
    if pressure or (close and not same):
        kinds.append("price")
        signal = "observe"
    latest = [o for o in observed if o["week"] == last]
    linked = any(set(v) & set(specific) for v in a["conditions"].values())
    # A temporary dip is observable. Reserve alerts for sustained comparability
    # and reversal of the usual price position across all available channels.
    if (pressure and len(pressure) == len(latest) and not internal and (linked or peers)
            and len(weeks) >= 2 and Decimal(b["price"]) >= Decimal(a["price"])
            and not relax and not unknown and None not in (a["own"], b["own"]) and a["brand"] and b["brand"]):
        signal = "alert"
    if regular:
        # Different implementation of the same promise vs. dropping a separate requirement.
        substitute = any(not a["conditions"][q] or set(a["conditions"][q]) & set(both) for q in relax)
        kinds.append("functional" if substitute or unknown else "direct")
    priority = "compare" if regular else "watch"
    if unknown or None in (a["own"], b["own"]) or not a["brand"] or not b["brand"]:
        priority = "review"
    elif not internal and same and regular and len(weeks) >= 2:
        if not relax and linked:
            priority = "key"
        elif peers:
            priority = "repeated"
    return Relation(sku=k, kinds=kinds, shared=both, independent=peers, relax=relax, unknown=unknown,
                    recheck=sorted(a["lead"].keys() - b["lead"].keys()),
                    alternatives=sorted(b["lead"].keys() - a["lead"].keys()),
                    observed=observed, close_weeks=weeks, pressure=pressure, price_signal=signal,
                    priority=priority, displaced_by=[])


def _prioritize(edges, nodes):
    # Qualify first. Only compare traction within the same substitution scenario.
    def traction(e):
        return len(e["close_weeks"]), nodes[e["sku"]]["units"]

    contenders = [e for e in edges if e["priority"] in ("key", "repeated")]
    for edge in contenders:
        weeks, units = traction(edge)
        for other in contenders:
            w, u = traction(other)
            if (other["relax"] == edge["relax"] and None not in (u, units)
                    and w >= weeks and u >= units and (w > weeks or u > units)):
                edge["displaced_by"].append(other["sku"])
    survivors = [e for e in contenders if not e["displaced_by"] and e["priority"] == "repeated"]
    for edge in contenders:
        if edge["priority"] == "repeated":
            edge["displaced_by"].extend(other["sku"] for other in survivors
                                       if set(other["relax"]) < set(edge["relax"]))
        if edge["displaced_by"]:
            edge["displaced_by"].sort()
            edge["priority"] = "compare"


def _recall(row, reason, nodes, prices, s, gap):
    """Bring a supported alternative into the graph without granting a key or alert signal."""
    k = row["sku"]
    left, right = nodes[s], nodes[k]
    records, _ = _overlap(prices[s], prices[k], (1 + Decimal(str(gap)), 1))
    conditional = row["changes"] or row["unknown"] or not row["joint"]
    return Relation(sku=k, recalled=reason, kinds=["functional" if conditional else "direct"],
                    shared=row["joint"], independent=[], relax=row["changes"], unknown=row["unknown"],
                    recheck=sorted(left["lead"].keys() - right["lead"].keys()),
                    alternatives=sorted(right["lead"].keys() - left["lead"].keys()),
                    observed=records, close_weeks=sorted({r["week"] for r in records if r["eligible"]}),
                    pressure=[], price_signal="none", displaced_by=[],
                    priority="compare" if row["current"] and not row["unknown"] else "review")


def generate(data, prices, limits):
    graph, market = data["purposes"], data["markets"]
    require(data["scope"] == graph["scope"] == market["scope"] == data["comparison"]["scope"]
            and graph["schema"] == "category-purpose-fields-v2", "战场、证据和市场版本不一致")
    skus = sorted(data["skus"])
    require(len(set(skus)) == len(skus) and set(skus) <= graph["products"].keys(), "重复或未知型号")
    members = market["members"]
    products = data["comparison"]["products"]
    varying = {}
    for segment, group in graph["segments"].items():
        values = defaultdict(set)
        for sku in group["total"]["skus"]:
            if sku in graph["products"]:
                for q, item in products[sku]["parameters"].items():
                    if _known(item["raw"]):
                        values[q].add(item["raw"])
        varying[segment] = {q for q, v in values.items() if len(v) > 1}
    nodes = {s: _node(data, s, varying.get(members[s]["segment"], set())) for s in skus}
    if "tracking" in data:
        from peer_tracking import generate as track
        tracking = track(data, nodes)
        for s, node in nodes.items():
            links = graph["products"][s]["links"]
            node["option_evidence"] = {
                t: [Evidence(reason=w["reason"], refs=w["refs"]) for w in links[t]["evidence"]
                    if w["refs"] and (w["role"] in ("核心", "重要") or w["recovered"])]
                for t in node["options"]}
    groups = defaultdict(list)
    for sku, node in nodes.items():
        if node["segment"]:
            groups[members[sku]["spec"]].append(sku)
    peers, pending, reverse = ({s: [] for s in skus}, {s: {} for s in skus}, {s: [] for s in skus})
    for s in skus:
        if not nodes[s]["segment"]:
            continue
        for k in groups[members[s]["spec"]]:
            if k == s:
                continue
            outcome = _compare(data, nodes, prices, limits, s, k)
            if isinstance(outcome, str):
                pending[s][k] = outcome
            else:
                peers[s].append(outcome)
                reverse[k].append(s)
        _prioritize(peers[s], nodes)
        if "tracking" in data:
            for row in tracking["main"][s]:
                k = row["sku"]
                if k in pending[s]:
                    peers[s].append(_recall(row, pending[s].pop(k), nodes, prices, s,
                                            data["tracking"]["price_gap"]))
                    reverse[k].append(s)
            peers[s].sort(key=lambda item: item["sku"])
    result = dict(schema="category-purpose-peers-v2", scope=data["scope"], source=data["pin"],
                review_status="candidate", confidence="按厂家资料和成交窗口推演。单方主张待核，不推定缺失、调价或销售转移。",
                nodes=nodes, peers=peers, pending=pending, reverse=reverse,
                unplaced=[s for s in skus if not nodes[s]["segment"]])
    if "tracking" in data:
        result["schema"] = "category-purpose-peers-v3"
        result["tracking"] = tracking
    return result
