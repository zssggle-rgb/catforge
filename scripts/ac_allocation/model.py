"""One-pass, leave-self-out peer adjustments for fixed battlefield memberships."""

import hashlib
from decimal import Decimal
from statistics import median

from .metrics import feature_vote


def apportion(total, weights, tie_key):
    if not weights or min(weights.values()) < 0:
        raise ValueError("缺少份额或存在负份额")
    values = {b: Decimal(str(w)) for b, w in weights.items()}
    norm = sum(values.values())
    if not norm.is_finite() or norm <= 0:
        raise ValueError("无效份额")
    exact = {b: total * w / norm for b, w in values.items()}
    result = {b: int(n) for b, n in exact.items()}
    order = sorted(
        exact,
        key=lambda b: (
            -(exact[b] - result[b]),
            hashlib.sha256((tie_key + b).encode()).hexdigest(),
        ),
    )
    for b in order[: total - sum(result.values())]:
        result[b] += 1
    return result


def _peers(item, items, rules):
    by_group = {g: [] for g in item.groups}
    for peer in items.values():
        if (
            peer.key == item.key
            or (peer.form, peer.hp) != (item.form, item.hp)
            or item.hp not in ("1", "1.5", "2", "3", "4+")
        ):
            continue
        ratio = max(item.price, peer.price) / min(item.price, peer.price)
        if ratio > 1 + max(rules["windows"]) + 1e-12:
            continue
        min_ratio = 1 + rules["price_advantage"]
        price_vote = int(item.price / peer.price >= min_ratio - 1e-12) - int(
            peer.price / item.price >= min_ratio - 1e-12
        )
        for group in item.groups.keys() & peer.groups.keys():
            common = sorted(set(item.groups[group]) & set(peer.groups[group]))
            if not common:
                continue
            vote, proof = feature_vote(group, item, peer)
            by_group[group].append(
                dict(
                    sku=peer.key,
                    markets=common,
                    ratio=ratio,
                    price=peer.price,
                    reference_units=peer.units * sum(peer.prior[b] for b in common),
                    price_vote=price_vote,
                    feature_vote=vote,
                    metrics=proof,
                    pressure=1 + rules["pressure_step"] * (price_vote + (vote or 0)),
                )
            )
    return by_group


def _estimate(item, peers, rules, window, strength, omit=None):
    scores = {}
    facts = {}
    for group, rows in peers.items():
        pool = [
            p for p in rows if p["ratio"] <= 1 + window + 1e-12 and p["sku"] != omit
        ]
        demand = sum(p["reference_units"] for p in pool)
        pressure = sum(p["pressure"] for p in pool)
        top = max(pool, key=lambda p: (p["reference_units"], p["sku"]), default=None)
        if len(pool) >= rules["min_peers"] and demand > 0:
            scores[group] = demand / pressure
        facts[group] = dict(
            peers=len(pool),
            reference_units=demand,
            pressure=pressure,
            per_rival=scores.get(group),
            top=top["sku"] if top else None,
            top_share=top["reference_units"] / demand if demand else None,
            comparable_features=sum(p["feature_vote"] is not None for p in pool),
            factor=1.0,
        )
    result = dict(item.prior)
    if len(scores) > 1:
        mid = median(scores.values())
        for group, value in scores.items():
            facts[group]["factor"] = min(
                rules["max_factor"], max(rules["min_factor"], (value / mid) ** strength)
            )
        mobile = {
            b: facts[g]["factor"] * item.prior[b]
            for g in scores
            for b in item.groups[g]
        }
        mass = sum(item.prior[b] for b in mobile)
        norm = sum(mobile.values())
        for b, value in mobile.items():
            result[b] = value / norm * mass
    return result, facts, len(scores)


def _leaders(values):
    peak = max(values.values())
    return {b for b, v in values.items() if abs(peak - v) < 1e-10}


def evaluate(item, items, rules):
    peers = (
        _peers(item, items, rules)
        if len(item.prior) > 1
        else {g: [] for g in item.groups}
    )
    base, context, supported = _estimate(
        item, peers, rules, rules["price_window"], rules["strength"]
    )
    scenarios = {"定位初分": item.prior, "基准": base}
    for window in rules["windows"]:
        for strength in rules["strengths"]:
            label = f"价差{window:.0%}_强度{strength:g}"
            scenarios[label] = _estimate(item, peers, rules, window, strength)[0]
    for top in sorted({s["top"] for s in context.values() if s["top"]}):
        scenarios["去头部_" + top] = _estimate(
            item, peers, rules, rules["price_window"], rules["strength"], top
        )[0]
    if min(base.values()) < 0 or any(
        abs(sum(v.values()) - 1) > 1e-9 for v in scenarios.values()
    ):
        raise ValueError(f"{item.key} 份额不守恒")
    leaders = _leaders(base)
    flips = sorted(name for name, w in scenarios.items() if _leaders(w) != leaders)
    if len(base) == 1:
        status = "单战场"
    elif flips:
        status = "主次不稳"
    elif len(leaders) > 1:
        status = "并列"
    elif supported < 2 or any(
        context[g]["per_rival"] is None
        for g, bs in item.groups.items()
        if leaders.intersection(bs)
    ):
        status = "仅定位支持"
    else:
        status = "主场稳定"
    unit = apportion(item.units, base, item.key)
    cents = apportion(item.cents, base, item.key)
    prior_units = apportion(item.units, item.prior, item.key)
    equal_units = apportion(item.units, {b: 1 for b in base}, item.key)
    allocation = {}
    for group, bs in item.groups.items():
        for b in bs:
            values = [v[b] for v in scenarios.values()]
            allocation[b] = dict(
                group=group,
                prior=item.prior[b],
                share=base[b],
                low=min(values),
                high=max(values),
                expected_units=base[b] * item.units,
                units=unit[b],
                cents=cents[b],
                prior_units=prior_units[b],
                equal_units=equal_units[b],
                evidence=item.evidence[b],
            )
    for group, rows in peers.items():
        context[group]["rivals"] = sorted(
            (p for p in rows if p["ratio"] <= 1 + rules["price_window"] + 1e-12),
            key=lambda p: (-p["reference_units"], p["sku"]),
        )
    return dict(
        model=item.model,
        units=item.units,
        cents=item.cents,
        price=item.price,
        markets=allocation,
        status=status,
        leaders=sorted(leaders),
        changes=flips,
        context=context,
        scenario_shares=scenarios,
    )
