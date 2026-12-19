"""BA-04 compares authorized own-product portfolios on a matched channel ledger."""

import re
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Literal

from .catalog import Material, ProductScope, Record, Text, Weekly, known
from .categories import RoutingError
from .market import MarketMember
from .market_size import (ChannelSize, CoverageCounts, MarketSlice, MarketStudy, Totals, Windows, channel_sizes,
                          comparable_skus, coverage_counts, market_members, observed_totals)
from .release import Snapshot
from .retail import WeeklyEdition, monday, price_band


class PortfolioMember(Record):
    sku: Text
    model: Text
    brand: str | None
    in_pool: bool | None
    market: str | None
    series: str | None
    registered_online_week: str | None
    online_cohort: Literal["registered_in_window", "registered_before", "registered_after", "unknown"]
    metadata: tuple[Material, ...]


class Change(Record):
    current_units: Decimal
    previous_units: Decimal
    units_delta: Decimal
    current_revenue: Decimal
    previous_revenue: Decimal
    revenue_delta: Decimal


class SKUContribution(Record):
    sku: Text
    current: Totals
    previous: Totals
    matched_change: Change | None
    first_positive: Weekly | None
    observed_turn: Literal["first_positive_in_window", "positive_in_both", "observed_zero_now", "other_or_unknown"]
    evidence_ids: tuple[Text, ...]


class GroupContribution(Record):
    dimension: Literal["series", "registered_online", "observed_turn", "price_band"]
    label: Text
    current_observed_skus: int
    previous_observed_skus: int
    matched_skus: int
    matched_change: Change | None
    evidence_ids: tuple[Text, ...]


class PortfolioChannel(Record):
    channel: Text
    own: ChannelSize
    market: ChannelSize
    matched_change: Change | None
    products: tuple[SKUContribution, ...]
    groups: tuple[GroupContribution, ...]


class Portfolio(Record):
    question_id: Literal["BA-04"] = "BA-04"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition
    market_edition: Text
    band_basis: Text | None
    price_period: Text | None
    selection: MarketSlice
    windows: Windows
    brand: str | None
    category_coverage: CoverageCounts
    market_coverage: CoverageCounts
    portfolio_coverage: CoverageCounts
    members: tuple[PortfolioMember, ...]
    channels: tuple[PortfolioChannel, ...]


SERIES_FIELDS = {"product_series", "three_series_brand"}


def registered_series(materials: tuple[Material, ...]) -> tuple[str | None, tuple[Material, ...]]:
    evidence = tuple(row for row in materials if row.kind == "parameter" and row.label in SERIES_FIELDS
                     and known(row.value) is not None)
    values = {str(row.value).strip() for row in evidence}
    return (next(iter(values)) if len(values) == 1 else None), evidence


def registered_online(materials: tuple[Material, ...]) -> tuple[str | None, date | None, tuple[Material, ...]]:
    evidence = tuple(row for row in materials
                     if row.kind == "parameter" and row.label == "online_week" and known(row.value) is not None)
    weeks = {str(row.value).strip() for row in evidence}
    if len(weeks) == 1:
        label = next(iter(weeks))
        match = re.fullmatch(r"(20[0-9]{2})年([0-9]{1,2})周", label)
        if match:
            try:
                return label, monday(f"{match[1]}W{int(match[2]):02d}"), evidence
            except ValueError:
                pass
    return None, None, evidence


def _member(snapshot, m: MarketMember, windows: Windows):
    launch_fields = {"online_week", "online_month"}
    proofs = tuple(row for row in snapshot.catalog.materials.get(m.sku, ())
                   if row.kind == "parameter" and row.label in SERIES_FIELDS | launch_fields)
    series, _ = registered_series(proofs)
    registered, day, _ = registered_online(proofs)
    cohort = "unknown"
    if day is not None:
        if day < monday(windows.current[0]):
            cohort = "registered_before"
        elif day > monday(windows.current[-1]):
            cohort = "registered_after"
        else:
            cohort = "registered_in_window"
    return PortfolioMember(sku=m.sku, model=m.model, brand=m.brand, in_pool=snapshot.catalog.in_pool.get(m.sku),
                           market=m.market, series=series,
                           registered_online_week=registered, online_cohort=cohort, metadata=proofs)


def _change(current, previous) -> Change:
    return Change(current_units=current.units, previous_units=previous.units,
                  units_delta=current.units - previous.units, current_revenue=current.revenue,
                  previous_revenue=previous.revenue, revenue_delta=current.revenue - previous.revenue)


def _contribution(rows, current_weeks, previous_weeks, first_positive, matched, sku):
    current = observed_totals([r for r in rows if r.week in current_weeks], len(current_weeks))
    previous = observed_totals([r for r in rows if r.week in previous_weeks], len(previous_weeks))
    turn = "other_or_unknown"
    if first_positive and first_positive.week in current_weeks:
        turn = "first_positive_in_window"
    elif current.units and previous.units:
        turn = "positive_in_both"
    elif current.units == 0 and current.units_cells == len(current_weeks) and previous.units:
        turn = "observed_zero_now"
    return SKUContribution(sku=sku, current=current, previous=previous, first_positive=first_positive,
                           matched_change=_change(current, previous) if matched else None, observed_turn=turn,
                           evidence_ids=[r.evidence_id for r in rows])


def _group(dimension, label, current, previous, matched):
    now = [r for r in current if r.sku in matched]
    base = [r for r in previous if r.sku in matched]
    change = None
    if now or base:
        # In a matched ledger, an empty bucket means zero allocated to this
        # bucket, even when a model has sales in a different price bucket.
        totals = [observed_totals(rows, len(rows)) for rows in (now, base)]
        filled = [t.model_copy(update={"units": t.units or Decimal(0), "revenue": t.revenue or Decimal(0)})
                  for t in totals]
        change = _change(*filled)
    return GroupContribution(dimension=dimension, label=label,
                             current_observed_skus=len({r.sku for r in current}),
                             previous_observed_skus=len({r.sku for r in previous}),
                             matched_skus=len({r.sku for r in (*now, *base)}),
                             matched_change=change, evidence_ids=[r.evidence_id for r in (*now, *base)])


def _groups(study, channel, members, products, current, previous, matched):
    segments = {m.name: m for m in study.market_map.markets}

    def keys(sku, row=None):
        member, product = members[sku], products[sku]
        series = f"{member.brand or '品牌未知'} · {member.series}" if member.series else "系列未知"
        yield "series", series
        yield "registered_online", member.online_cohort
        yield "observed_turn", product.observed_turn
        if row:
            segment = segments.get(member.market)
            band = None
            if segment and segment.cuts_cny and segment.labels and channel in study.market_map.channels:
                band = price_band(row, segment.cuts_cny, segment.labels)
            yield "price_band", f"{member.market} · {band}" if band else "未分档"

    groups = {key: [[], []] for sku in members for key in keys(sku)}
    for index, rows in enumerate((current, previous)):
        for row in rows:
            for key in keys(row.sku, row):
                groups.setdefault(key, [[], []])[index].append(row)
    return tuple(_group(*key, *groups[key], matched) for key in sorted(groups))


def _channel(snapshot, study, scope_size, own_size, members):
    channel = own_size.channel
    rows_by_sku = defaultdict(list)
    current, previous = [], []
    now_weeks, previous_weeks = set(study.windows.current), set(study.windows.previous)
    for row in study.observations:
        if row.channel == channel and row.sku in members:
            rows_by_sku[row.sku].append(row)
            (current if row.week in now_weeks else previous).append(row)
    matched = comparable_skus(current, previous, study.windows)
    products = {}
    allowed_weeks = {w for w in study.weekly_edition.weeks if monday(w) <= monday(study.windows.current[-1])}
    for sku in members:
        first = min((r for r in snapshot.catalog.retail.get(sku, ())
                     if r.channel == channel and r.week in allowed_weeks and r.quantity), key=lambda r: monday(r.week),
                    default=None)
        products[sku] = _contribution(rows_by_sku[sku], now_weeks, previous_weeks, first, sku in matched, sku)
    ordered = sorted(products.values(), key=lambda r: (
        r.matched_change is None, -abs(r.matched_change.revenue_delta) if r.matched_change else 0, r.sku))
    change = None
    if matched:
        change = _change(observed_totals([r for r in current if r.sku in matched], len(matched) * len(now_weeks)),
                         observed_totals([r for r in previous if r.sku in matched], len(matched) * len(previous_weeks)))
    return PortfolioChannel(channel=channel, own=own_size, market=scope_size, matched_change=change, products=ordered,
                            groups=_groups(study, channel, members, products, current, previous, matched))


def read_portfolio(snapshot: Snapshot, study: MarketStudy, selection: MarketSlice = MarketSlice(), *,
                   brand: str | None = None, channel: str | None = None, brand_universe: bool = False) -> Portfolio:
    snapshot.check_current()
    if (study.market_map.version != snapshot.version or study.market_map.scope != snapshot.scope
            or study.weekly_edition != snapshot.weekly_edition):
        raise RoutingError("组合与市场周表的授权范围或版本不一致。")
    market = market_members(study, selection)
    grant = snapshot.catalog.grant
    if brand_universe and brand is None:
        raise RoutingError("品牌组合需要明确的事实主品牌。")
    eligible = grant.own | grant.competitors if brand_universe else grant.own
    own = tuple(m for m in market if m.sku in eligible and (brand is None or m.brand == brand))
    if brand is not None and not own and not brand_universe:
        raise RoutingError("所选范围没有该品牌的授权本品。")
    members = {m.sku: _member(snapshot, m, study.windows) for m in own}
    channels = tuple(_channel(snapshot, study, market_size, own_size, members)
                     for market_size, own_size in zip(channel_sizes(study, market), channel_sizes(study, own), strict=True)
                     if channel is None or channel == own_size.channel)
    scope = ProductScope(**snapshot.scope.model_dump(include=set(ProductScope.model_fields)))
    result = Portfolio(version=snapshot.version, scope=scope, weekly_edition=study.weekly_edition,
                       market_edition=study.market_map.edition.manifest_sha256, band_basis=study.market_map.band_basis,
                       price_period=study.market_map.price_period, selection=selection,
                       windows=study.windows, brand=brand, category_coverage=coverage_counts(study.market_map.members),
                       market_coverage=coverage_counts(market), portfolio_coverage=coverage_counts(own),
                       members=tuple(members.values()), channels=channels)
    snapshot.check_current()
    return result
