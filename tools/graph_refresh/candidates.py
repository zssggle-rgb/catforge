"""Evidence-bearing candidates. Nothing produced here changes an approved relationship."""
from __future__ import annotations

import re
from copy import deepcopy
from collections import defaultdict
from decimal import Decimal

from tools.fact_graph.review import hash_of
from tools.metric_graph.availability import Inventory
from tools.category_pipeline.market_policy import compile_market, target
from tools.metric_graph.bands import band_label
from tools.metric_graph.pool import _profile, fields
from tools.metric_graph.sources import _key, eligible_peer, identities, require, week
from tools.value_battlefields.markets import compatible, positive

from . import screen_check


def impact(before, after):
    changes = {}
    for sku in sorted(before.keys() | after.keys()):
        if sku not in before:
            changes[sku] = ["entered"]
        elif sku not in after:
            changes[sku] = ["exited"]
        else:
            delta = sorted(k for k, v in after[sku].items() if before[sku].get(k) != v)
            if delta:
                changes[sku] = delta
    return changes


def profiles(cfg, frozen, material, inventory):
    by_sku = defaultdict(lambda: dict(attributes=[], manufacturer=[]))
    for entry in material:
        r = entry["row"]
        by_sku[r["model_code"]][entry["source"]].append(r)
    roster = identities(frozen)
    inv = {r["model_code"]: Inventory(**r) for r in inventory}
    require(inv.keys() == roster.keys() and len(inv) == len(inventory), "Partial inventory")
    valid, gaps = {}, {}
    params, slots = fields(cfg)
    for sku, item in roster.items():
        inv[sku].validate(item)
        status, refs = inv[sku].material(cfg.facts["category"]["price_labels"])
        if item["status"] != "matched" or status != "available":
            gaps[sku] = status if item["status"] == "matched" else "identity_review"
            continue
        rows = by_sku[sku]
        try:
            p = _profile(cfg, item, rows, refs, params, slots)
        except ValueError:
            gaps[sku] = "ambiguous_profile"
            continue
        row = next(r for r in rows["manufacturer"] if r["id"] == p["row_id"])
        positioning = [dict(slot=i, title=row[f"slot{i}_title"], description=row[f"slot{i}_desc"],
                            tag=row[f"slot{i}_tag"]) for i in range(1, 4)]
        valid[sku] = dict(profile=p, positioning=positioning, model=item["model_name"],
                          brand=item["brand_name"], own=item["own"], in_pool=item["in_pool"])
    return valid, gaps


def classify(sku, product, rules, overrides, *, archive=False):
    p = product["profile"]
    spec = [p["attributes"].get(k) for k in rules["spec_fields"]]
    name = target(sku, p["attributes"], rules, overrides)
    if not name:
        return dict(market=None, spec=spec, fields={}, reason="market_review")
    # Source rows contain no adopted choice criteria. Do not predict a shared
    # battlefield here. Reviewed links are joined from the graph in move_source.
    if not archive:
        return dict(market=name, spec=spec, fields={}, reason="awaiting_evidence")
    # Only for checking the fingerprint of previously sealed review packets.
    market = next((m for m in rules["base_markets"] if m["name"] == name), dict(name=name, fields=[]))
    hits = {}
    for field in market["fields"]:
        patterns = [rules["needs"][k]["point"] for k in field["needs"] if rules["needs"][k].get("point")]
        slots = [r["slot"] for r in p["claims"] if any(
            re.search(exp, str(r.get("title") or "") + " " + str(r.get("description") or ""), re.I)
            for exp in patterns)]
        if slots:
            hits[market["name"] + " · " + field["name"]] = slots
    return dict(market=market["name"], spec=spec, fields=hits, reason="claim_screening")


def _last_prices(frozen):
    """Keep an explicitly dated observation per channel, never carry it over."""
    result = {}
    seen = set()
    for row in frozen.controls:
        period = week(row["year"], row["week"])
        key = row["model_code"], row["channel_type"]
        require(period in frozen.weeks and (key, period) not in seen, "Duplicate or foreign weekly control")
        seen.add((key, period))
        if row["units"] is None or row["revenue"] is None:
            continue
        q, a = Decimal(row["units"]), Decimal(row["revenue"])
        if q > 0 and a > 0 and (key not in result or result[key]["period"] < period):
            result[key] = dict(period=period, price=float(a / q), evidence_id=hash_of(row))
    return result


def prices(frozen, last=None):
    rows = _last_prices(frozen) if last is None else last
    return {k: (v["price"], v["evidence_id"]) for k, v in rows.items() if v["period"] == frozen.weeks[-1]}


def review(cfg, frozen, products, gaps, changes, domain, rules, overrides, approved):
    """Recompute both directions of affected neighbourhoods using published cuts."""
    basis = deepcopy(domain["segmentation"])
    policy = compile_market(rules, basis, frozen.weeks, overrides)
    basis["cuts"] = policy["price_cuts"]
    actual = {r["market"] for r in overrides if r.get("compare_actual")}
    for name in actual:
        basis["labels"][name] = ["按实价比较"]
    existing = defaultdict(set)
    for row in domain["members"]:
        existing[row["sku"]].add(row["name"])
    prev = {(r["anchor"], r["peer"]) for r in approved}
    assignments = {s: classify(s, p, policy, policy["overrides"]) for s, p in products.items()}
    last = _last_prices(frozen)
    observed = prices(frozen, last)
    activity = {s: {ch: last.get((s, ch)) for ch in policy["channels"]} for s in changes if s in products}
    groups = {g for s in changes for g in existing[s]}
    groups.update(assignments[s]["market"] for s in changes if s in assignments)
    groups.discard(None)
    changeset = set(changes)
    neighbours = {s for s, a in assignments.items() if a["market"] in groups or existing[s] & groups}
    neighbours |= {a for a, b in prev if b in changeset}
    neighbours |= changeset
    edges, held = [], []
    for a in sorted(neighbours & products.keys()):
        market = assignments[a]["market"]
        if not market or market not in basis["cuts"]:
            held.append(a)
            continue
        for b in sorted(products):
            if (a == b or not eligible_peer(products[b]) or assignments[b]["market"] != market
                    or products[a]["brand"] == products[b]["brand"]):
                continue
            for channel in basis["channels"]:
                if (a, channel) not in observed or (b, channel) not in observed:
                    continue
                def offer(s):
                    return (observed[s, channel][0], positive(products[s]["profile"]["attributes"].get(
                        rules["capacity_field"])), _key(products[s]["brand"]))
                broad = any(v in rules["broad_values"] for v in assignments[a]["spec"] + assignments[b]["spec"])
                match = compatible(offer(a), offer(b), basis["cuts"][market], rules, broad)
                if not match:
                    continue
                evidence = [observed[s, channel][1] for s in (a, b)]
                edges.append(dict(anchor=a, peer=b, channel=channel, market=market,
                                  match="按实价比较" if market in actual else match,
                                  prices=[offer(a)[0], offer(b)[0]],
                                  band=band_label(basis, market, channel, offer(a)[0]), shared=[],
                                  confidence="candidate", previous=(a, b) in prev, evidence_id=hash_of(evidence),
                                  controls=evidence))
    impacted = sorted([a, b] for a, b in prev if {a, b} & neighbours)
    affected = sorted(neighbours & products.keys())
    packet = dict(schema="market-screen/v2", project_id=cfg.project, category_code=cfg.category, version=frozen.digest,
                review_status="pending", period=frozen.weeks[-1], changes=changes, exclusions=gaps,
                activity=activity, market_policy=policy,
                evidence_id=hash_of([rules, basis, overrides]), markets=sorted(groups),
                profiles={s: products[s] for s in affected if s in changeset},
                memberships={s: assignments[s] for s in affected}, uncalibrated=held,
                previous=impacted, candidates=edges, old_members={s: sorted(existing[s]) for s in neighbours})
    screen_check.verify(packet, frozen, products, domain, rules, overrides, approved)
    return packet


def verify_review(packet, products, *, archive=False):
    require(packet["review_status"] == "pending", "Candidate cannot be approved by the builder")
    require((archive and "schema" not in packet) or packet.get("schema") == "market-screen/v2",
            "Unknown screening version")
    if not archive:
        require(not any(v["fields"] for v in packet["memberships"].values()), "Unverified battlefield")
    for row in packet["candidates"]:
        a, b = row["anchor"], row["peer"]
        require(a in products and a != b and eligible_peer(products.get(b))
                and _key(products[a]["brand"]) != _key(products[b]["brand"])
                and (archive or row["shared"] == [])
                and all(packet["memberships"][s]["market"] == row["market"] for s in (a, b))
                and row["evidence_id"] == hash_of(row["controls"]), "Invalid candidate scope or evidence")
