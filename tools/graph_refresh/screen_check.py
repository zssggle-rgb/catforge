"""Reconcile a price screen against the weekly control ledger, including absent directions."""
from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal
from itertools import permutations

from tools.category_pipeline.market_policy import target
from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import _key, require, week


def verify(packet, frozen, products, domain, rules, overrides, approved):
    end = frozen.weeks[-1]
    policy = packet["market_policy"]
    changed = set(packet["changes"])
    channels = domain["segmentation"]["channels"]
    require(packet["period"] == end and policy["periods"] == frozen.weeks and
            policy["channels"] == channels and packet["version"] == frozen.digest, "Wrong screen window")
    marks = {s: target(s, p["profile"]["attributes"], rules, overrides) for s, p in products.items()}
    names = {marks.get(s) for s in changed}
    names.update(m["name"] for m in domain["members"] if m["sku"] in changed and m["kind"] == "market")
    affected = changed | {s for s, name in marks.items() if name and name in names}
    affected.update(m["sku"] for m in domain["members"] if m["name"] in names and m["kind"] == "market")
    affected.update(e["anchor"] for e in approved if e["peer"] in changed)
    require({s: marks[s] for s in affected & marks.keys()} ==
            {s: v["market"] for s, v in packet["memberships"].items()}, "Missing current or former neighbour")
    actual = {v["market"] for v in overrides if v.get("compare_actual")}
    last = {s: dict.fromkeys(channels) for s in changed & products.keys()}
    cells = defaultdict(dict)
    for row in frozen.controls:
        sku, ch = row["model_code"], row["channel_type"]
        if ch not in channels or sku not in products:
            continue
        period = week(row["year"], row["week"])
        qty, amt = [Decimal(row[k] or 0) for k in ("units", "revenue")]
        if min(qty, amt) <= 0:
            continue
        if sku in last and (not last[sku][ch] or last[sku][ch]["period"] < period):
            last[sku][ch] = dict(period=period, price=float(amt / qty), evidence_id=hash_of(row))
        if period == end and marks[sku]:
            cells[marks[sku], ch][sku] = float(amt / qty), hash_of(row)
    require(last == packet["activity"], "Missing or undated observation")
    expected = {}
    for (name, ch), offers in cells.items():
        cuts = [] if name in actual else domain["segmentation"]["cuts"][name]
        require(cuts == policy["price_cuts"][name], "Market price policy mismatch")
        for a, b in permutations(offers, 2):
            dest = products[b]
            if a not in affected or dest["own"] is not False or dest["in_pool"] is not True:
                continue
            brands = {_key(products[k]["brand"]) for k in (a, b)}
            if len(brands) != 2 or not all(brands):
                continue
            (x, left), (y, right) = offers[a], offers[b]
            dist = abs(bisect_right(cuts, x) - bisect_right(cuts, y))
            if dist > 1 or abs(x-y)/min(x,y) > rules["boundary_gap" if dist else "price_gap"] + 1e-10:
                continue
            attrs = [products[k]["profile"]["attributes"] for k in (a, b)]
            if any(row.get(k) in rules["broad_values"] for k in rules["spec_fields"] for row in attrs):
                sizes = [float(row[rules["capacity_field"]]) for row in attrs
                         if row.get(rules["capacity_field"]) not in (None, "-", "")]
                if len(sizes) != 2 or min(sizes) <= 0 or max(sizes)/min(sizes) > 1 + rules["capacity_gap"] + 1e-10:
                    continue
            expected[a, b, ch] = ([x, y], [left, right], name)
    edges = packet["candidates"]
    observed = {(e["anchor"], e["peer"], e["channel"]): (e["prices"], e["controls"], e["market"]) for e in edges}
    require(len(observed) == len(edges) and expected == observed, "Missing, repeated or stale directed comparison")
