"""Joint BA-05/CR-07 ledger. Each pair is computed once per channel, never per rule."""
from collections import defaultdict
from datetime import timedelta
from typing import Literal

from .business_performance import read_business_performance
from .catalog import Product, Record, Selector, Text, canonical_hash
from .categories import RoutingError
from .competition_review import ChannelReview, review
from .competitor_dynamics import (_market_index, _pressure, _share_change, _share_rows,
                                  read_competitor_dynamics)
from .impact import ImpactQuery
from .operating_findings import (Channel, Overview, PriceContrast, QuoteStudy, channels, contrast,
                                 delta, movement, overview, quote_study)
from .retail import compare_series, monday


class Pair(Record):
    peer: Product
    channel: Text
    basis: Literal["直接竞品", "选购关联", "仅榜单", "经营对照"]
    links: tuple[Text, ...]
    facts: ChannelReview
    prices: PriceContrast | None
    pressure: Text
    drift: Text
    drift_count: int
    peer_movement: Text
    joint_signal: Text

    @property
    def choice(self):
        return self.basis in ("直接竞品", "选购关联")

    @property
    def gain(self):
        change = self.facts.competitor.recent
        return delta(change.previous.units, change.current.units)


class Study(Record):
    identity: Product
    channels: tuple[Channel, ...]
    overview: Overview
    pairs: tuple[Pair, ...]
    price_note: Text
    quotes: QuoteStudy | None
    sources: tuple[Text, ...]


class Events(Record):
    competitor: Product
    changes: tuple[Text, ...]
    evidence: tuple[Text, ...]
    quotes: QuoteStudy | None
    associated: tuple[Text, ...]
    price_note: Text


def relation_edges(snapshot, sku):
    edges = defaultdict(list)
    if snapshot.choices:
        for (a, b), link in snapshot.choices.edges.items():
            if sku not in (a, b):
                continue
            other = b if a == sku else a
            if other in snapshot.catalog.grant.competitors and link.rationale and link.rationale.channel:
                edges[other, link.rationale.channel].append(link)
    return edges


def chronology(start, end, weeks):
    if len(weeks) < 4:
        return "时间待核"
    lo, hi = monday(weeks[-4]), monday(weeks[-1]) + timedelta(days=6)
    if end < lo:
        return "早于近四周"
    return "晚于近四周" if start > hi else "与近四周重叠，不能据此归因"


def events(data, peer, note):
    changes, refs = [], []
    for c in data.copy_changes:
        a, b = c.previous, c.current
        refs.extend((a.evidence_id, b.evidence_id))
        removed = "、".join(t for t in a.titles if t not in b.titles)
        added = "、".join(t for t in b.titles if t not in a.titles)
        change = (("前版独有「" + removed + "」" if removed else "") +
                  ("后版独有「" + added + "」" if added else "")) or "顺序或重复次数变化"
        changes.append(f"{a.source}在{a.period}至{b.period}两个版本间标题有变动，{change}，"
                       + chronology(a.period, b.period, data.weeks))
    for c in data.quote_changes[-1:]:
        a, b = c.previous, c.current
        refs.extend((a.evidence_id, b.evidence_id))
        changes.append(f"同链接采样变价 {a.day} 至 {b.day}，" + chronology(a.day, b.day, data.weeks))
    return Events(competitor=peer.identity, changes=tuple(changes), evidence=refs,
                  associated=tuple(p.own.sku for p in data.products), price_note=note,
                  quotes=quote_study(peer))


def joint_signal(pressure, reference):
    if not reference or pressure == "unavailable":
        return "缺少同渠道可比证据，不能判断短期信号与四周位置是否一致。"
    u, r = reference.own_units.delta_pp, reference.own_revenue.delta_pp
    if None in (u, r):
        return "四周份额变化待核。"
    state = ("量额份额均下降" if max(u, r) < 0 else "量额份额均未下降" if min(u, r) >= 0
             else "仅销量份额下降" if u < 0 else "仅销额份额下降")
    return ("有连续压力，" if pressure == "watch" else "未见连续压力，") + "近四周我品" + state + "。"


def pairs_for(p, peers, edges, index, weeks, ranked):
    for peer in peers:
        sku, other = p.identity.sku, peer.identity.sku
        diffs = compare_series(p.retail, peer.retail)
        for channel in p.channel_trends:
            facts = review(p, peer, channel, index, weeks)
            if not facts:
                continue
            comparisons = tuple(r for r in diffs if r.channel == channel and r.week in weeks[-4:])
            shares = _share_rows(sku, other, channel, comparisons, *index)
            _, count, drift = _share_change(sku, other, channel, weeks, shares, index[2])
            links = edges.get((other, channel), [])
            basis = ("直接竞品" if any("直接竞品" in x.types for x in links) else "选购关联" if links
                     else "仅榜单" if other in ranked else "经营对照")
            pressure = _pressure(weeks, comparisons)
            yield Pair(peer=peer.identity, channel=channel, facts=facts, basis=basis,
                       peer_movement=movement(facts.competitor.recent),
                       joint_signal=joint_signal(pressure, facts.reference),
                       links=tuple(x.evidence_id for x in links),
                       prices=contrast(facts.own.recent, facts.competitor.recent),
                       drift=drift, drift_count=count, pressure=pressure)


def study(snapshot, own, peer=None, *, reverse=False, channel=None, top_n=10):
    from .manager_brief import quote

    cache = {}
    weeks = snapshot.weekly_edition.weeks[-8:] if snapshot.weekly_edition else ()
    index = _market_index(snapshot, weeks)
    actions, ranked = None, set()

    def competitor(sku):
        if sku not in cache:
            cache[sku] = read_business_performance(snapshot, Selector(role="competitor", value=sku))
        return cache[sku]

    if reverse:
        data = read_competitor_dynamics(snapshot, ImpactQuery(competitor=peer, top_n=top_n,
                                        own_skus=list(own) or None, version=snapshot.version))
        other = competitor(peer)
        actions = events(data, other, quote(other))
        ranked = {r.own.sku for r in data.products if r.matches_rankings and not r.matches_choices}
        own = own or actions.associated
    result = []
    for sku in own:
        p = read_business_performance(snapshot, Selector(role="own", value=sku), channel=channel)
        if channel and channel not in {r.channel for rows in snapshot.catalog.retail.values() for r in rows}:
            raise RoutingError("该渠道无可核对的周成交。")
        rows = channels(snapshot, p, channel)
        edges = relation_edges(snapshot, sku)
        competitors = {key for key, ch in edges if not channel or channel == ch}
        if peer:
            competitors.add(peer)
        peers = [competitor(k) for k in sorted(competitors)]
        pairs = tuple(pairs_for(p, peers, edges, index, weeks, {peer} if sku in ranked else set()))
        refs = tuple(dict.fromkeys(e for points in p.retail.channels.values() for r in points for e in r.evidence_ids))
        result.append(Study(identity=p.identity, channels=rows, overview=overview(rows), pairs=pairs,
                            price_note=quote(p), quotes=quote_study(p), sources=refs))
    snapshot.check_current()
    return tuple(result), actions


def priority(row, focus):
    """Separate actual and market-relative changes. Never blend raw and relative amounts."""
    m = row.market
    if focus == "revenue":
        value = row.revenue_delta
    elif focus == "units":
        value = row.unit_delta
    else:
        value = m.revenue.gap if m else None
    if focus == "learning":
        return (row.significance != "机会", value is None, -(value or 0))
    if focus in ("revenue", "units"):
        return (value is None, -abs(value or 0))
    # Consider any unresolved gap before sorting by severity. A tiny double
    # decline cannot displace a larger single-metric shortfall.
    unresolved = m and "below" in (m.units.recovery, m.revenue.recovery)
    return (not unresolved, row.significance not in ("核查", "跟踪"), value is None,
            -(value or 0) if row.significance == "机会" else value or 0, row.significance != "核查")


def pair_priority(pair, focus):
    """Choose explanatory comparisons instead of the first matching edge."""
    price = pair.prices
    if focus in ("prices", "learning"):
        return (not pair.choice, not price, not (price and price.reversed),
                pair.basis != "直接竞品", -abs(price.current-price.previous) if price else 0, pair.peer.sku)
    return (not pair.choice, pair.pressure != "watch", pair.gain is None, -(pair.gain or 0), pair.peer.sku)


def fingerprint(record):
    return canonical_hash(record.model_dump(mode="json"))
