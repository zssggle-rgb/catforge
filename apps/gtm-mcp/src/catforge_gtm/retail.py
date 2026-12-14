"""Channel-week observations, never interpolated or joined to monitored offers."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from pydantic import Field

from .catalog import Record, Text, Weekly, require


def monday(week: str) -> date:
    match = re.fullmatch(r"(?:20)?([0-9]{2})W([0-9]{2})", week)
    require(match, "周次应为 YYWww")
    return date.fromisocalendar(2000 + int(match[1]), int(match[2]), 1)


def mean(quantity, amount):
    if not quantity or amount is None:
        return None
    return (amount / quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


class Point(Record):
    week: Text
    units: Decimal | None
    revenue: Decimal | None
    average_cny: Decimal | None
    evidence_ids: tuple[Text, ...] = Field(min_length=1)
    missing_channels: tuple[Text, ...] = ()
    change_units: Decimal | None = None


class Series(Record):
    sku: Text
    observations: tuple[Weekly, ...]
    totals: tuple[Point, ...]
    channels: dict[Text, tuple[Point, ...]]


class Difference(Record):
    week: Text
    channel: Text
    own_minus_other_units: Decimal | None
    other_minus_own_cny: Decimal | None
    evidence_ids: tuple[Text, Text]


def _points(rows, expected):
    grouped = {}
    for row in rows:
        grouped.setdefault(monday(row.week), []).append(row)
    previous = None
    result = []
    for day, group in sorted(grouped.items()):
        missing = sorted(expected - {r.channel for r in group})
        qty = None if missing or any(r.quantity is None for r in group) else sum(r.quantity for r in group)
        amt = None if missing or any(r.amount is None for r in group) else sum(r.amount for r in group)
        change = None
        if (previous and (day - previous).days == 7 and qty is not None and result[-1].units is not None):
            change = qty - result[-1].units
        result.append(Point(week=group[0].week, units=qty, revenue=amt, average_cny=mean(qty, amt),
                            evidence_ids=[r.evidence_id for r in group], missing_channels=missing, change_units=change))
        previous = day
    return tuple(result)


def series(snapshot, sku, channel=None):
    require(snapshot.catalog.grant.evidence, "未授权周表资料")
    snapshot.catalog.view(sku)
    rows = [r for r in snapshot.catalog.retail.get(sku, ()) if channel is None or r.channel == channel]
    rows.sort(key=lambda r: (monday(r.week), r.channel))
    channels = sorted({r.channel for r in rows})
    require(len({(monday(r.week), r.channel) for r in rows}) == len(rows), "重复渠道周")
    return Series(sku=sku, observations=rows, totals=_points(rows, set(channels)),
                  channels={c: _points([r for r in rows if r.channel == c], {c}) for c in channels})


def compare_series(own: Series, other: Series) -> tuple[Difference, ...]:
    right = {(monday(r.week), r.channel): r for r in other.observations}
    differences = []
    for row in own.observations:
        peer = right.get((monday(row.week), row.channel))
        if peer is None:
            continue
        a, b = mean(row.quantity, row.amount), mean(peer.quantity, peer.amount)
        differences.append(Difference(
            week=row.week, channel=row.channel, evidence_ids=(row.evidence_id, peer.evidence_id),
            own_minus_other_units=None if None in (row.quantity, peer.quantity) else row.quantity - peer.quantity,
            other_minus_own_cny=None if None in (a, b) else
            (peer.amount / peer.quantity - row.amount / row.quantity).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)))
    return tuple(differences)
