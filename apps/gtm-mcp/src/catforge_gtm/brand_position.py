"""MR-01, observed brand position within the same MR-04 denominators."""

from decimal import Decimal
from typing import Literal

from .catalog import ProductScope, Record, Scope, Text, known
from .categories import RoutingError
from .choices import ChoiceScope
from .market import MarketMember, Segment
from .market_size import (ChannelSize, Component, Growth, MarketSlice, MarketStudy, Totals, Windows,
                          band_study, channel_sizes, composition, market_members)
from .retail import WeeklyEdition
from .semantic import Edition

Position = Literal["above_channel_baseline", "below_channel_baseline", "at_channel_baseline", "unknown"]


class BrandRow(Record):
    market: Text | None
    field: Text | None
    field_name: Text | None
    band: Text | None
    channel: Text
    denominator: Totals
    market_growth: Growth | None
    brand: Component | None
    units_rank: int | None
    revenue_rank: int | None
    brands_with_units: int
    brands_with_revenue: int
    baseline_revenue_share_pct: Decimal | None
    revenue_share_gap_pp: Decimal | None
    relative_position: Position
    weekly_evidence_sha256: Text


class BrandPosition(Record):
    question_id: Literal["MR-01"] = "MR-01"
    method_version: Literal["1.0"] = "1.0"
    scope: Scope | ChoiceScope | ProductScope
    version: Text
    edition: Edition
    weekly_edition: WeeklyEdition
    windows: Windows
    band_basis: Text | None
    price_period: Text | None
    brand_name: Text
    rows: tuple[BrandRow, ...]


def _rank(components: tuple[Component, ...], brand: Component | None, metric: Literal["units", "revenue"]):
    peers = [getattr(item, metric) for item in components if item.key and getattr(item, metric) is not None]
    value = getattr(brand, metric) if brand else None
    rank = 1 + sum(peer > value for peer in peers) if value is not None else None
    return rank, len(peers)


def _row(study: MarketStudy, members: tuple[MarketMember, ...], result: ChannelSize, brand_name: str, *,
         market: str | None = None, field: str | None = None, field_name: str | None = None,
         band: str | None = None, baseline: Decimal | None = None) -> BrandRow:
    components = composition(study, members, result, "brand")
    brand = next((item for item in components if item.key == brand_name), None)
    units_rank, units_count = _rank(components, brand, "units")
    revenue_rank, revenue_count = _rank(components, brand, "revenue")
    observed = brand.revenue_share_pct if brand else None
    gap = observed - baseline if observed is not None and baseline is not None else None
    position = "unknown" if gap is None else ("above_channel_baseline" if gap > 0 else
                                             "below_channel_baseline" if gap < 0 else "at_channel_baseline")
    if band:
        # The population-at-risk for the band is unknown when there is no valid price.
        denominator = result.current.model_copy(update={"expected_cells": None})
    else:
        denominator = result.current
    return BrandRow(market=market, field=field, field_name=field_name, band=band, channel=result.channel,
                    denominator=denominator, market_growth=None if band else result.growth, brand=brand,
                    units_rank=units_rank, revenue_rank=revenue_rank, brands_with_units=units_count,
                    brands_with_revenue=revenue_count, baseline_revenue_share_pct=baseline,
                    revenue_share_gap_pp=gap, relative_position=position, weekly_evidence_sha256=result.evidence_sha256)


def _bands(study: MarketStudy, segment: Segment, members: tuple[MarketMember, ...], brand: str,
           baselines: dict[str, Decimal | None]) -> list[BrandRow]:
    rows = []
    for channel in study.market_map.channels:
        for label in segment.labels or ():
            current = band_study(study, segment, label, channel)
            sizes = channel_sizes(current, members)
            selected = {row.sku for row in current.observations if row.week in study.windows.current}
            active = tuple(member for member in members if member.sku in selected)
            rows.append(_row(current, active, sizes[0], brand, market=segment.name, band=label,
                             baseline=baselines[channel]))
    return rows


def read_brand_position(study: MarketStudy, brand_name: str, *,
                        market: str | None = None, channel: str | None = None) -> BrandPosition:
    """Rank verified main brands in each published slice. Retain empty slices as unknown."""
    all_members = market_members(study)
    if brand_name not in {known(member.brand) for member in all_members}:
        raise RoutingError("未找到授权主品牌。")
    if channel and channel not in study.channels:
        raise RoutingError("周表未发布指定渠道。")
    if market and market not in {item.name for item in study.market_map.markets}:
        raise RoutingError("未找到授权市场。")
    category = [_row(study, all_members, result, brand_name) for result in channel_sizes(study, all_members)]
    baselines = {row.channel: row.brand.revenue_share_pct if row.brand else None for row in category}
    rows = [] if market else category
    for segment in study.market_map.markets:
        if market and segment.name != market:
            continue
        members = market_members(study, MarketSlice(market=segment.name))
        rows.extend(_row(study, members, result, brand_name, market=segment.name, baseline=baselines[result.channel])
                    for result in channel_sizes(study, members))
        for field in segment.fields:
            field_members = market_members(study, MarketSlice(market=segment.name, fields=(field.code,)))
            rows.extend(_row(study, field_members, result, brand_name, market=segment.name, field=field.code,
                             field_name=field.name, baseline=baselines[result.channel])
                        for result in channel_sizes(study, field_members))
        rows.extend(_bands(study, segment, members, brand_name, baselines))
    result = study.market_map
    return BrandPosition(scope=result.scope, version=result.version, edition=result.edition,
                         weekly_edition=study.weekly_edition, windows=study.windows, brand_name=brand_name,
                         band_basis=result.band_basis, price_period=result.price_period,
                         rows=tuple(row for row in rows if channel is None or row.channel == channel))
