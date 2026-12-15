"""Directed board and user-selected comparisons use the same time windows."""

from decimal import Decimal
from typing import Literal

from .catalog import Record
from .performance_metrics import Run, adjacent, price, rounded, runs
from .retail import Series, compare_series, series


class DifferenceWeek(Record):
    week: str
    own_units: Decimal | None
    other_units: Decimal | None
    own_minus_other_units: Decimal | None
    own_average_cny: Decimal | None
    other_average_cny: Decimal | None
    other_minus_own_cny: Decimal | None
    own_minus_other_revenue: Decimal | None
    gaps: tuple[str, ...]
    evidence_ids: tuple[str, ...]


class GapChange(Record):
    before: Decimal
    after: Decimal
    own_change: Decimal
    other_change: Decimal
    net_change: Decimal
    absolute_gap_change: Decimal


class Period(Record):
    channel: str | None
    weeks: tuple[DifferenceWeek, ...]
    leaders: tuple[Run, ...]
    common_units: tuple[str, ...]
    common_revenue: tuple[str, ...]
    comparison_weeks: tuple[str, ...]
    units: GapChange | None
    revenue: GapChange | None


class Rival(Record):
    sku: str
    model: str
    rank: int
    tied: int | None
    channels: tuple[Period, ...]


class BoardResult(Record):
    status: Literal["board_missing", "truncated", "no_visible_match", "available"]
    version: str | None = None
    peers: tuple[Rival, ...] = ()


def _change(a, b, field):
    values = [getattr(p, field) if p else None for p in (*a, *b)]
    if None in values:
        return None
    l0, l1, r0, r1 = values
    before, after = l0 - r0, l1 - r1
    return GapChange(
        before=before,
        after=after,
        own_change=l1 - l0,
        other_change=r1 - r0,
        net_change=after - before,
        absolute_gap_change=abs(after) - abs(before),
    )


def _period(channel, weeks, left, right, differences):
    a, b = ({p.week: p for p in side} for side in (left, right))
    rows = []
    for week in weeks:
        lhs, rhs = a.get(week), b.get(week)
        gap = differences.get((channel, week))
        price_gap = gap.other_minus_own_cny if gap else None
        if channel is None and price(lhs) is not None and price(rhs) is not None:
            price_gap = rounded(price(rhs) - price(lhs))
        gaps = []
        for label, p in (("我品", lhs), ("竞品", rhs)):
            if p is None:
                gaps.append(label + "缺周或渠道")
                continue
            if p.units is None:
                gaps.append(label + "缺量")
            elif not p.units:
                gaps.append(label + "零销量无均价")
            if p.revenue is None:
                gaps.append(label + "缺销额")
        rows.append(
            DifferenceWeek(
                week=week,
                own_units=lhs.units if lhs else None,
                other_units=rhs.units if rhs else None,
                own_minus_other_units=(
                    lhs.units - rhs.units if lhs and rhs and None not in (lhs.units, rhs.units) else None
                ),
                own_average_cny=lhs.average_cny if lhs else None,
                other_average_cny=rhs.average_cny if rhs else None,
                other_minus_own_cny=price_gap,
                own_minus_other_revenue=(
                    lhs.revenue - rhs.revenue if lhs and rhs and None not in (lhs.revenue, rhs.revenue) else None
                ),
                gaps=gaps,
                evidence_ids=tuple(e for p in (lhs, rhs) if p for e in p.evidence_ids),
            )
        )
    period = weeks[-2:] if len(weeks) >= 2 and adjacent(*weeks[-2:]) else ()
    sides = [[d.get(w) for w in period] for d in (a, b)]
    return Period(
        channel=channel,
        weeks=rows,
        comparison_weeks=period,
        common_units=[p.week for p in rows if p.own_minus_other_units is not None],
        common_revenue=[p.week for p in rows if p.own_minus_other_revenue is not None],
        leaders=runs(((point.week, point.own_minus_other_units) for point in rows), gap=True),
        units=_change(*sides, "units") if period else None,
        revenue=_change(*sides, "revenue") if period else None,
    )


def periods(own: Series, other: Series, weeks, expected):
    diffs = {(v.channel, v.week): v for v in compare_series(own, other)}
    return tuple(_period(c, weeks, own.channels.get(c, ()), other.channels.get(c, ()), diffs) for c in expected)


def aggregate_period(own, other, weeks, expected):
    if len(expected) < 2 or own.channels.keys() != other.channels.keys() or set(expected) != own.channels.keys():
        return None
    return _period(None, weeks, own.totals, other.totals, {})


def rivals(snapshot, own, weeks, channel, expected):
    index = snapshot.rankings
    if not index or own.sku not in index.boards:
        return BoardResult(status="board_missing")
    board = index.boards[own.sku]
    partial = board.top_n < 10 and not board.pairs_sha256
    peers = []
    for sku in sorted(snapshot.catalog.grant.competitors):
        direction = index.direction(own.sku, sku, 10)
        if direction.status in ("truncated", "missing_pair"):
            partial = True
        if direction.status != "matched":
            continue
        pair = direction.pair
        other = series(snapshot, sku, channel)
        peers.append(
            Rival(
                sku=sku,
                model=snapshot.catalog.view(sku).model,
                rank=pair.rank,
                tied=pair.tied,
                channels=periods(own, other, weeks, expected),
            )
        )
    return BoardResult(
        status="truncated" if partial else "available" if peers else "no_visible_match",
        version=board.version,
        peers=sorted(peers, key=lambda r: (r.rank, r.sku)),
    )
