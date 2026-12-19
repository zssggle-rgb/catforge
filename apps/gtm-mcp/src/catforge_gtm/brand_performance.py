"""BA-01 ties the fact-brand position to same-channel portfolio contributions."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from .brand_position import BrandRow, read_brand_position
from .catalog import ProductScope, Record, Text
from .market_size import ChannelSize, MarketSlice, MarketStudy, Windows, share
from .portfolio import Change, GroupContribution, PortfolioMember, SKUContribution, read_portfolio
from .release import Snapshot
from .retail import WeeklyEdition, mean


class BrandPeriod(Record):
    units: Decimal | None
    revenue: Decimal | None
    average_cny: Decimal | None
    volume_share_pct: Decimal | None
    revenue_share_pct: Decimal | None


class ComparableBrand(Record):
    brand_skus: int
    market_skus: int
    current: BrandPeriod
    previous: BrandPeriod
    units_growth_pct: Decimal | None
    revenue_growth_pct: Decimal | None
    average_delta_cny: Decimal | None
    volume_share_delta_pp: Decimal | None
    revenue_share_delta_pp: Decimal | None


class MarketContribution(Record):
    market: Text | None
    matched_skus: int
    change: Change | None


class BrandPerformanceChannel(Record):
    channel: Text
    observed: ChannelSize
    market: ChannelSize
    matched: ComparableBrand
    current_position: BrandRow
    previous_position: BrandRow | None
    series: tuple[GroupContribution, ...]
    base_markets: tuple[MarketContribution, ...]
    products: tuple[SKUContribution, ...]


class BrandPerformance(Record):
    method_version: Literal["1.0"] = "1.0"
    question_id: Literal["BA-01"] = "BA-01"
    scope: ProductScope
    version: Text
    brand_name: Text
    market_name: Text | None
    market_edition: Text
    windows: Windows
    weekly_edition: WeeklyEdition
    market_members: int
    brand_members: int
    brand_own_members: int
    members: tuple[PortfolioMember, ...]
    channels: tuple[BrandPerformanceChannel, ...]


def _difference(a, b):
    return a - b if a is not None and b is not None else None


def _growth(a, b):
    return share(_difference(a, b), b)


def _matched(channel):
    brand, market = channel.own.growth, channel.market.growth
    now = BrandPeriod(units=brand.current_units, revenue=brand.current_revenue,
                      average_cny=mean(brand.current_units, brand.current_revenue),
                      volume_share_pct=share(brand.current_units, market.current_units),
                      revenue_share_pct=share(brand.current_revenue, market.current_revenue))
    before = BrandPeriod(units=brand.previous_units, revenue=brand.previous_revenue,
                         average_cny=mean(brand.previous_units, brand.previous_revenue),
                         volume_share_pct=share(brand.previous_units, market.previous_units),
                         revenue_share_pct=share(brand.previous_revenue, market.previous_revenue))
    return ComparableBrand(brand_skus=brand.matched_skus, market_skus=market.matched_skus,
                           current=now, previous=before, units_growth_pct=_growth(now.units, before.units),
                           revenue_growth_pct=_growth(now.revenue, before.revenue),
                           average_delta_cny=_difference(now.average_cny, before.average_cny),
                           volume_share_delta_pp=_difference(now.volume_share_pct, before.volume_share_pct),
                           revenue_share_delta_pp=_difference(now.revenue_share_pct, before.revenue_share_pct))


def _market_changes(changes, market_by_sku):
    groups = defaultdict(list)
    for row in changes:
        if row.matched_change:
            groups[market_by_sku[row.sku]].append(row.matched_change)
    results = []
    for market in sorted(set(market_by_sku.values()), key=lambda name: (name is None, name or "")):
        rows = groups[market]
        total = Change(**{field: sum(getattr(row, field) for row in rows) for field in Change.model_fields}) if rows else None
        results.append(MarketContribution(market=market, matched_skus=len(rows), change=total))
    return tuple(results)


def read_brand_performance(snapshot: Snapshot, study: MarketStudy, brand: str, *,
                           market: str | None = None, channel: str | None = None) -> BrandPerformance:
    # MR-01 ranks fact main brands in the authorized market. BA-04 uses the
    # same decomposition for the named fact-brand cohort rather than changing ownership.
    baseline = read_brand_position(study, brand, market=market, channel=channel)
    portfolio = read_portfolio(snapshot, study, MarketSlice(market=market), brand=brand, channel=channel,
                               brand_universe=True)
    positions = {r.channel: r for r in baseline.rows if r.market == market and r.field is None and r.band is None}
    prev_positions = {}
    if study.windows.previous:
        previous = study.model_copy(update={"windows": Windows(current=study.windows.previous, previous=()),
                                            "observations": tuple(r for r in study.observations
                                                                  if r.week in study.windows.previous)})
        past = read_brand_position(previous, brand, market=market, channel=channel)
        prev_positions = {r.channel: r for r in past.rows if r.market == market and r.field is None and r.band is None}
    market_by_sku = {m.sku: m.market for m in portfolio.members}
    own = len(snapshot.catalog.grant.own & market_by_sku.keys())
    channels = tuple(BrandPerformanceChannel(
        channel=c.channel, observed=c.own, market=c.market, matched=_matched(c),
        current_position=positions[c.channel], previous_position=prev_positions.get(c.channel),
        series=[g for g in c.groups if g.dimension == "series"],
        base_markets=_market_changes(c.products, market_by_sku), products=c.products)
        for c in portfolio.channels)
    return BrandPerformance(scope=portfolio.scope, version=portfolio.version, brand_name=brand, market_name=market,
                            market_edition=portfolio.market_edition, windows=portfolio.windows,
                            weekly_edition=portfolio.weekly_edition, market_members=portfolio.market_coverage.members,
                            brand_members=portfolio.portfolio_coverage.members, brand_own_members=own,
                            members=portfolio.members, channels=channels)
