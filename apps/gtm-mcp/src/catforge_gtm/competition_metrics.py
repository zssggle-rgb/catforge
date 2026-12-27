"""Fixed-sample transactions for a single authorised channel. No offer data."""
from decimal import ROUND_CEILING, Decimal
from typing import Literal

from .business_performance import _trend
from .catalog import Record, Text, canonical_hash, require
from .competitor_dynamics import _pressure
from .public_report import change
from .retail import compare_series, monday, series
from .sku_evidence import complete_rows, specs


class Trade(Record):
    sku: Text
    previous: Decimal | None
    current: Decimal | None
    latest: Decimal | None
    previous_price: Decimal | None
    price: Decimal | None
    price_change: Decimal | None
    growth_pct: Decimal | None
    previous_gap: Decimal | None
    gap: Decimal | None
    latest_gap: Decimal | None
    peak_excluded: Decimal | None
    pressure: Literal["watch", "no_sustained_signal", "unavailable"] | None
    missing: tuple[Text, ...]
    weekly_units: tuple[Decimal | None, ...]
    weekly_prices: tuple[Decimal | None, ...]


class Cohort(Record):
    label: Text
    count: int
    previous: Decimal
    current: Decimal
    latest: Decimal
    own_share_pct: tuple[Decimal | None, ...]
    fingerprint: Text


class Scenario(Record):
    cut: Decimal
    price: Decimal
    minimum_units: int
    comparison_sku: Text | None


class Ledger(Record):
    channel: Text
    weeks: tuple[Text, ...]
    trades: tuple[Trade, ...]
    samples: tuple[Cohort, ...]
    peak_week: Text | None
    peak_pct: Decimal | None
    peer_units: Decimal | None
    largest_brand: Text | None
    brand_units: Decimal | None
    brand_pct: Decimal | None
    scenarios: tuple[Scenario, ...]


def ratio(a, b):
    if a is None or not b:
        return None
    return round(Decimal(a) * 100 / Decimal(b), 2)


def thresholds(period, trades):
    if not period.revenue or not period.average_cny or not period.units:
        return
    cuts = sorted((t.gap, t.sku) for t in trades if t.gap and t.gap > 0 and not t.missing)
    preset = {Decimal(50), Decimal(100)} - {gap for gap, _ in cuts}
    for cut, sku in sorted(cuts + [(n, None) for n in preset]):
        price = period.average_cny - cut
        if price > 0:
            yield Scenario(cut=cut, price=price, comparison_sku=sku,
                           minimum_units=int((period.revenue / price).to_integral_value(rounding=ROUND_CEILING)))


def _samples(snapshot, sku, channel, weeks):
    pack = snapshot.category_pack
    cards = pack.cards
    grant = snapshot.catalog.grant
    allowed = (grant.own | grant.competitors) & cards.keys()
    segment = cards[sku].get("segment")
    groups = []
    if segment:
        groups.append((cards[sku]["market"], {s for s in allowed if cards[s].get("segment") == segment}))

    def style(s):
        return next((v.value for v in specs(snapshot, s) if v.field == "product_style"), None)

    own_style = style(sku)
    if own_style:
        groups.append(("同款式 · " + own_style, {s for s in allowed if style(s) == own_style}))
    for label, members in groups:
        sample = {}
        for s in sorted(members):
            rows = complete_rows(snapshot, s, channel, weeks)
            if rows:
                sample[s] = (sum(r.quantity for r in rows[:4]), sum(r.quantity for r in rows[4:]),
                             rows[-1].quantity)
        if sku in sample and len(sample) > 1:
            totals = [sum(v) for v in zip(*sample.values())]
            yield Cohort(label=label, count=len(sample), previous=totals[0], current=totals[1],
                         latest=totals[2], own_share_pct=[ratio(a, b) for a, b in zip(sample[sku], totals)],
                         fingerprint=canonical_hash(sorted(sample)))


def ledger(snapshot, skus, channel):
    grant = snapshot.catalog.grant
    require(grant.evidence and skus and skus[0] in grant.own and set(skus[1:]) <= grant.competitors
            and len(set(skus)) == len(skus), "成交对照名单未授权、角色错误或重复")
    products = snapshot.catalog.products
    require(all(s in snapshot.category_pack.cards and s in products and products[s].sku == s for s in skus),
            "周成交名单与机型不符")
    require(snapshot.weekly_edition and len(snapshot.weekly_edition.weeks) >= 8, "缺少八周日历")
    weeks = snapshot.weekly_edition.weeks[-8:]
    require(all((monday(b) - monday(a)).days == 7 for a, b in zip(weeks, weeks[1:])), "周历不连续")
    own = skus[0]
    records = {s: series(snapshot, s, channel, include_totals=False) for s in skus}
    require(all(r.sku == s for s, record in records.items() for r in record.observations),
            "周成交记录与机型不符")
    points = {s: x.channels.get(channel, ()) for s, x in records.items()}
    trends = {s: _trend(rows, monday(weeks[-1])) for s, rows in points.items()}
    current = trends[own].recent.current
    peak = None
    if current.units:
        peak = max((r for r in points[own] if r.week in weeks[4:]), key=lambda r: (r.units, r.week))
    trades = []
    for sku in skus:
        by = {x.week: x for x in points[sku]}
        trend = trends[sku]
        recent = trend.recent
        prev, now = recent.previous, recent.current
        pressure = None if sku == own else _pressure(weeks, compare_series(records[own], records[sku]))
        trades.append(Trade(
            sku=sku, previous=prev.units, current=now.units, latest=trend.latest.current.units,
            previous_price=prev.average_cny, price=now.average_cny, price_change=recent.average_change_cny,
            growth_pct=recent.units_growth_pct, previous_gap=change(trends[own].recent.previous.average_cny,
                                                                   prev.average_cny),
            gap=change(current.average_cny, now.average_cny),
            latest_gap=change(trends[own].latest.current.average_cny, trend.latest.current.average_cny),
            peak_excluded=now.units - by[peak.week].units if peak and now.units is not None else None,
            pressure=pressure, missing=[w for w in weeks if w not in by or None in (by[w].units, by[w].revenue)],
            weekly_units=[by[w].units if w in by else None for w in weeks],
            weekly_prices=[by[w].average_cny if w in by else None for w in weeks]))
    total = brand = units = None
    if all(t.current is not None for t in trades[1:]):
        total = sum(t.current for t in trades[1:])
        brands = {}
        for t in trades[1:]:
            key = snapshot.catalog.products[t.sku].brand
            if key:
                brands[key] = brands.get(key, 0) + t.current
        if total and sum(brands.values()) == total:
            brand = min(brands, key=lambda k: (-brands[k], k))
            units = brands[brand]
    return Ledger(channel=channel, weeks=weeks, trades=trades,
                  samples=tuple(_samples(snapshot, own, channel, weeks)), peer_units=total,
                  peak_week=peak.week if peak else None, peak_pct=ratio(peak.units, current.units) if peak else None,
                  largest_brand=brand, brand_units=units, brand_pct=ratio(units, total),
                  scenarios=() if trades[0].missing else tuple(thresholds(current, trades[1:])))
