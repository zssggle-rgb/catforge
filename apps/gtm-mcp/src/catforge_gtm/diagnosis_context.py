"""BA-06 compares the same products on both windows and the latest week."""

from decimal import Decimal
from typing import Literal

from .brand_performance import BrandPerformanceChannel
from .brand_risk import share_path
from .business_performance import ChannelTrend
from .catalog import Record, Text, canonical_hash, known, require
from .market_size import MarketSlice, MarketStudy, comparable_skus, market_members, share
from .product_position import ProductPosition


class Benchmark(Record):
    previous_share_pct: Decimal | None
    current_share_pct: Decimal | None
    latest_share_pct: Decimal | None
    other_growth_pct: Decimal | None
    at_previous_share: Decimal | None
    gap: Decimal | None
    delta_pp: Decimal | None
    recovery: Literal["below", "restored", "above_or_equal", "unknown"]


class FieldChange(Record):
    label: Text
    role: Text | None
    comparable_skus: int
    brand_skus: int
    brand_revenue_delta_pp: Decimal | None
    product_revenue_delta_pp: Decimal | None
    evidence_sha256: Text


class BrandChange(Record):
    name: Text
    category_skus: int
    brand_skus: int
    category_revenue_growth_pct: Decimal | None
    category_revenue_share_delta_pp: Decimal | None
    product_decline_rank: int | None
    decline_contribution_pct: Decimal | None
    fields: tuple[FieldChange, ...]


class MarketChange(Record):
    comparable_other_skus: int
    other_units_delta: Decimal
    other_revenue_delta: Decimal
    own_units_share_delta_pp: Decimal | None
    own_revenue_share_delta_pp: Decimal | None
    units: Benchmark
    revenue: Benchmark
    cohort_sha256: Text
    signal: Literal["investigate", "rebound", "mixed", "resilient", "unknown"]


def _difference(now, before):
    return now - before if now is not None and before is not None else None


def benchmark(own, total):
    """All shares include this SKU. Only the peer growth rate excludes it."""
    a, b, c = own
    x, y, z = total
    previous, current, last = share(a, x), share(b, y), share(c, z)
    expected = a * y / x if x and y and a is not None else None
    delta = _difference(current, previous)
    recovery = "unknown"
    if last is not None and delta is not None:
        recovery = "below" if last < previous else "restored" if delta < 0 else "above_or_equal"
    return Benchmark(previous_share_pct=previous, current_share_pct=current, latest_share_pct=last,
                     at_previous_share=expected, gap=_difference(b, expected), delta_pp=delta,
                     other_growth_pct=share((y - b) - (x - a), x - a), recovery=recovery)


def _signal(units, revenue):
    if "unknown" in (units.recovery, revenue.recovery):
        return "unknown"
    if units.delta_pp < 0 and revenue.delta_pp < 0 and "below" in (units.recovery, revenue.recovery):
        return "investigate"
    if "below" in (units.recovery, revenue.recovery):
        return "mixed"
    return "rebound" if "restored" in (units.recovery, revenue.recovery) else "resilient"


def market_change(study: MarketStudy, position: ProductPosition, channel: str, trend: ChannelTrend):
    sku = position.product.sku
    site = next((r for r in position.places if r.field is None and r.size.channel == channel), None)
    if not site or not study.windows.previous:
        return None
    members = {m.sku for m in market_members(study, MarketSlice(market=site.market))}
    rows = [r for r in study.observations if r.channel == channel and r.sku in members]
    now = [r for r in rows if r.week in study.windows.current]
    prior = [r for r in rows if r.week in study.windows.previous]
    cohort = comparable_skus(now, prior, study.windows)
    if sku not in cohort or len(cohort) <= 1:
        return None
    m = site.size.growth
    require(len(cohort) == m.matched_skus, "市场可比机型范围变化")
    latest = [r for r in now if r.sku in cohort and r.week == study.windows.current[-1]]
    a, b, c = trend.recent.previous, trend.recent.current, trend.latest.current
    units = benchmark((a.units, b.units, c.units),
                      (m.previous_units, m.current_units, sum(r.quantity for r in latest)))
    revenue = benchmark((a.revenue, b.revenue, c.revenue),
                        (m.previous_revenue, m.current_revenue, sum(r.amount for r in latest)))
    return MarketChange(comparable_other_skus=len(cohort) - 1, cohort_sha256=canonical_hash(sorted(cohort)),
                        other_units_delta=(m.current_units - b.units) - (m.previous_units - a.units),
                        other_revenue_delta=(m.current_revenue - b.revenue) - (m.previous_revenue - a.revenue),
                        own_units_share_delta_pp=units.delta_pp, own_revenue_share_delta_pp=revenue.delta_pp,
                        units=units, revenue=revenue, signal=_signal(units, revenue))


def brand_change(study: MarketStudy, position: ProductPosition, channel: BrandPerformanceChannel):
    """Rank negative contributions before pagination. Keep field and category scopes separate."""
    product = position.product
    decreases = {p.sku: -p.matched_change.revenue_delta for p in channel.products
                 if p.matched_change and p.matched_change.revenue_delta < 0}
    loss = decreases.get(product.sku)
    rank = 1 + sum(x > loss for x in decreases.values()) if loss else None
    ledger = {(r.sku, r.week): r for r in study.observations if r.channel == channel.channel
              and r.quantity is not None and r.amount is not None}
    windows = (study.windows.previous, study.windows.current)
    fields = []
    for field in product.fields:
        members = market_members(study, MarketSlice(market=product.market, fields=(field.code,)))
        codes = {m.sku for m in members}
        brand = share_path(ledger, codes, {m.sku for m in members if m.brand == product.brand}, windows)
        own = share_path(ledger, codes, {product.sku}, windows)
        if brand.market_skus < 2 or not own.brand_skus:
            continue
        fields.append(FieldChange(label=field.name, role=known(field.role), comparable_skus=brand.market_skus,
                                  brand_skus=brand.brand_skus, evidence_sha256=brand.evidence_sha256,
                                  brand_revenue_delta_pp=_difference(*reversed(brand.share_pct)),
                                  product_revenue_delta_pp=_difference(*reversed(own.share_pct))))
    return BrandChange(name=product.brand, category_skus=channel.matched.market_skus,
                       category_revenue_growth_pct=channel.matched.revenue_growth_pct,
                       brand_skus=channel.matched.brand_skus,
                       category_revenue_share_delta_pp=channel.matched.revenue_share_delta_pp,
                       product_decline_rank=rank, decline_contribution_pct=share(loss, sum(decreases.values())),
                       fields=fields)


class ChangeSplit(Record):
    metric: Literal["units", "revenue"]
    unit: Literal["台", "元"]
    status: Literal["incomplete", "no_market", "no_denominator", "comparable"]
    previous: Decimal | None
    current: Decimal | None
    actual: Decimal | None
    market_previous: Decimal | None
    market_current: Decimal | None
    benchmark: Decimal | None
    market_delta: Decimal | None
    relative_delta: Decimal | None
    others_delta: Decimal | None
    check_first: Literal["market", "own", "both", "neither", "unknown"]
    evidence_ids: tuple[Text, ...]
    cohort_sha256: Text | None
    market_evidence_sha256: Text | None


def split_change(metric, change, market, place):
    """Decompose the actual change at the old share of one fixed MR-05 population."""
    require(metric in ("units", "revenue"), "未知诊断指标")
    a, b = change.previous, change.current
    before, now = getattr(a, metric), getattr(b, metric)
    complete = all(p.expected_weeks == p.reported_volume_weeks == p.reported_revenue_weeks == 4
                   and p.units is not None and p.revenue is not None for p in (a, b))
    actual = _difference(now, before)
    status = "no_market" if complete else "incomplete"
    first = "unknown"
    x = y = expected = effect = gap = others = cohort = source = None
    if market is not None:
        require(complete and place is not None and place.field is None and place.comparison
                and place.comparison.status == "comparable", "固定市场成员或本款周覆盖不符")
        growth = place.size.growth
        x, y = getattr(growth, "previous_" + metric), getattr(growth, "current_" + metric)
        cohort, source = market.cohort_sha256, place.size.evidence_sha256
        row, points = getattr(market, metric), getattr(place.comparison, metric)
        others = getattr(market, "other_" + metric + "_delta")
        require(growth.matched_skus == market.comparable_other_skus + 1 and growth.matched_skus > 1
                and cohort == points.previous.fixed_sha256 == points.current.fixed_sha256
                and points.product_change == actual and points.fixed_pp == row.delta_pp
                and points.previous.fixed_share_pct == row.previous_share_pct == share(before, x)
                and points.current.fixed_share_pct == row.current_share_pct == share(now, y)
                and others == (y - now) - (x - before), "市场与本款固定组对照不符")
        status = "no_denominator"
        if x > 0 and y > 0:
            status = "comparable"
            expected = row.at_previous_share
            require(expected == before * y / x and row.gap == now - expected, "原份额折算与本款差额不符")
            effect, gap = expected - before, row.gap
            # Compare exact numerators. A rounded percentage can change a tie.
            market_loss = before * (x - y)
            own_loss = before * y - now * x
            first = ("neither" if max(market_loss, own_loss) <= 0 else "both" if market_loss == own_loss
                     else "market" if market_loss > own_loss else "own")
    return ChangeSplit(metric=metric, unit="台" if metric == "units" else "元", status=status,
                       previous=before, current=now, actual=actual, market_previous=x, market_current=y,
                       benchmark=expected, market_delta=effect, relative_delta=gap, others_delta=others,
                       check_first=first, cohort_sha256=cohort, market_evidence_sha256=source,
                       evidence_ids=a.evidence_ids + b.evidence_ids)
