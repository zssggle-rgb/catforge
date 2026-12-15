"""First-layer time series. Keep zero, missing and excluded observations distinct."""

from decimal import Decimal, ROUND_HALF_UP
from typing import Literal

from .catalog import Record
from .categories import authorized_weeks
from .retail import Series, monday


def rounded(value, quantum="0.01"):
    return value.quantize(Decimal(quantum), rounding=ROUND_HALF_UP)


def price(p):
    return p.revenue / p.units if p and p.units and p.revenue is not None else None


def _ratio(value, total):
    return value * 100 / total if value is not None and total else None


def _display(value):
    return rounded(value, "0.0001") if value is not None else None


def _delta(a, b):
    return b - a if a is not None and b is not None else None


def adjacent(a, b):
    return (monday(b) - monday(a)).days == 7


class TrendPoint(Record):
    week: str
    units: Decimal | None
    average_cny: Decimal | None
    change_units: Decimal | None
    change_cny: Decimal | None
    evidence_ids: tuple[str, ...]


class Run(Record):
    start: str
    end: str
    weeks: int
    state: str
    event: str | None = None


def runs(values, *, gap=False):
    """A tie ends a streak but remembers the previous leader. Missing data erases it."""
    result = []
    leader = last = None
    for week, value in values:
        if last is not None and not adjacent(last, week):
            leader = last = None
        if value is None:
            leader = last = None
            continue
        names = ("tie", "own", "other") if gap else ("flat", "up", "down")
        state = names[1 if value > 0 else 2 if value < 0 else 0]
        if last and result[-1].state == state:
            row = result[-1]
            result[-1] = row.model_copy(update=dict(end=week, weeks=row.weeks + 1))
        else:
            event = None
            if last and gap:
                event = (
                    "tied"
                    if not value
                    else "overtook"
                    if leader and state != leader
                    else "resumed"
                    if leader
                    else "took_lead"
                )
            elif last:
                event = "turned" if value and result[-1].state != "flat" else "changed"
            result.append(Run(start=week, end=week, weeks=1, state=state, event=event))
        if value:
            leader = state
        last = week
    return tuple(result)


class Trajectory(Record):
    points: tuple[TrendPoint, ...]
    units: tuple[Run, ...]
    prices: tuple[Run, ...]


def trajectory(series: Series, weeks):
    points = {p.week: p for p in series.totals}
    rows = []
    prev = None
    for week in weeks:
        p = points.get(week)
        delta = _delta(price(prev), price(p)) if prev and adjacent(prev.week, week) else None
        rows.append(
            TrendPoint(
                week=week,
                units=p.units if p else None,
                average_cny=p.average_cny if p else None,
                change_units=p.change_units if p else None,
                change_cny=delta,
                evidence_ids=p.evidence_ids if p else (),
            )
        )
        prev = p
    return Trajectory(
        points=rows,
        units=runs((r.week, r.change_units) for r in rows),
        prices=runs((r.week, r.change_cny) for r in rows),
    )


class Component(Record):
    channel: str
    within: Decimal
    mix: Decimal


class Split(Record):
    previous_cny: Decimal
    current_cny: Decimal
    change_cny: Decimal
    within: Decimal | None = None
    mix: Decimal | None = None
    rounding_residual: Decimal | None = None
    components: tuple[Component, ...] = ()


def components(series):
    if len(series.channels) < 2 or len(series.totals) < 2:
        return ()
    old, new = series.totals[-2:]
    if not old.units or not new.units or new.change_units is None:
        return ()
    parts = []
    for channel, rows in series.channels.items():
        if len(rows) < 2:
            return ()
        a, b = rows[-2:]
        if (a.week, b.week) != (old.week, new.week) or price(a) is None or price(b) is None:
            return ()
        share = a.units / old.units
        parts.append(
            Component(
                channel=channel, within=share * (price(b) - price(a)), mix=price(b) * (b.units / new.units - share)
            )
        )
    return tuple(parts)


def _split(before, after, parts):
    if before is None or after is None:
        return None
    delta = rounded(after - before)
    values = dict(previous_cny=rounded(before), current_cny=rounded(after), change_cny=delta)
    if not parts:
        return Split(**values)
    within = rounded(sum(p.within for p in parts))
    mix = rounded(sum(p.mix for p in parts))
    return Split(**values, within=within, mix=mix, rounding_residual=delta - within - mix, components=parts)


class Distribution(Record):
    channel: str
    previous_units: Decimal | None
    units: Decimal | None
    change_units: Decimal | None
    net_contribution_pct: Decimal | None
    previous_share_pct: Decimal | None
    share_pct: Decimal | None
    change_pp: Decimal | None
    evidence_ids: tuple[str, ...]


class ChannelView(Record):
    weeks: tuple[str, ...]
    distribution: tuple[Distribution, ...]
    largest: tuple[str, ...]
    change_units: Decimal | None
    split: Split | None


def channels(series, weeks, expected):
    period = weeks[-2:]
    totals = {r.week: r for r in series.totals}
    prior = len(period) == 2 and adjacent(*period)
    old = totals.get(period[0]) if prior else None
    new = totals.get(period[-1]) if period else None
    complete = set(expected) == series.channels.keys()
    rows = []
    for c in expected:
        by_week = {p.week: p for p in series.channels.get(c, ())}
        a = by_week.get(period[0]) if prior else None
        b = by_week.get(period[-1]) if period else None
        prev, now = a.units if a else None, b.units if b else None
        before = _ratio(prev, old.units) if complete and old and len(expected) > 1 else None
        after = _ratio(now, new.units) if complete and new and len(expected) > 1 else None
        net = new.change_units if complete and new and old and len(expected) > 1 else None
        rows.append(
            Distribution(
                channel=c,
                previous_units=prev,
                units=now,
                change_units=_delta(prev, now),
                net_contribution_pct=_display(_ratio(_delta(prev, now), net)),
                previous_share_pct=_display(before),
                share_pct=_display(after),
                change_pp=_display(_delta(before, after)),
                evidence_ids=tuple(e for p in (a, b) if p for e in p.evidence_ids),
            )
        )
    leaders = ()
    if rows and all(r.share_pct is not None for r in rows):
        largest = max(r.units for r in rows)
        leaders = tuple(r.channel for r in rows if r.units == largest)
    return ChannelView(
        weeks=period,
        distribution=rows,
        largest=leaders,
        change_units=new.change_units if complete and new and old else None,
        split=_split(price(old), price(new), components(series)) if complete else None,
    )


def relative_price(own, other, weeks, expected):
    if len(weeks) < 2 or not adjacent(*weeks[-2:]):
        return None
    if any(
        s.channels.keys() != set(expected) or [r.week for r in s.totals[-2:]] != list(weeks[-2:])
        for s in (own, other)
    ):
        return None
    lhs, rhs = components(own), components(other)
    by_channel = {p.channel: p for p in lhs}
    parts = (
        [
            Component(
                channel=p.channel,
                within=p.within - by_channel[p.channel].within,
                mix=p.mix - by_channel[p.channel].mix,
            )
            for p in rhs
        ]
        if lhs and rhs
        else []
    )
    gaps = [_delta(price(a), price(b)) for a, b in zip(own.totals[-2:], other.totals[-2:])]
    return _split(*gaps, parts)


class MemberShare(Record):
    units: Decimal | None
    share_pct: Decimal | None
    evidence_id: str | None


class SampleWeek(Record):
    channel: str
    week: str
    authorized: int
    reported: int
    sample_units: Decimal | None
    own: MemberShare
    other: MemberShare | None


class Movement(Record):
    units: tuple[Decimal, Decimal]
    share_pct: tuple[Decimal | None, Decimal | None]
    share_change_pp: Decimal | None
    direction: Literal["same", "opposite", "both_flat", "sample_flat", "product_flat"] | None


class Comparable(Record):
    basis: Literal["authorized_reported_both_weeks"] = "authorized_reported_both_weeks"
    channel: str
    weeks: tuple[str, str]
    members: int
    previous_only: int
    current_only: int
    sample_units: tuple[Decimal | None, Decimal | None]
    own: Movement | None
    other: Movement | None


class Sample(Record):
    reported: tuple[SampleWeek, ...]
    comparable: tuple[Comparable, ...]


def _movement(code, common, before, after, totals):
    if code not in common:
        return None
    units = before[code].quantity, after[code].quantity
    shares = [_ratio(v, t) for v, t in zip(units, totals)]
    q, t = units[1] - units[0], totals[1] - totals[0]
    direction = (
        "both_flat"
        if not q and not t
        else "sample_flat"
        if not t
        else "product_flat"
        if not q
        else "same"
        if q * t > 0
        else "opposite"
    )
    return Movement(
        units=units,
        share_pct=tuple(map(_display, shares)),
        share_change_pp=_display(_delta(*shares)),
        direction=direction if all(totals) else None,
    )


def sample_view(snap, weeks, channel, own, other):
    grant = snap.catalog.grant
    groups = authorized_weeks(snap, channel)
    reported, comparable = [], []
    for c in sorted({k for k, w in groups}):
        prev = None
        for week in weeks:
            rows = {i: v for i, v in groups.get((c, week), {}).items() if v.quantity is not None}
            total = sum(r.quantity for r in rows.values()) if rows else None

            def member(sku):
                r = rows.get(sku)
                return MemberShare(
                    units=r.quantity if r else None,
                    evidence_id=r.evidence_id if r else None,
                    share_pct=_display(_ratio(r.quantity, total)) if r else None,
                )

            reported.append(
                SampleWeek(
                    channel=c,
                    week=week,
                    authorized=len(grant.own | grant.competitors),
                    reported=len(rows),
                    sample_units=total,
                    own=member(own),
                    other=member(other) if other else None,
                )
            )
            if prev and adjacent(prev[0], week):
                old = prev[1]
                common = sorted(old.keys() & rows.keys())
                totals = tuple(sum(t[i].quantity for i in common) if common else None for t in (old, rows))
                comparable.append(
                    Comparable(
                        channel=c,
                        weeks=(prev[0], week),
                        members=len(common),
                        previous_only=len(old) - len(common),
                        current_only=len(rows) - len(common),
                        sample_units=totals,
                        own=_movement(own, common, old, rows, totals),
                        other=_movement(other, common, old, rows, totals),
                    )
                )
            prev = week, rows
    return Sample(reported=reported, comparable=comparable)
