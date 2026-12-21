"""CR-07: same-channel transaction evidence and BA-06's constant-share benchmark."""
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise

from .business_performance import BusinessPerformance, ChannelTrend, WindowChange
from .catalog import Record, Text, canonical_hash
from .diagnosis_context import Benchmark, benchmark
from .market_size import Windows, comparable_skus, share
from .retail import Point, monday


class PeriodFacts(Record):
    recent: WindowChange
    latest: WindowChange
    weeks: tuple[Point, ...]


class Reference(Record):
    market: Text
    count: int
    evidence_sha256: Text
    growth_pct: Decimal | None
    own_units: Benchmark
    own_revenue: Benchmark
    peer_units: Benchmark
    peer_revenue: Benchmark


class ChannelReview(Record):
    own: PeriodFacts
    competitor: PeriodFacts
    previous_own_premium_cny: Decimal | None
    current_own_premium_cny: Decimal | None
    reference: Reference | None


def _reference(index, channel, own, peer, a, b, weeks):
    market_by_sku, _, rows = index
    market = market_by_sku.get(own)
    if not market or market != market_by_sku.get(peer) or len(weeks) != 8:
        return None
    if any(monday(y) - monday(x) != timedelta(days=7) for x, y in pairwise(weeks)):
        return None
    windows = Windows(previous=weeks[:4], current=weeks[4:])
    before, now = ([r for w in keys for r in rows.get((market, channel, w), ())]
                   for keys in (windows.previous, windows.current))
    members = comparable_skus(now, before, windows)
    if not {own, peer} <= members:
        return None
    periods = (before, now, [r for r in now if r.week == weeks[-1]])

    def totals(field):
        return tuple(sum(getattr(r, field) for r in subset if r.sku in members) for subset in periods)

    def compare(t: ChannelTrend, key, total):
        return benchmark(tuple(getattr(p, key) for p in (t.recent.previous, t.recent.current,
                                                         t.latest.current)), total)

    units, amounts = totals("quantity"), totals("amount")
    return Reference(market=market, count=len(members),
                     evidence_sha256=canonical_hash(sorted(r.evidence_id for r in before + now
                                                          if r.sku in members)),
                     growth_pct=share(units[1] - units[0], units[0]),
                     own_units=compare(a, "units", units), own_revenue=compare(a, "revenue", amounts),
                     peer_units=compare(b, "units", units), peer_revenue=compare(b, "revenue", amounts))


def review(own: BusinessPerformance, peer: BusinessPerformance, channel, index, weeks):
    a, b = own.channel_trends.get(channel), peer.channel_trends.get(channel)
    if not a or not b:
        return None

    def facts(performance, trend):
        return PeriodFacts(recent=trend.recent, latest=trend.latest, weeks=tuple(
            p for p in performance.retail.channels.get(channel, ()) if p.week in weeks[-4:]))

    def premium(first, second):
        x, y = first.average_cny, second.average_cny
        return x - y if x is not None and y is not None else None

    return ChannelReview(own=facts(own, a), competitor=facts(peer, b),
                         previous_own_premium_cny=premium(a.recent.previous, b.recent.previous),
                         current_own_premium_cny=premium(a.recent.current, b.recent.current),
                         reference=_reference(index, channel, own.identity.sku, peer.identity.sku, a, b, weeks))
