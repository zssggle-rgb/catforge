"""MR-02. Keep the original screen, then prioritize observations and account for the same-SKU change."""

from decimal import Decimal, localcontext
from statistics import median
from typing import Literal

from .brand_landscape import PositionLine, select_brand_positions
from .brand_opportunity import (BrandOpportunity, OpportunityRow, OpportunityRules, OpportunityStatus,
                                _assess_positions, _screen)
from .catalog import Digest, Record, Text, canonical_hash, require
from .market_size import MarketStudy


class RevenueBridge(Record):
    market_delta: Decimal | None
    brand_previous: Decimal | None
    brand_current: Decimal | None
    share_previous_pct: Decimal | None
    share_current_pct: Decimal | None
    share_delta_pp: Decimal | None
    brand_delta: Decimal | None
    market_effect: Decimal | None
    share_effect: Decimal | None
    evidence_sha256: Digest | None


class OpportunityEntry(Record):
    row: OpportunityRow
    members_sha256: Digest
    bridge: RevenueBridge
    default_coverage_status: OpportunityStatus
    low_base: bool | None
    cautions: tuple[Text, ...]


class MarketBenchmark(Record):
    market: Text
    observed: Decimal | None
    fixed_previous: Decimal | None
    evidence_sha256: Digest


class ReviewChannel(Record):
    channel: Text
    benchmarks: tuple[MarketBenchmark, ...]
    capacity_floor: Decimal | None
    previous_median: Decimal | None
    candidates: tuple[int, ...]
    strong_slow: tuple[int, ...]
    incomplete: tuple[int, ...]
    losing_share: tuple[int, ...]
    selected: tuple[int, ...]
    added: tuple[int, ...]
    removed: tuple[int, ...]
    footprint: int | None
    access: Literal["unverified"] = "unverified"


class OpportunityReview(Record):
    method_version: Literal["1.0"] = "1.0"
    market: Text | None
    reference_coverage_pct: Decimal
    channels: tuple[ReviewChannel, ...]
    entries: tuple[OpportunityEntry, ...]
    rows_sha256: Digest


def _delta(now, before):
    return now - before if now is not None and before is not None else None


def decompose_brand_change(line: PositionLine) -> RevenueBridge:
    """Only the MR-01 fixed cohort is comparable. Never substitute the observed category share."""
    g = line.row.market_growth
    change = line.change
    before = change.previous.brand if change else None
    after = change.current.brand if change else None
    m0, m1 = g.previous_revenue, g.current_revenue
    b0, b1 = before and before.revenue, after and after.revenue
    s0, s1 = before and before.revenue_share_pct, after and after.revenue_share_pct
    if change:
        require((change.matched_skus, change.previous.market_revenue, change.current.market_revenue)
                == (g.matched_skus, m0, m1), "同款成员或两期市场分母不符")
    delta = _delta(b1, b0)
    scale = mix = None
    if m0 and m1 and delta is not None:
        # Evaluate (M1−M0)×B0/M0 once. Its complement is M1×(s1−s0).
        # Keep guard digits for recurring divisions so both effects reconcile even on a tiny net change.
        with localcontext() as context:
            context.prec = 64
            scale = (m1 - m0) * b0 / m0
            context.prec += 32
            mix = delta - scale
            require(scale + mix == delta, "品牌销额差与市场、份额贡献无法对账")
    return RevenueBridge(market_delta=_delta(m1, m0), brand_previous=b0, brand_current=b1,
                         share_previous_pct=s0, share_current_pct=s1, share_delta_pp=_delta(s1, s0),
                         brand_delta=delta, market_effect=scale, share_effect=mix,
                         evidence_sha256=change.evidence_sha256 if change else None)


def _entry(row, line, previous_median, reference, weeks):
    bridge = decompose_brand_change(line)
    base = row.position.market_growth.previous_revenue
    low = base < previous_median if base is not None and previous_median is not None else None
    original = _screen(row.position, row.capacity_floor_cny, weeks, reference)
    notes = []
    if row.status == "growth_candidate" and original.status != row.status:
        notes.append("仅放宽覆盖门槛后入选")
    if low:
        notes.append("低基数待核")
    if bridge.share_delta_pp is None:
        notes.append("同款品牌销额或市场分母不足，不能分解")
    return OpportunityEntry(row=row, members_sha256=line.members_sha256, bridge=bridge,
                            default_coverage_status=original.status, low_base=low, cautions=notes)


def _capacity(entry):
    return entry.row.position.denominator.revenue


def _key(entry):
    p = entry.row.position
    return p.market, p.field or ""


def _priority(entry):
    return (bool(entry.cautions), -(entry.bridge.market_delta or 0), -(_capacity(entry) or 0), _key(entry))


def _size(entry):
    return (_capacity(entry) is None, -(_capacity(entry) or 0), _key(entry))


def _median(values):
    known = [value for value in values if value is not None]
    return median(known) if known else None


def _prioritize(entries, channel, benchmarks, floor, prior, footprints):
    def order(key, predicate):
        return sorted((i for i, e in enumerate(entries) if e.row.position.channel == channel and predicate(e)),
                      key=lambda i: key(entries[i]))

    growth = order(_priority, lambda e: e.row.status == "growth_candidate")
    slow = order(_size, lambda e: e.row.status == "strong_low_growth")
    gaps = order(_size, lambda e: e.row.status == "unknown")
    losses = order(_priority, lambda e: (e.bridge.market_delta or 0) > 0 and (e.bridge.share_delta_pp or 0) < 0)
    added = [i for i in growth if entries[i].default_coverage_status != "growth_candidate"]
    removed = [i for i in gaps if entries[i].default_coverage_status == "growth_candidate"]
    # One representative per identical roster. Keep the base market over a duplicate field.
    picks = []
    seen = set()
    for group in (growth, losses, slow, gaps):
        if group:
            i = group[0]
            if entries[i].members_sha256 not in seen:
                picks.append(i)
                seen.add(entries[i].members_sha256)
    if not picks:
        picks = order(_size, lambda e: True)[:1]
    footprint = next((i for i, item in enumerate(footprints) if item.observed_capacity.channel == channel), None)
    require(bool(growth) == (footprint is not None), "候选与渠道并集不一致")
    if footprint is not None:
        require(footprints[footprint].market_rows == len(growth), "候选范围数与并集不符")
    return ReviewChannel(channel=channel, benchmarks=benchmarks, capacity_floor=floor, previous_median=prior,
                         candidates=growth, strong_slow=slow, incomplete=gaps, losing_share=losses,
                         added=added, removed=removed, selected=picks, footprint=footprint)


def prioritize_opportunities(study: MarketStudy, brand: str, rules: OpportunityRules, *,
                             market: str | None = None, channel: str | None = None
                             ) -> tuple[BrandOpportunity, OpportunityReview]:
    """Keep all bases for each median, including when the request names just one market."""
    require(bool(study.channels), "缺可核验的成交渠道")
    position, table = select_brand_positions(study, brand, channel=channel, compare=True)
    result = _assess_positions(study, position, rules, market)
    reference = rules.model_copy(update={"min_matched_pct": OpportunityRules().min_matched_pct})
    by_key = {(x.row.channel, x.row.market, x.row.field): x for x in table.lines if x.row.market and not x.row.band}
    benchmarks, floors, priors = {}, {}, {}
    for group in table.channels:
        name = group.channel
        values = tuple(MarketBenchmark(market=p.market, observed=p.denominator.revenue,
                                       fixed_previous=p.market_growth.previous_revenue,
                                       evidence_sha256=p.weekly_evidence_sha256)
                       for p in position.rows if p.channel == name and p.market and not p.field and not p.band)
        benchmarks[name] = values
        floors[name] = rules.min_market_revenue or _median(v.observed for v in values)
        priors[name] = _median(v.fixed_previous for v in values)
    entries = []
    for row in result.rows:
        p = row.position
        line = by_key[p.channel, p.market, p.field]
        require(p == line.row and row.capacity_floor_cny == floors[p.channel], "观察范围或规模基准不符")
        entries.append(_entry(row, line, priors[p.channel], reference, len(study.windows.current)))
    groups = [_prioritize(entries, name, values, floors[name], priors[name], result.footprints)
              for name, values in benchmarks.items()]
    review = OpportunityReview(market=market, reference_coverage_pct=reference.min_matched_pct, channels=groups,
                               entries=entries, rows_sha256=canonical_hash([r.model_dump(mode="json") for r in result.rows]))
    return result, review
