"""Verify rankings from raw records and reconstruct role evidence from SKU paths."""
from collections import Counter, defaultdict
from copy import deepcopy
from itertools import combinations

import peer_tracking_check
from intake_check import require
from run import fingerprint


def check_mask(peer, nodes, topic, tracking):
    # Independent removal on private links. Check the complete ranking, not just counts.
    parts = deepcopy(peer["purposes"]["products"])
    subjects = deepcopy(nodes)
    for item in parts.values():
        item["links"].pop(topic, None)
    for item in subjects.values():
        item["lead"].pop(topic, None)
        item["options"] = [k for k in item["options"] if k != topic]
    data = dict(peer, purposes=dict(peer["purposes"], products=parts))
    peer_tracking_check.verify(tracking, data, subjects)
    return {s: [r["sku"] for r in rows] for s, rows in tracking["main"].items()}


def _units(index, ids):
    total = 0
    for s in ids:
        n = index[s]["market"]["recent"]["units"]
        if n is None:
            return None
        total += n
    return total


def _supply(index, labels, total, yes, different, grouped=False):
    pool = set(total["skus"])
    missing = pool - (yes | different)
    brands = sorted(set(filter(None, map(labels.get, yes))))
    low, others = _units(index, yes), _units(index, different)
    count, volume = len(pool), total["units"]
    bounds = [] if not volume or low is None or others is None else [low, volume - others, volume]
    if grouped:
        status = "segment_definition"
    elif not yes:
        status = "no_match" if not missing else "unresolved"
    elif len(brands) <= 1:
        status = "limited_brands"
    elif not bounds:
        status = "volume_unknown"
    elif 10 * (count - len(yes)) <= count and 10 * (volume - low) <= volume:
        status = "base_candidate"
    elif len(different) * 10 > count or others * 10 > volume:
        status = "mixed"
    else:
        status = "uncertain"
    return dict(support=sorted(yes), other=sorted(different), unknown=sorted(missing),
                sku_bounds=[len(yes), len(yes) + len(missing), count], unit_bounds=bounds,
                brands=brands, status=status)


def _scope(pool, labels, leads, retained):
    groups = defaultdict(set)
    for s in pool:
        if labels.get(s):
            groups[labels[s]].add(s)

    def majority(keys):
        return sorted(b for b, ids in groups.items() if len(keys & ids) > len(ids) // 2)

    def broad(keys):
        return len(keys) > len(pool) // 2 and len(majority(keys)) > len(groups) // 2

    def passes(keys):
        if not broad(keys):
            return False
        residual = [{labels[i], labels[j]} for i, j in retained if i in keys and j in keys]
        return bool(residual) and not set.intersection(*residual)

    candidate = passes(leads)
    loss = sorted(s for s in leads if not passes(leads - {s})) if candidate else []
    return dict(size=len(pool), brands=len(groups), majority=majority(leads), broad=broad(leads),
                core_candidate=candidate, sensitive_to=loss)


def _entry(index, labels, total, active, support, leads, original, mask, counts, prefix):
    def links(rank):
        return {(s, t) for s, t in combinations(sorted(leads), 2) if labels[s] and labels[t]
                and labels[s] != labels[t] and (s in rank[t] or t in rank[s])}

    prior, later = links(original), links(mask)
    kept = prior & later
    brands = sorted(set(filter(None, map(labels.get, leads))))
    minimum = min((sum(b not in (labels[s], labels[t]) for s, t in kept) for b in brands)) if kept else None
    signal = ("cross_brand" if minimum else "specific_peers" if kept else "rank_dependent" if prior
              else "no_matchup" if len(brands) > 1 else "limited_brands" if leads else "unresolved")
    market = _scope(set(total["skus"]), labels, leads, kept)
    arena = _scope(active, labels, leads, kept)
    stats = dict(rows=1, pairs=len(prior), retained=len(kept), matched=bool(prior), survives=bool(kept),
                 market=market["core_candidate"], stable=market["core_candidate"] and not market["sensitive_to"],
                 arena=arena["core_candidate"], local_only=arena["core_candidate"] and not market["core_candidate"])
    counts.update({prefix + k: int(v) for k, v in stats.items()})
    focus = dict(promoted=sorted(leads), units=_units(index, leads), brands=brands, competition=signal,
                 original=[list(p) for p in sorted(prior)], retained=[list(p) for p in sorted(kept)],
                 entrants=[list(p) for p in sorted(later - prior)], min_after_brand=minimum,
                 market=market, arena=arena)
    return dict(claim=_supply(index, labels, total, support, set()), focus=focus)


def _field(data, labels, total, q, original, mask, counts):
    facts = data["facts"]
    index = facts["index"]
    known = set(total["skus"]) & index.keys()
    rows = {s: index[s]["fields"].get(q, {}) for s in known}
    active = {s for s in known if rows[s].get("active")}
    lead = {s for s in active if rows[s]["level"] == "lead"}
    check = _entry(index, labels, total, active, active, lead, original, mask, counts, "field_")
    direct, promoted = defaultdict(set), defaultdict(set)
    for s in active:
        for d, p in rows[s]["paths"].items():
            if p["basis"] == "standard":
                direct[d].add(s)
                if s in lead and any(index[s]["reasons"][h]["role"] == "核心" for h in p["reasons"]):
                    promoted[d].add(s)
    check["drivers"] = {d: _entry(index, labels, total, active, ids, promoted[d], original, mask,
                                  counts, "driver_") for d, ids in direct.items()}
    check["config"] = []
    for code, value in facts["topics"][q].get("signals", []):
        same, other, disputed = set(), set(), set()
        for s in known:
            node = index[s]
            raw = node["parameters"].get(code, {}).get("raw")
            if code in {x["field"] for x in node["conflicts"]}:
                disputed.add(s)
            elif raw is not None and str(raw).strip() not in ("", "-"):
                (same if str(raw) == str(value) else other).add(s)
        supply = _supply(index, labels, total, same, other, code in data["grouping"])
        counts["config_base"] += int(supply["status"] == "base_candidate")
        check["config"].append(dict(code=code, value=str(value), disputed=sorted(disputed), supply=supply))
    return check


def verify(graph, data, skus, masks):
    facts = data["facts"]
    index = facts["index"]
    labels = {s: v["identity"]["brand"] for s, v in index.items()}
    require(set(masks) == facts["topics"].keys() and all(set(m) == index.keys() for m in masks.values()),
            "重排范围不符")
    original = {s: [t for _, t in sorted((c["relation"]["rank"], t) for t, c in p["comparisons"].items()
                                         if c["relation"]["rank"])] for s, p in facts["products"].items()}
    require(data["original"] == original and skus and len(set(skus)) == len(skus) and set(skus) <= index.keys(),
            "主榜或机型范围不符")
    products = {}
    for s in skus:
        node = index[s]
        fields = {}
        for q, f in node["fields"].items():
            if f["active"]:
                direct = [d for d in f["paths"] if f["paths"][d]["basis"] == "standard"]
                fields[q] = dict(reasons=sorted(f["active"]), direct=sorted(direct), level=f["level"])
        products[s] = dict(segment=node["market"]["segment"], main=original[s], fields=fields)
    segments = {index[s]["market"]["segment"] for s in skus} - {None}
    if len(skus) == len(index):
        segments = set(facts["markets"])
    counts = Counter(products=len(products), markets=len(segments))
    require(fingerprint({k: v for k, v in graph.items() if k != "markets"}) == fingerprint(dict(
            schema="market-core-base-v1", scope=facts["scope"], source=data["pins"], confidence="supply_only",
            review_status="candidate", products=products)) and set(graph["markets"]) == segments, "机型、来源或角色越界")
    for k in segments:
        src = facts["markets"][k]
        expected = dict(name=src["name"], total=src["total"], profiled=src["profiled"],
                        fields={q: _field(data, labels, src["total"], q, original, masks[q], counts)
                                for q in facts["topics"]})
        require(fingerprint(expected) == fingerprint(graph["markets"][k]), f"供给、对手、角色或范围不符 {k}")
    return dict(counts)
