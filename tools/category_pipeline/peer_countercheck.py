"""CR-05. Challenge existing top threes using verified peer edges, without rescoring the graph."""
from math import isfinite
from typing import TypedDict

from intake_check import require
from peer_tracking import _gap


class Challenge(TypedDict):
    sku: str
    fills: list[str]
    joint: list[str]
    replaces: list[str]
    protected: list[str]


class Review(TypedDict):
    before: list[str]
    proposed: list[str]
    gaps: list[str]
    challengers: list[Challenge]
    review_status: str


class Countercheck(TypedDict):
    scope: dict
    source: str
    focus: list[str]
    confidence: str
    results: dict[str, Review]


def _value(node, field):
    param = node["parameters"].get(field, {})
    raw = param.get("raw")
    if (not param.get("evidence_id") or raw is None or
            str(raw).strip().casefold() in {"", "-", "--", "null", "unknown", "未知", "其他", "暂无"}):
        return None
    return raw


def _gaps(a, selected, focus):
    gaps = []
    for field in sorted(focus & a["conditions"].keys()):
        value = _value(a, field)
        if value in (None, "无", "否"):
            continue
        others = {_value(b, field) for b in selected}
        if None not in others and value not in others:
            gaps.append(field)
    return gaps


def _distance(a, b):
    if a is None or b is None:
        return None
    x, y = float(a), float(b)
    if not all(isfinite(v) and v > 0 for v in (x, y)):
        return None
    return _gap(x, y)


def _preserves(a, old, new):
    # Protect evidence on the anchor's purchase questions and already matched features.
    wanted = a["lead"].keys()
    if not (wanted & old["lead"].keys()) <= new["lead"].keys():
        return False
    covered = wanted & set(old["options"])
    if not covered <= new["lead"].keys() | set(new["options"]):
        return False
    for field in a["conditions"]:
        value = _value(a, field)
        if value is not None and value == _value(old, field) and value != _value(new, field):
            return False
    return True


def _challenge(s, top, candidate, gaps, nodes, members, policy, edges, recent, roles):
    a, b = nodes[s], nodes[candidate]
    joint = a["lead"].keys() & b["lead"].keys()
    fills = [f for f in gaps if _value(b, f) == _value(a, f)]
    if (not joint or not fills or not a["brand"] or not b["brand"] or a["brand"] == b["brand"]
            or None in (a["own"], b["own"]) or (a["own"] and b["own"])):
        return None
    result = Challenge(sku=candidate, fills=fills, joint=sorted(joint), replaces=[], protected=[])
    form = policy["form"]
    if (not members[s]["spec"] or members[s]["spec"] != members[candidate]["spec"]
            or form and (_value(a, form) is None or _value(a, form) != _value(b, form))):
        return result
    weeks = len(recent.intersection(edges[candidate]["close_weeks"]))
    if (weeks < 2 or edges[candidate]["priority"] == "review" or edges[candidate]["unknown"]
            or fills != gaps):
        return result
    limits = {"price": policy["price_gap"], "capacity": policy["scale_gap"]}
    for old in top:
        if not _preserves(a, nodes[old], b):
            continue
        if weeks < len(recent.intersection(edges[old]["close_weeks"])):
            continue
        if b["brand"] in {nodes[j]["brand"] for j in top if j != old} and b["brand"] != nodes[old]["brand"]:
            continue
        for key, limit in limits.items():
            if limit is None:
                continue
            before = _distance(members[s][key], members[old][key])
            after = _distance(members[s][key], members[candidate][key])
            if before is None or after is None or after > min(before, limit):
                break
        else:
            # A feature comparison cannot overrule volume, persistence or mixed-role nominations.
            if roles[old] == {"purpose"}:
                result["replaces"].append(old)
            else:
                result["protected"].append(old)
    return result


def countercheck(graph: dict, markets: dict, focus: set[str]) -> Countercheck:
    """Review a verified v3 pack. Emit a separate product comparison proposal, never tracking edits."""
    tracking, nodes, members = graph["tracking"], graph["nodes"], markets["members"]
    require(graph["schema"] == "category-purpose-peers-v3" and graph["scope"] == markets["scope"]
            and nodes.keys() == tracking["main"].keys() == graph["peers"].keys()
            and nodes.keys() <= members.keys(), "竞品复核版本或范围不一致")
    recent = set(markets["periods"]["recent"])
    require(recent and recent == set(tracking["weeks"][-len(recent):]), "竞品复核窗口不一致")
    results = {}
    for s, rows in tracking["main"].items():
        top = [row["sku"] for row in rows[:3]]
        edges = {row["sku"]: row for row in graph["peers"][s]}
        require(len(edges) == len(graph["peers"][s]) and len(set(top)) == len(top)
                and set(top) <= edges.keys() and s not in edges
                and edges.keys() <= nodes.keys(), "竞品主榜与有向关系不符")
        item = Review(before=top, proposed=top.copy(), gaps=[], challengers=[],
                      review_status="short" if len(top) < 3 else "unchanged")
        results[s] = item
        if len(top) < 3:
            continue
        gaps = _gaps(nodes[s], [nodes[k] for k in top], focus)
        if not gaps:
            continue
        item.update(gaps=gaps, review_status="needs_review")
        roles = {row["sku"]: set(row["roles"]) for row in rows[:3]}
        for k in sorted(edges.keys() - set(top)):
            option = _challenge(s, top, k, gaps, nodes, members, tracking["policy"], edges, recent, roles)
            if option:
                item["challengers"].append(option)
        eligible = [v for v in item["challengers"] if v["replaces"]]
        if len(eligible) == 1:
            # If several slots qualify, displace only the lowest-ranked one.
            winner = eligible[0]
            item["proposed"][top.index(winner["replaces"][-1])] = winner["sku"]
            item["review_status"] = "candidate"
    return Countercheck(scope=graph["scope"].copy(), source=graph["source"], focus=sorted(focus),
                        confidence="仅核查已登记条件的整榜遗漏，替换提议待复核", results=results)
