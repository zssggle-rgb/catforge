"""MR-04 denominators from authorized market membership and verified weekly retail."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from itertools import combinations
from typing import Literal

from pydantic import Field, model_validator

from .catalog import Record, Text, Weekly, canonical_hash, known, require
from .categories import RoutingError
from .market import MarketMap, MarketMember, Segment, available, read_market_map
from .release import Snapshot
from .retail import WeeklyEdition, monday, price_band

Dimension = Literal["market", "brand", "sku", "price_band"]
Operation = Literal["intersection", "union", "left_only", "right_only"]
Coverage = Literal["all", "base_only", "unassigned", "conflict"]


class SizingFilter(Record):
    week: Text | None = Field(None, description="本期末周，默认周表最新周")
    weeks: int = Field(1, ge=1, le=13, strict=True)
    compare_week: Text | None = Field(None, description="对比期末周，默认紧邻本期且等长")


class MarketSlice(Record):
    market: Text | None = None
    fields: tuple[Text, ...] = Field((), max_length=2)
    operation: Operation = "intersection"
    coverage: Coverage = "all"

    @model_validator(mode="after")
    def coherent(self):
        require(not self.fields or (self.market and self.coverage == "all"
                                    and len(set(self.fields)) == len(self.fields)), "请指定同一市场的不同战场")
        require(self.operation == "intersection" or len(self.fields) == 2, "集合比较需要两个战场")
        require(self.coverage not in ("unassigned", "conflict") or not self.market, "待核机型没有确定市场")
        return self


class Windows(Record):
    current: tuple[Text, ...]
    previous: tuple[Text, ...]


class Totals(Record):
    expected_cells: int | None
    observed_cells: int
    units_cells: int
    revenue_cells: int
    observed_skus: int
    units: Decimal | None
    revenue: Decimal | None


class Growth(Record):
    matched_skus: int
    previous_units: Decimal | None
    current_units: Decimal | None
    units_pct: Decimal | None
    previous_revenue: Decimal | None
    current_revenue: Decimal | None
    revenue_pct: Decimal | None


class Component(Record):
    key: Text | None
    label: Text
    members: int
    observed_cells: int
    units: Decimal | None
    revenue: Decimal | None
    units_share_pct: Decimal | None
    revenue_share_pct: Decimal | None


class ChannelSize(Record):
    channel: Text
    current: Totals
    previous: Totals
    growth: Growth
    evidence_sha256: Text
    evidence_examples: tuple[Text, ...]


class CoverageCounts(Record):
    members: int
    with_fields: int
    base_only: int
    unassigned: int
    conflicts: int
    supplement: int
    memberships: int
    with_multiple_fields: int


class MarketStudy(Record):
    question_id: Literal["MR-04"] = "MR-04"
    method_version: Literal["1.0"] = "1.0"
    market_map: MarketMap
    weekly_edition: WeeklyEdition
    windows: Windows
    channels: tuple[Text, ...]
    observations: tuple[Weekly, ...]


def sizing_available(snapshot: Snapshot) -> bool:
    return bool(snapshot.weekly_edition and available(snapshot))


def week_windows(edition: WeeklyEdition, selection: SizingFilter) -> Windows:
    labels = {monday(label): label for label in edition.weeks}
    end = monday(selection.week) if selection.week else max(labels)
    prior_end = monday(selection.compare_week) if selection.compare_week else end - timedelta(weeks=selection.weeks)

    def window(last):
        days = [last - timedelta(weeks=i) for i in reversed(range(selection.weeks))]
        return tuple(labels[day] for day in days) if all(day in labels for day in days) else ()

    current, previous = window(end), window(prior_end)
    require(current and (previous or not selection.compare_week), "周表未覆盖指定完整窗口")
    require(prior_end <= end - timedelta(weeks=selection.weeks), "本期和对比期需等长且不重叠")
    return Windows(current=current, previous=previous)


def read_market_study(snapshot: Snapshot, selection: SizingFilter = SizingFilter(), *,
                      version: str | None = None) -> MarketStudy:
    if not sizing_available(snapshot):
        raise RoutingError("市场容量需要已授权市场图和正式周成交。")
    market_map = read_market_map(snapshot, version=version)
    edition = snapshot.weekly_edition
    windows = week_windows(edition, selection)
    weeks = set(windows.current + windows.previous)
    observed = [row for m in market_map.members for row in snapshot.catalog.retail.get(m.sku, ())]
    channels = {row.channel for row in observed}
    if snapshot.market_bands:
        channels.update(snapshot.market_bands.channels)
    rows = sorted((row for row in observed if row.week in weeks), key=lambda r: (r.channel, r.sku, r.week))
    require(len({(row.channel, row.sku, row.week) for row in rows}) == len(rows), "周成交重复")
    return MarketStudy(market_map=market_map, weekly_edition=edition, windows=windows,
                       channels=tuple(sorted(channels)), observations=rows)


def market_members(study: MarketStudy, selection: MarketSlice = MarketSlice()) -> tuple[MarketMember, ...]:
    members = study.market_map.members
    if selection.market:
        market = next((m for m in study.market_map.markets if m.name == selection.market), None)
        if not market or not set(selection.fields) <= {f.code for f in market.fields}:
            raise RoutingError("未找到授权市场或战场，请先查询市场地图。")
        members = tuple(member for member in members if member.market == selection.market)
    if selection.coverage == "base_only":
        return tuple(member for member in members if member.market and not member.fields)
    if selection.coverage != "all":
        return tuple(member for member in members if member.source == selection.coverage)
    if not selection.fields:
        return members

    def matches(member):
        codes = {field.code for field in member.fields}
        left = selection.fields[0] in codes
        if len(selection.fields) == 1:
            return left
        right = selection.fields[1] in codes
        return {"intersection": left and right, "union": left or right,
                "left_only": left and not right, "right_only": right and not left}[selection.operation]

    return tuple(member for member in members if matches(member))


def coverage_counts(members: tuple[MarketMember, ...]) -> CoverageCounts:
    return CoverageCounts(members=len(members), with_fields=sum(bool(m.fields) for m in members),
                          base_only=sum(bool(m.market and not m.fields) for m in members),
                          unassigned=sum(m.source == "unassigned" for m in members),
                          conflicts=sum(m.source == "conflict" for m in members),
                          supplement=sum(m.source == "supplement" for m in members),
                          memberships=sum(len(m.fields) for m in members),
                          with_multiple_fields=sum(len(m.fields) > 1 for m in members))


def battlefield_intersections(members: tuple[MarketMember, ...]) -> dict[tuple[str, str], int]:
    pairs = defaultdict(int)
    for member in members:
        for pair in combinations(sorted(f.code for f in member.fields), 2):
            pairs[pair] += 1
    return dict(sorted(pairs.items()))


def _sum(values) -> Decimal | None:
    present = [value for value in values if value is not None]
    return sum(present, Decimal(0)) if present else None


def share(part: Decimal | None, total: Decimal | None) -> Decimal | None:
    return part * 100 / total if part is not None and total else None


def _change(current: Decimal | None, previous: Decimal | None) -> Decimal | None:
    return share(current - previous, previous) if current is not None and previous is not None else None


def observed_totals(rows: list[Weekly], expected: int) -> Totals:
    return Totals(expected_cells=expected, observed_cells=len(rows),
                  units_cells=sum(r.quantity is not None for r in rows),
                  revenue_cells=sum(r.amount is not None for r in rows), observed_skus=len({r.sku for r in rows}),
                  units=_sum(r.quantity for r in rows), revenue=_sum(r.amount for r in rows))


def comparable_skus(current: list[Weekly], previous: list[Weekly], windows: Windows) -> set[str]:
    def complete(rows):
        by_sku = defaultdict(list)
        for row in rows:
            if row.quantity is not None and row.amount is not None:
                by_sku[row.sku].append(row)
        return {sku for sku, cells in by_sku.items() if len(cells) == len(windows.current)}

    return complete(current) & complete(previous)


def _growth(current: list[Weekly], previous: list[Weekly], windows: Windows) -> Growth:
    matched = comparable_skus(current, previous, windows)
    now = observed_totals([r for r in current if r.sku in matched], len(matched) * len(windows.current))
    prior = observed_totals([r for r in previous if r.sku in matched], now.expected_cells)
    return Growth(matched_skus=len(matched), previous_units=prior.units, current_units=now.units,
                  units_pct=_change(now.units, prior.units), previous_revenue=prior.revenue,
                  current_revenue=now.revenue, revenue_pct=_change(now.revenue, prior.revenue))


def channel_sizes(study: MarketStudy, members: tuple[MarketMember, ...]) -> tuple[ChannelSize, ...]:
    skus = {member.sku for member in members}
    current_weeks = set(study.windows.current)
    rows = defaultdict(list)
    for row in study.observations:
        if row.sku in skus:
            rows[row.channel].append(row)
    results = []
    for channel in study.channels:
        current, previous = [], []
        for row in rows[channel]:
            (current if row.week in current_weeks else previous).append(row)
        ids = [row.evidence_id for row in rows[channel]]
        results.append(ChannelSize(channel=channel,
                                   current=observed_totals(current, len(skus) * len(current_weeks)),
                                   previous=observed_totals(previous, len(skus) * len(study.windows.previous)),
                                   growth=_growth(current, previous, study.windows),
                                   evidence_sha256=canonical_hash(ids), evidence_examples=tuple(ids[:3])))
    return tuple(results)


def _price_band(row: Weekly, segment: Segment | None) -> str | None:
    if segment and segment.cuts_cny and segment.labels:
        return price_band(row, segment.cuts_cny, segment.labels)
    return None


def band_study(study: MarketStudy, segment: Segment, band: str, channel: str) -> MarketStudy:
    """Keep only paid observations assigned to this fixed, published band."""
    require(channel in study.market_map.channels and band in (segment.labels or ()), "未发布所选渠道价带")
    members = {member.sku for member in study.market_map.members if member.market == segment.name}
    rows = tuple(row for row in study.observations if row.channel == channel and row.sku in members
                 and _price_band(row, segment) == band)
    return study.model_copy(update={"observations": rows, "channels": (channel,)})


def composition(study: MarketStudy, members: tuple[MarketMember, ...], channel: ChannelSize,
                dimension: Dimension) -> tuple[Component, ...]:
    catalog = {member.sku: member for member in members}
    segments = {segment.name: segment for segment in study.market_map.markets}
    weeks = set(study.windows.current)

    def key(member, row=None):
        if dimension == "price_band":
            band = _price_band(row, segments.get(member.market)) if row and channel.channel in study.market_map.channels else None
            label = f"{member.market} · {band}"
            return (label, label) if band else (None, "未分档")
        if dimension == "sku":
            return member.sku, member.model
        if dimension == "brand":
            brand = known(member.brand)
            return brand, brand or "品牌未知"
        return (member.market, member.market) if member.market else (None, "归属冲突" if member.source == "conflict" else "未归属")

    groups = defaultdict(list)
    group_skus = defaultdict(set)
    if dimension != "price_band":
        for member in members:
            group_skus[key(member)].add(member.sku)
    priced_skus = set()
    for row in study.observations:
        if row.channel == channel.channel and row.week in weeks and row.sku in catalog:
            group = key(catalog[row.sku], row)
            groups[group].append(row)
            group_skus[group].add(row.sku)
            priced_skus.add(row.sku)
    if dimension == "price_band":
        missing = catalog.keys() - priced_skus
        if missing:
            group_skus[(None, "未分档")].update(missing)

    results = []
    for (identity, label), skus in group_skus.items():
        rows = groups[(identity, label)]
        units, revenue = _sum(row.quantity for row in rows), _sum(row.amount for row in rows)
        results.append(Component(key=identity, label=label, members=len(skus), observed_cells=len(rows),
                                 units=units, revenue=revenue, units_share_pct=share(units, channel.current.units),
                                 revenue_share_pct=share(revenue, channel.current.revenue)))
    return tuple(sorted(results, key=lambda r: (r.revenue is None, -(r.revenue or 0), r.label, r.key or "")))
