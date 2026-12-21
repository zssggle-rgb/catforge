"""MR-01. Select positions only after accounting for the full same-channel brand universe."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from .brand_position import BrandPosition, BrandRow, _rank, read_brand_position
from .catalog import Digest, Record, Text, canonical_hash, known, require
from .categories import RoutingError
from .market_size import (ChannelSize, Component, MarketSlice, MarketStudy, band_study, channel_sizes,
                          compare_components, market_members, price_basis_available, share)


class FixedStanding(Record):
    brand: Component | None
    market_units: Decimal | None
    market_revenue: Decimal | None
    units_rank: int | None
    revenue_rank: int | None
    brands_with_units: int
    brands_with_revenue: int


class StandingChange(Record):
    matched_skus: int
    previous: FixedStanding
    current: FixedStanding
    units_pp: Decimal | None
    revenue_pp: Decimal | None
    evidence_sha256: Digest


class PositionLine(Record):
    row: BrandRow
    members_sha256: Digest
    brand_evidence_sha256: Digest | None
    brand_units_cells: int
    brand_revenue_cells: int
    unidentified: Component | None
    contribution_pct: Decimal | None
    change: StandingChange | None
    thin: bool


class AttributionGap(Record):
    source: Literal["unassigned", "conflict"]
    members: int
    units: Decimal | None
    revenue: Decimal | None
    contribution_pct: Decimal | None
    evidence_sha256: Digest


class ChannelStanding(Record):
    channel: Text
    baseline: int
    primary_markets: tuple[int, ...]
    stronger: tuple[int, ...]
    weaker: tuple[int, ...]
    reversals: tuple[int, ...]
    selected: tuple[int, ...]
    gaps: tuple[AttributionGap, ...]
    uncovered_bands: tuple[Text, ...]


Breakdown = Literal["market", "price_band", "field"]


class BrandLandscape(Record):
    method_version: Literal["1.0"] = "1.0"
    market: Text | None
    field: Text | None
    band: Text | None
    compare: bool
    breakdown: Breakdown
    channels: tuple[ChannelStanding, ...]
    lines: tuple[PositionLine, ...]
    rows_sha256: Digest


def _standing(groups, period, totals, brand):
    components = tuple(getattr(item, period).fixed for item in groups if getattr(item, period))
    target = next((x for x in components if x.key == brand), None)
    u, un = _rank(components, target, "units")
    r, rn = _rank(components, target, "revenue")
    return FixedStanding(brand=target, market_units=getattr(totals, period + "_units"),
                         market_revenue=getattr(totals, period + "_revenue"), units_rank=u, revenue_rank=r,
                         brands_with_units=un, brands_with_revenue=rn)


def _movement(groups, size, brand):
    old = _standing(groups, "previous", size.growth, brand)
    now = _standing(groups, "current", size.growth, brand)
    target = next((x for x in groups if x.key == brand), None)
    # A solitary observed brand supplies a denominator, but no competition for rank.
    def difference(metric):
        if not target or getattr(now, "brands_with_" + metric) < 2:
            return None
        return getattr(target, "fixed_" + metric + "_pp")

    return StandingChange(matched_skus=size.growth.matched_skus, previous=old, current=now,
                          units_pp=difference("units"), revenue_pp=difference("revenue"),
                          evidence_sha256=canonical_hash([g.evidence_sha256 for g in groups]))


def _line(study: MarketStudy, members, size: ChannelSize, row: BrandRow, brand, category_revenue, compare):
    groups = compare_components(study, members, size, "brand")
    current = {g.key: g.current for g in groups if g.current}
    target = current.get(brand)
    observed = target.observed if target and (not row.band or target.observed.observed_cells) else None
    if observed and row.band:
        # Only positively priced SKU-weeks enter an observed band. The comparison above
        # keeps the full roster to reselect the same band in BOTH periods.
        active = {r.sku for r in study.observations if r.week in study.windows.current}
        observed = observed.model_copy(update={"members": sum(m.sku in active and known(m.brand) == brand
                                                               for m in members)})
    total = size.current.model_copy(update={"expected_cells": None}) if row.band else size.current
    require(row.weekly_evidence_sha256 == size.evidence_sha256 and row.denominator == total
            and row.brand == observed and row.channel == size.channel, "品牌量额、分母或周成交凭据不一致")
    for metric in ("units", "revenue"):
        rank = _rank(tuple(g.observed for g in current.values()), observed, metric)
        require(rank == (getattr(row, metric + "_rank"), getattr(row, "brands_with_" + metric)),
                "品牌排名与完整已知品牌组不符")
    contribution = None
    if observed and row.market and not row.field and not row.band:
        contribution = share(observed.revenue, category_revenue)
    unknown = current.get(None)
    thin = (row.brands_with_revenue < 2 or total.revenue_cells != total.expected_cells or
            bool(unknown and unknown.revenue_cells))
    return PositionLine(row=row, members_sha256=canonical_hash(sorted(m.sku for m in members)),
                        brand_evidence_sha256=target.evidence_sha256 if target else None,
                        brand_units_cells=target.units_cells if target else 0,
                        brand_revenue_cells=target.revenue_cells if target else 0,
                        unidentified=unknown.observed if unknown else None, contribution_pct=contribution,
                        change=_movement(groups, size, brand) if compare and study.windows.previous else None, thin=thin)


def _gaps(study, channel, brand, category_revenue):
    result = []
    for reason in ("unassigned", "conflict"):
        pool = market_members(study, MarketSlice(coverage=reason))
        members = tuple(m for m in pool if known(m.brand) == brand)
        if members:
            size = next(s for s in channel_sizes(study, members) if s.channel == channel)
            result.append(AttributionGap(source=reason, members=len(members), units=size.current.units,
                                         revenue=size.current.revenue,
                                         contribution_pct=share(size.current.revenue, category_revenue),
                                         evidence_sha256=size.evidence_sha256))
    return tuple(result)


def _amount(row):
    return row.brand.revenue if row.brand else None


def _ordered(line):
    row = line.row
    return (_amount(row) is None, -(_amount(row) or 0), -abs(row.revenue_share_gap_pp or 0),
            row.market or "", row.field or "", row.band or "")


def _channels(study, brand, lines, market, field, band, breakdown):
    positions = defaultdict(list)
    directions = defaultdict(set)
    for i, line in enumerate(lines):
        row = line.row
        positions[row.channel].append(i)
        if row.market and not row.field and not row.band and row.revenue_share_gap_pp:
            directions[row.market].add(row.relative_position)
    for channel, indices in positions.items():
        base, = (i for i in indices if lines[i].row.market is None)
        total = _amount(lines[base].row)
        indices.sort(key=lambda i: _ordered(lines[i]))
        markets = [i for i in indices if lines[i].row.market and not lines[i].row.field and not lines[i].row.band]
        amount = _amount(lines[markets[0]].row) if markets else None
        leaders = [i for i in markets if amount and _amount(lines[i].row) == amount]
        gaps = _gaps(study, channel, brand, total)
        if market is None:
            # Only mutually exclusive markets and the two attribution gaps are additive.
            for metric in ("units", "revenue"):
                parts = [getattr(lines[i].row.brand, metric) for i in markets if lines[i].row.brand]
                parts.extend(getattr(g, metric) for g in gaps)
                known_values = [x for x in parts if x is not None]
                require((sum(known_values) if known_values else None) == getattr(lines[base].row.brand, metric),
                        "品牌基础市场与未归属、冲突量额无法对账")
        selected = []
        if field or band:
            for i in indices:
                row = lines[i].row
                if (field and field in (row.field, row.field_name)) or (band and band == row.band):
                    selected.append(i)
            if len(selected) > 1:
                raise RoutingError("请指定唯一的直接战场编码或市场内价带。")
        uncovered = [lines[i].row.market for i in markets
                     if not any(lines[k].row.market == lines[i].row.market and lines[k].row.band for k in indices)]
        if (field or (band and market not in uncovered)) and not selected:
            raise RoutingError("该范围未找到点名战场或价带，请按已发布全名查询。")
        if breakdown != "market":
            attribute = "band" if breakdown == "price_band" else "field"
            selected = [i for i in indices if getattr(lines[i].row, attribute)]
        yield ChannelStanding(channel=channel, baseline=base, primary_markets=leaders,
                              stronger=[i for i in markets if (lines[i].row.revenue_share_gap_pp or 0) > 0],
                              weaker=[i for i in markets if (lines[i].row.revenue_share_gap_pp or 0) < 0],
                              reversals=[i for i in markets if len(directions[lines[i].row.market]) > 1],
                              selected=selected, gaps=gaps, uncovered_bands=uncovered)


def select_brand_positions(study: MarketStudy, brand_name: str, *, market: str | None = None,
                           channel: str | None = None, field: str | None = None,
                           band: str | None = None, compare: bool = False,
                           breakdown: Breakdown = "market") -> tuple[BrandPosition, BrandLandscape]:
    """Return the complete filtered MR-01 rows plus the same-channel category anchors, before pagination."""
    source = study.market_map
    members = market_members(study)
    require(bool(known(brand_name)) and source.matches == source.authorized == len(members)
            and len({m.sku for m in members}) == len(members)
            and source.weekly_version == study.weekly_edition.version, "市场授权成员或周版不完整")
    require(not (field and band) and (not band or market) and (breakdown == "market" or not (field or band)),
            "只选一个战场，或指定基础市场和价带")
    segments = {s.name: s for s in source.markets}
    if market and market not in segments:
        raise RoutingError("未找到授权市场。")
    full = read_brand_position(study, brand_name, channel=channel)
    totals = {r.channel: _amount(r) for r in full.rows if r.market is None}
    lines, rows = [], []
    seen = set()
    for row in full.rows:
        if market and row.market and row.market != market:
            continue
        key = (row.channel, row.market, row.field, row.band)
        require(key not in seen, "品牌位置键重复")
        seen.add(key)
        scope = market_members(study, MarketSlice(market=row.market, fields=(row.field,) if row.field else ()))
        current = study
        if row.band:
            if not price_basis_available(study, scope, row.channel):
                continue
            current = band_study(study, segments[row.market], row.band, row.channel)
        size = next(s for s in channel_sizes(current, scope) if s.channel == row.channel)
        lines.append(_line(current, scope, size, row, brand_name, totals[row.channel], compare))
        if not market or row.market:
            rows.append(row)
    channels = tuple(_channels(study, brand_name, lines, market, field, band, breakdown))
    data = BrandLandscape(market=market, field=field, band=band, compare=compare, breakdown=breakdown,
                          channels=channels, lines=lines,
                          rows_sha256=canonical_hash([r.model_dump(mode="json") for r in rows]))
    return full.model_copy(update={"rows": tuple(rows)}), data
