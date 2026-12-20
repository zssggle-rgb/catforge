"""MR-05 two-window positions. Keep observable, rankable and fixed populations distinct."""

from decimal import Decimal
from typing import Literal

from .business_performance import Period
from .catalog import Digest, Record, canonical_hash, require
from .market import MarketMember
from .market_size import ChannelSize, MarketStudy, compare_components, share
from .retail import monday

Metric = Literal["units", "revenue"]


class PositionPoint(Record):
    observed_share_pct: Decimal | None
    observed_rank: int | None
    ranked_skus: int
    ranked_sha256: Digest
    fixed_share_pct: Decimal | None
    fixed_rank: int | None
    fixed_sha256: Digest
    evidence_sha256: Digest


class PositionMetric(Record):
    previous: PositionPoint | None
    current: PositionPoint
    entered: int | None
    exited: int | None
    product_change: Decimal | None
    observed_pp: Decimal | None
    fixed_pp: Decimal | None
    rank_gain: int | None
    conflicts: tuple[Literal["sales_share", "rank_share", "coverage_share"], ...]


class PositionComparison(Record):
    method_version: Literal["1.0"] = "1.0"
    status: Literal["comparable", "no_previous", "incomplete", "no_peers"]
    units: PositionMetric
    revenue: PositionMetric
    opposite_metrics: bool


def _delta(now, prior):
    return None if now is None or prior is None else now - prior


def opposite(a, b):
    return a is not None and b is not None and a * b < 0


def _point(rows, fixed, sku, name, weeks, period, metric, size):
    values = {key: getattr(row.observed, metric) for key, row in rows.items()
              if getattr(row, metric + "_cells") == weeks}
    value = getattr(period, metric)
    reported = period.reported_volume_weeks if metric == "units" else period.reported_revenue_weeks
    require(value == values.get(sku) and reported == getattr(rows[sku], metric + "_cells"),
            "本款周成交与市场位置分子不一致")

    def rank(pool):
        return 1 + sum(values[key] > value for key in pool) if sku in pool else None

    denominator = getattr(getattr(size, name), metric)
    same = getattr(size.growth, name + "_" + metric)
    evidence = [(key, row.evidence_sha256, str(getattr(row.observed, metric)), getattr(row, metric + "_cells"))
                for key, row in sorted(rows.items())]
    point = PositionPoint(
        observed_share_pct=share(value, denominator), observed_rank=rank(values),
        ranked_skus=len(values), ranked_sha256=canonical_hash(sorted(values)),
        fixed_share_pct=share(value, same) if sku in fixed else None,
        fixed_rank=rank(fixed) if len(fixed) > 1 else None, fixed_sha256=canonical_hash(sorted(fixed)),
        evidence_sha256=canonical_hash([size.channel, name, metric, sku, period.evidence_ids,
                                        evidence]))
    return point, set(values)


def _metric(current, previous, fixed, sku, retail, prior, metric, size):
    now, after = _point(current, fixed, sku, "current", retail.expected_weeks, retail, metric, size)
    if not prior:
        return PositionMetric(current=now, previous=None, entered=None, exited=None, product_change=None,
                              observed_pp=None, fixed_pp=None, rank_gain=None, conflicts=())
    old, before = _point(previous, fixed, sku, "previous", prior.expected_weeks, prior, metric, size)
    change = _delta(getattr(retail, metric), getattr(prior, metric))
    observed = _delta(now.observed_share_pct, old.observed_share_pct)
    points = _delta(now.fixed_share_pct, old.fixed_share_pct) if len(fixed) > 1 else None
    gain = _delta(old.fixed_rank, now.fixed_rank) if points is not None else None
    conflicts = tuple(name for name, value in (("sales_share", change), ("rank_share", gain),
                                                ("coverage_share", observed)) if opposite(value, points))
    return PositionMetric(current=now, previous=old, entered=len(after - before), exited=len(before - after),
                          product_change=change, observed_pp=observed, fixed_pp=points, rank_gain=gain,
                          conflicts=conflicts)


def compare_place(study: MarketStudy, members: tuple[MarketMember, ...], size: ChannelSize, sku: str,
                  retail: Period, prior: Period | None) -> PositionComparison:
    """Use MR-04's checked two-period ledger before paging, scoped to one place and channel."""
    rows = compare_components(study, members, size, "sku")
    current = {r.key: r.current for r in rows}
    previous = {r.key: r.previous for r in rows if r.previous is not None}
    fixed = {k for k, r in current.items() if r.fixed.members}
    require(sku in current and bool(previous) == bool(prior) and len(fixed) == size.growth.matched_skus
            and fixed == {k for k, r in previous.items() if r.fixed.members}, "本款归属或两期同款名单不符")
    for window, period in ((study.windows.current, retail), (study.windows.previous, prior)):
        if not window:
            continue
        cells = [r for r in study.observations if r.channel == size.channel and r.sku == sku and r.week in window]
        keys = tuple(r.evidence_id for r in sorted(cells, key=lambda r: monday(r.week)))
        require(period.expected_weeks == len(window) and monday(period.first_week) == monday(window[0])
                and monday(period.last_week) == monday(window[-1]) and period.evidence_ids == keys,
                "本款周窗或成交证据不一致")
    status = ("no_previous" if not prior else "incomplete" if sku not in fixed else
              "no_peers" if len(fixed) == 1 else "comparable")
    units = _metric(current, previous, fixed, sku, retail, prior, "units", size)
    revenue = _metric(current, previous, fixed, sku, retail, prior, "revenue", size)
    return PositionComparison(status=status, units=units, revenue=revenue,
                              opposite_metrics=opposite(units.fixed_pp, revenue.fixed_pp))
