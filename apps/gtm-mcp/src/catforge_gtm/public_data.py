"""Whitelisted chart columns per tool. No raw graph objects or extensible metadata."""
from decimal import Decimal
from typing import Literal

from .catalog import Record, Text
from .categories import CategoryInfo, ChannelWeek
from .competition_graph import Projection
from .public_contract import Subject
from .public_monitor import Cell
from .sku_competition import Study as SkuStudy


class MonitoredRow(Subject):
    channel: Text
    in_pool: bool | None
    last_week: Cell


class History(Record):
    sku: Text
    channel: Text
    rows: tuple[Cell, ...]


class MonitorData(Record):
    categories: tuple[CategoryInfo, ...] | None = None
    category: CategoryInfo | None = None
    matches: int | None = None
    next_offset: int | None = None
    products: tuple[MonitoredRow, ...] | None = None
    series: tuple[History, ...] | None = None
    observations: tuple[ChannelWeek, ...] | None = None
    basis: Literal["authorized_reported_only"] | None = None


class Ranking(Record):
    sku: Text
    own_rank: int | None
    competitor_rank: int | None
    own_status: Text
    competitor_status: Text


class Link(Record):
    sku: Text
    basis: Text
    own_to_competitor: bool
    competitor_to_own: bool


class Relations(Record):
    rankings: tuple[Ranking, ...]
    choices: tuple[Link, ...]
    own_count: int | None = None
    covered_own: int | None = None
    distinct_hits: int | None = None
    own_to_competitor: int | None = None
    competitor_to_own: int | None = None
    mutual: int | None = None
    by_type: dict[str, int] | None = None
    missing_own_boards: int | None = None


class Difference(Record):
    week: Text
    channel: Text
    own_minus_other_units: Decimal | None
    other_minus_own_cny: Decimal | None
    own_growth_rate: Decimal | None
    other_growth_rate: Decimal | None


Path = tuple[Decimal | None, Decimal | None, Decimal | None]


class Signal(Record):
    sku: Text
    channel: Text
    state: Literal["triggered", "not_triggered", "insufficient_data"]
    comparisons: tuple[Difference, ...]
    reason: Literal["missing_weeks", "undefined_price"] | None = None
    basis: Literal["fixed_8w"] | None = None
    members: int | None = None
    own_units: Decimal | None = None
    competitor_units: Decimal | None = None
    average_gap_cny: Path | None = None
    own_unit_share_pct: Path | None = None
    competitor_unit_share_pct: Path | None = None


class CompetitionData(Record):
    competition_profile: Projection | None = None
    sku_report: SkuStudy | None = None
    related_own: tuple[Subject, ...] | None = None
    related_own_count: int | None = None
    related_competitors: tuple[Subject, ...] | None = None
    related_competitors_count: int | None = None
    relations: Relations | None = None
    signals: tuple[Signal, ...] | None = None


class Observation(Record):
    week: Text
    units: Decimal | None
    revenue: Decimal | None
    average_cny: Decimal | None
    missing_channels: tuple[Text, ...]
    change_units: Decimal | None
    growth_rate: Decimal | None


class Overview(Record):
    sku: Text
    channels: dict[str, tuple[Observation, ...]]


class Movement(Record):
    units: tuple[Decimal | None, Decimal | None]
    change_pct: Decimal | None
    revenue_cny: tuple[Decimal | None, Decimal | None]
    average_cny: tuple[Decimal | None, Decimal | None]


class BusinessChannel(Movement):
    channel: Text
    latest: Movement
    long_term: Movement
    sibling: Movement | None = None
    members: int | None = None
    market: Text | None = None
    signal: Text | None = None
    unit_share_pct: Path | None = None
    revenue_share_pct: Path | None = None
    market_component_units: Decimal | None = None
    relative_component_units: Decimal | None = None
    market_component_cny: Decimal | None = None
    relative_component_cny: Decimal | None = None


class SingleData(Record):
    competition_profile: Projection | None = None
    products: tuple[Overview, ...] | None = None
    priority_channel: Text | None = None
    basis: Literal["fixed_8w"] | None = None
    share_order: tuple[Text, ...] | None = None
    long_previous: tuple[Text, Text] | None = None
    long_current: tuple[Text, Text] | None = None
    channels: tuple[BusinessChannel, ...] | None = None


class Gap(Record):
    previous: Decimal | None
    current: Decimal | None
    last_week: Decimal | None


class PairChannel(Record):
    channel: Text
    average_gap_cny: Gap
    own_units: Path
    competitor_units: Path
    own_average_cny: Path
    competitor_average_cny: Path


class Share(Record):
    channel: Text
    basis: Literal["current_observed", "fixed_8w"]
    members: int
    own_pct: Decimal | None
    competitor_pct: Decimal | None


class PairData(Record):
    products: tuple[Overview, ...] | None = None
    shared_topics: int | None = None
    comparable_channels: tuple[Text, ...] | None = None
    topics: tuple[tuple[Text, Text, Text, Text], ...] | None = None
    channels: tuple[PairChannel, ...] | None = None
    average_gap_cny: Gap | None = None
    share_scope: tuple[Share, ...] | None = None
