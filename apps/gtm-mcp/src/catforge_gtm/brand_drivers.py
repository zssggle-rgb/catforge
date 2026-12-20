"""BA-01. Two independent reconciliations of the same matched brand ledger."""

from decimal import Decimal, localcontext
from typing import Literal

from .catalog import Digest, Record, Text, canonical_hash, require
from .market_size import comparable_skus, share
from .portfolio import Change
from .portfolio_contributions import coverage_breakdown, directional_contributions


class Driver(Record):
    metric: Literal["units", "revenue"]
    channel: Text
    market_before: Decimal | None
    market_after: Decimal | None
    brand_before: Decimal | None
    brand_after: Decimal | None
    net: Decimal | None
    expected_at_old_share: Decimal | None
    market_effect: Decimal | None
    share_effect: Decimal | None
    larger: Literal["market", "share", "tie", "unknown"]
    offsetting: bool
    observed_share_delta_pp: Decimal | None
    opposite_share: bool
    opposite_amount: bool
    reconciled: bool
    matched_market_sha256: Digest
    market_evidence_sha256: Digest
    evidence_ids: tuple[Text, ...]


class Source(Record):
    sku: Text
    model: Text
    market: Text | None
    series: Text | None
    own: bool
    change: Change | None
    units_rank: int | None
    revenue_rank: int | None
    units_direction_pct: Decimal | None
    revenue_direction_pct: Decimal | None
    previous_weight: Decimal | None
    current_weight: Decimal | None
    previous_price: Decimal | None
    current_price: Decimal | None
    evidence_ids: tuple[Text, ...]
    member_sha256: Digest
    product_sha256: Digest


class Mix(Record):
    channel: Text
    status: Literal["complete", "no_matched", "missing_price"]
    products: tuple[Source, ...]
    unavailable_skus: tuple[Text, ...]
    average_delta: Decimal | None = None
    mix_effect: Decimal | None = None
    price_effect: Decimal | None = None
    volume_revenue: Decimal | None = None
    mix_revenue: Decimal | None = None
    price_revenue: Decimal | None = None
    revenue_delta: Decimal | None = None


def _diff(after, before):
    return after - before if before is not None and after is not None else None


def _opposite(left, right):
    return bool(left and right and left * right < 0)


def split_market_share(channel, metric, evidence, market_keys, market_ids):
    """Compute both numerators on M0, including ties and exact net-zero offsets."""
    brand, market = channel.own, channel.market
    x0, x1 = (getattr(brand.growth, p + metric) for p in ("previous_", "current_"))
    m0, m1 = (getattr(market.growth, p + metric) for p in ("previous_", "current_"))
    raw0, raw1 = (getattr(t, metric) for t in (brand.previous, brand.current))
    observed = _diff(share(raw1, getattr(market.current, metric)), share(raw0, getattr(market.previous, metric)))
    net = _diff(x1, x0)
    valid = bool(m0 and m1 and net is not None)
    expected = market_effect = share_effect = None
    larger = "unknown"
    if valid:
        with localcontext() as context:
            context.prec = 64
            require(x0 <= m0 and x1 <= m1, "品牌分子超过同款市场分母")
            scale, relative = x0 * (m1 - m0), m0 * x1 - m1 * x0
            expected, market_effect, share_effect = x0 * m1 / m0, scale / m0, relative / m0
            require(scale + relative == net * m0, "市场项与份额项不平")
            larger = "tie" if abs(scale) == abs(relative) else "market" if abs(scale) > abs(relative) else "share"
    return Driver(metric=metric, channel=channel.channel, market_before=m0, market_after=m1, brand_before=x0,
                  brand_after=x1, net=net, expected_at_old_share=expected, market_effect=market_effect,
                  share_effect=share_effect, larger=larger, offsetting=_opposite(market_effect, share_effect),
                  observed_share_delta_pp=observed, opposite_share=_opposite(observed, share_effect),
                  opposite_amount=_opposite(_diff(raw1, raw0), net), reconciled=valid,
                  matched_market_sha256=canonical_hash(sorted(market_keys)),
                  market_evidence_sha256=canonical_hash(market_ids), evidence_ids=evidence)


def _ratio(value, total):
    return value / total if total and value is not None else None


def _sources(channel, members, own, directions):
    total = channel.matched_change
    ranks_by_delta = {}
    for d in directions:
        sign = 1 if d.direction == "up" else -1
        values = (getattr(row.matched_change, d.metric + "_delta")
                  for row in channel.products if row.matched_change)
        for rank, amount in enumerate(sorted((v for v in values if v * sign > 0), key=abs, reverse=True), 1):
            ranks_by_delta.setdefault((d.metric, amount), (rank, share(abs(amount), d.gross)))
    for row in channel.products:
        member = members[row.sku]
        item = row.matched_change
        ranks = {}
        for metric in ("units", "revenue"):
            delta = getattr(item, metric + "_delta") if item else None
            rank, pct = ranks_by_delta.get((metric, delta), (None, None))
            ranks[metric + "_rank"] = rank
            ranks[metric + "_direction_pct"] = pct
        yield Source(sku=row.sku, model=member.model, market=member.market, series=member.series,
                     own=row.sku in own, change=item, **ranks, evidence_ids=row.evidence_ids,
                     previous_weight=_ratio(item.previous_units, total.previous_units) if item else None,
                     current_weight=_ratio(item.current_units, total.current_units) if item else None,
                     previous_price=_ratio(item.previous_revenue, item.previous_units) if item else None,
                     current_price=_ratio(item.current_revenue, item.current_units) if item else None,
                     member_sha256=canonical_hash(member.model_dump(mode="json")),
                     product_sha256=canonical_hash(row.model_dump(mode="json")))


def split_average_mix(channel, members, own, directions):
    """Use unrounded SKU prices and current quantity weights for the price term."""
    with localcontext() as context:
        context.prec = 64
        products = tuple(_sources(channel, members, own, directions))
        items = [p for p in products if p.change]
        missing = [p.sku for p in items if not p.previous_price or not p.current_price]
        common = dict(channel=channel.channel, products=products, unavailable_skus=missing)
        if not items or missing:
            return Mix(**common, status="missing_price" if items else "no_matched")
        c = channel.matched_change
        before = c.previous_revenue / c.previous_units
        after = c.current_revenue / c.current_units
        # Centering prices is equivalent since both sets of weights sum to
        # one. This keeps an identical-price basket at exactly zero.
        mix = sum((p.current_weight - p.previous_weight) * (p.previous_price - before) for p in items)
        price = sum(p.current_weight * (p.current_price - p.previous_price) for p in items)
        volume = c.units_delta * before
        require(abs(mix + price - (after - before)) < Decimal("1e-25") and
                abs(volume + (mix + price) * c.current_units - c.revenue_delta) < Decimal("1e-25"),
                "结构与同款价格分解未对平")
        return Mix(**common, status="complete", average_delta=after - before,
                   mix_effect=mix, price_effect=price, volume_revenue=volume,
                   mix_revenue=mix * c.current_units, price_revenue=price * c.current_units,
                   revenue_delta=c.revenue_delta)


def reconcile_contributions(study, channel, members, market, own, series, base_markets):
    expected = channel.matched_change
    for breakdown in ([p.matched_change for p in channel.products], [s.matched_change for s in series],
                      [g.change for g in base_markets]):
        changes = [c for c in breakdown if c is not None]
        require(bool(changes) == bool(expected) and (not changes or all(
            sum(getattr(c, k) for c in changes) == getattr(expected, k) for k in Change.model_fields)),
            "单款、基础市场或系列未与品牌量额对平")
    rows = [r for r in study.observations if r.channel == channel.channel and r.sku in market]
    now = [r for r in rows if r.week in study.windows.current]
    prior = [r for r in rows if r.week in study.windows.previous]
    market_keys = comparable_skus(now, prior, study.windows)
    groups = coverage_breakdown(study, channel, members, [r for r in now if r.sku in members],
                                [r for r in prior if r.sku in members])
    require(set(groups[0].skus) == members.keys() & market_keys and len(market_keys) == channel.market.growth.matched_skus,
            "同款品牌和市场名单不符")
    market_ids = [r.evidence_id for r in rows if r.sku in market_keys]
    evidence = [r.evidence_id for r in rows if r.sku in members and r.sku in market_keys]
    drivers = tuple(split_market_share(channel, k, evidence, market_keys, market_ids) for k in ("units", "revenue"))
    directions = directional_contributions(channel, members)
    return dict(drivers=drivers, contributions=directions, reporting=groups,
                mix=split_average_mix(channel, members, own, directions))
