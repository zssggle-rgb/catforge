"""BA-01 ties the fact-brand position to same-channel portfolio contributions."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from .brand_drivers import Driver, Mix, reconcile_contributions
from .brand_position import BrandRow, read_brand_position
from .catalog import Digest, ProductScope, Record, Text, canonical_hash, require
from .market_size import ChannelSize, MarketSlice, MarketStudy, Windows, market_members, share
from .portfolio import Change, GroupContribution, PortfolioMember, SKUContribution, read_portfolio
from .portfolio_contributions import Direction, ReportingGroup
from .release import Snapshot
from .retail import WeeklyEdition, mean
from .review_scope import market_week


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
    market_members_sha256: Digest
    market_week_sha256: Digest
    observed: ChannelSize
    market: ChannelSize
    matched: ComparableBrand
    current_position: BrandRow
    previous_position: BrandRow | None
    series: tuple[GroupContribution, ...]
    base_markets: tuple[MarketContribution, ...]
    products: tuple[SKUContribution, ...]
    drivers: tuple[Driver, ...]
    contributions: tuple[Direction, ...]
    reporting: tuple[ReportingGroup, ...]
    mix: Mix


class BrandPerformance(Record):
    method_version: Literal["1.0"] = "1.0"
    driver_version: Literal["1.0"] = "1.0"
    confidence: Literal["conditional"] = "conditional"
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
    snapshot.check_current()
    grant = snapshot.catalog.grant
    allowed = grant.own | grant.competitors
    require(grant.evidence and sorted(allowed) == sorted(m.sku for m in study.market_map.members)
            and all((m.brand, m.model, m.node) == (p.brand, p.model, p.node)
                    for m in study.market_map.members for p in [snapshot.catalog.view(m.sku)]),
            "品牌市场与授权成员不一致")
    weeks = set(study.windows.current + study.windows.previous)
    facts = [r for sku in allowed for r in snapshot.catalog.retail.get(sku, ()) if r.week in weeks]
    require(study.observations == tuple(sorted(facts, key=lambda r: (r.channel, r.sku, r.week))) and
            len({(r.channel, r.sku, r.week) for r in facts}) == len(facts), "品牌周行与当版记录不一致")
    selection = MarketSlice(market=market)
    population = market_members(study, selection)
    roster = {m.sku for m in population}
    baseline = read_brand_position(study, brand, market=market, channel=channel)
    portfolio = read_portfolio(snapshot, study, selection, brand=brand, channel=channel, brand_universe=True)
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
    members = {m.sku: m for m in portfolio.members}
    channels = []
    for c in portfolio.channels:
        position, previous = positions[c.channel], prev_positions.get(c.channel)
        require(position.denominator == c.market.current and position.market_growth == c.market.growth
                and (not previous or previous.denominator == c.market.previous), "品牌位置与同期市场分母不符")
        for row, observed in ((position, c.own.current), (previous, c.own.previous)):
            if row:
                require((row.brand.units if row.brand else None) == observed.units and
                        (row.brand.revenue if row.brand else None) == observed.revenue, "品牌观察与成员不符")
        series = tuple(g for g in c.groups if g.dimension == "series")
        base = _market_changes(c.products, market_by_sku)
        channels.append(BrandPerformanceChannel(
            market_members_sha256=canonical_hash(sorted(roster)),
            market_week_sha256=market_week(study, population, grant.own, c.channel),
            channel=c.channel, observed=c.own, market=c.market, matched=_matched(c),
            current_position=position, previous_position=previous, series=series,
            base_markets=base, products=c.products,
            **reconcile_contributions(study, c, members, roster, grant.own, series, base)))
    require(channels and len(channels) == len(positions), "缺少可核验的市场渠道")
    snapshot.check_current()
    return BrandPerformance(scope=portfolio.scope, version=portfolio.version, brand_name=brand, market_name=market,
                            market_edition=portfolio.market_edition, windows=portfolio.windows,
                            weekly_edition=portfolio.weekly_edition, market_members=portfolio.market_coverage.members,
                            brand_members=portfolio.portfolio_coverage.members, brand_own_members=own,
                            members=portfolio.members, channels=channels)
