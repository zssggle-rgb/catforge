"""MR-02 screening from the MR-01 positions and the MR-04 coverage."""

from decimal import Decimal
from statistics import median
from typing import Literal

from pydantic import Field, model_validator

from .brand_position import BrandPosition, BrandRow, read_brand_position
from .catalog import Record, Text, require
from .market_size import ChannelSize, MarketSlice, MarketStudy, channel_sizes, market_members, share

OpportunityStatus = Literal["growth_candidate", "strong_low_growth", "other", "unknown"]
PRIORITY: tuple[OpportunityStatus, ...] = ("growth_candidate", "strong_low_growth", "unknown", "other")


class OpportunityRules(Record):
    min_market_revenue: Decimal | None = Field(None, gt=0)
    fast_growth_pct: Decimal = Field(Decimal(0), ge=0)
    slow_growth_pct: Decimal = Field(Decimal(0), ge=-100)
    min_matched_pct: Decimal = Field(Decimal(80), gt=0, le=100)

    @model_validator(mode="after")
    def distinct_thresholds(self):
        require(self.slow_growth_pct <= self.fast_growth_pct, "低增长阈值不得高于高增长阈值")
        return self


class OpportunityRow(Record):
    position: BrandRow
    capacity_floor_cny: Decimal | None
    comparable_members_pct: Decimal | None
    status: OpportunityStatus
    missing: tuple[Text, ...]


class CandidateFootprint(Record):
    market_rows: int
    members: int
    observed_capacity: ChannelSize


class BrandOpportunity(Record):
    question_id: Literal["MR-02"] = "MR-02"
    method_version: Literal["1.0"] = "1.0"
    rules: OpportunityRules
    brand_position: BrandPosition
    rows: tuple[OpportunityRow, ...]
    footprints: tuple[CandidateFootprint, ...]


def _screen(position: BrandRow, floor: Decimal | None, horizon: int, rules: OpportunityRules) -> OpportunityRow:
    capacity = position.denominator.revenue
    growth = position.market_growth
    expected = position.denominator.expected_cells
    coverage = share(Decimal(growth.matched_skus * horizon), Decimal(expected)) if growth and expected else None
    gap = position.revenue_share_gap_pp
    missing = []
    if capacity is None or floor is None:
        missing.append("市场销额或规模基准缺失")
    rate = growth.revenue_pct if growth else None
    if rate is None:
        missing.append("同成员销额增速未知")
    if gap is None:
        missing.append("品牌份额或品类基线未知")
    if coverage is None or coverage < rules.min_matched_pct:
        missing.append("两期可比成员覆盖不足")
    status: OpportunityStatus = "unknown"
    if not missing:
        if capacity >= floor and rate > rules.fast_growth_pct and gap < 0:
            status = "growth_candidate"
        elif gap > 0 and rate <= rules.slow_growth_pct:
            status = "strong_low_growth"
        else:
            status = "other"
    return OpportunityRow(position=position, capacity_floor_cny=floor, comparable_members_pct=coverage,
                          status=status, missing=missing)


def read_brand_opportunity(study: MarketStudy, brand: str, rules: OpportunityRules = OpportunityRules(), *,
                           market: str | None = None, channel: str | None = None) -> BrandOpportunity:
    position = read_brand_position(study, brand, channel=channel)
    return _assess_positions(study, position, rules, market)


def _assess_positions(study: MarketStudy, position: BrandPosition, rules: OpportunityRules,
                      market: str | None) -> BrandOpportunity:
    """Screen the complete same-channel table before filtering to the requested market."""
    market_rows = [line for line in position.rows if line.market and not line.band]
    if market:
        market_members(study, MarketSlice(market=market))
    capacities = {}
    for name in study.channels:
        values = [line.denominator.revenue for line in market_rows if line.channel == name and not line.field
                  and line.denominator.revenue is not None]
        capacities[name] = rules.min_market_revenue or (median(values) if values else None)
    assessed = [_screen(line, capacities[line.channel], len(study.windows.current), rules)
                for line in market_rows if not market or line.market == market]
    rows = tuple(sorted(assessed, key=lambda row: (PRIORITY.index(row.status),
                                                  -(row.position.denominator.revenue or 0))))

    footprints = []
    candidate = [row.position for row in rows if row.status == "growth_candidate"]
    for name in study.channels:
        group = [p for p in candidate if p.channel == name]
        if not group:
            continue
        nodes = {m.sku: m for p in group for m in market_members(
            study, MarketSlice(market=p.market, fields=(p.field,) if p.field else ()))}
        members = tuple(nodes[k] for k in sorted(nodes))
        size = next(s for s in channel_sizes(study, members) if s.channel == name)
        footprints.append(CandidateFootprint(market_rows=len(group), members=len(members), observed_capacity=size))
    # Keep only the category baselines alongside the screened rows. The full MR-01 map is independently reusable.
    position = position.model_copy(update={"rows": tuple(line for line in position.rows if not line.market)})
    return BrandOpportunity(rules=rules, brand_position=position, rows=rows, footprints=footprints)
