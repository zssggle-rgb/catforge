"""CR-07. Compare recent signals for products linked by the authorized T4 graph."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from .analysis import Report
from .brief import Options, Presentation, Writer, answer
from .business_performance import BusinessPerformance, read_business_performance
from .catalog import OfferDetail, Product, ProductScope, Record, Selector, Text, canonical_hash, require
from .competition_review import ChannelReview, review
from .impact import Impact, ImpactQuery, impact
from .market import available as market_available, read_market_map
from .market_size import share
from .observations import CopyRevision
from .release import Snapshot
from .retail import Difference, WeeklyEdition, compare_series, monday


WEEKS = 4


class QuoteObservation(Record):
    previous: OfferDetail
    current: OfferDetail


class CopyChange(Record):
    previous: CopyRevision
    current: CopyRevision


class ObservedActions(Record):
    quotes: tuple[QuoteObservation, ...]
    wording: tuple[CopyChange, ...]


class ShareObservation(Record):
    market: Text
    week: Text
    observed_market_units: Decimal
    observed_skus: int
    market_members: int
    own_units_share_pct: Decimal
    competitor_units_share_pct: Decimal
    denominator_evidence_sha256: Text


class ChannelDynamics(Record):
    review: ChannelReview | None = None
    comparisons: tuple[Difference, ...]
    unit_shares: tuple[ShareObservation, ...]
    share_gap_change_pp: Decimal | None
    comparable_share_skus: int
    share_drift: Literal["toward_competitor", "away_from_competitor", "mixed_or_flat", "unavailable"]
    pressure: Literal["watch", "no_sustained_signal", "unavailable"]


class RelatedProduct(Record):
    own: Product
    matches_choices: bool
    matches_rankings: bool
    channels: dict[str, ChannelDynamics]


class DynamicsData(Record):
    question_id: Literal["CR-07"] = "CR-07"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    weekly_edition: WeeklyEdition | None
    weeks: tuple[Text, ...]
    summary: Text
    relations: Impact | Report
    quote_changes: tuple[QuoteObservation, ...]
    copy_changes: tuple[CopyChange, ...]
    products: tuple[RelatedProduct, ...]


class DynamicsReport(DynamicsData, Presentation):
    pass


def _quotes(performance: BusinessPerformance):
    changes = []
    for link in performance.offers:
        if not link.shop:
            continue
        slots = defaultdict(dict)
        for obs in link.observations:
            if obs.day not in link.conflicting_days:
                slot = obs.hour or obs.collected_at.timetz().isoformat()
                slots[slot].setdefault(obs.day, obs)
        for points in slots.values():
            for prev, curr in pairwise(sorted(points.values(), key=lambda obs: obs.day)):
                if curr.day - prev.day == timedelta(days=1) and curr.low_hand_price_cny != prev.low_hand_price_cny:
                    changes.append(QuoteObservation(previous=prev, current=curr))
    return tuple(sorted(changes, key=lambda change: (change.current.day, change.current.evidence_id)))


def _copy_changes(snapshot, sku):
    by_source = defaultdict(list)
    if snapshot.observations:
        for row in snapshot.observations.revisions:
            if row.sku == sku:
                by_source[row.source].append(row)
    return tuple(CopyChange(previous=prev, current=curr)
                 for source in sorted(by_source)
                 for prev, curr in pairwise(sorted(by_source[source], key=lambda row: row.period)[-2:])
                 if prev.titles != curr.titles)


def read_observed_actions(snapshot: Snapshot, performance: BusinessPerformance) -> ObservedActions:
    require(performance.version == snapshot.version and performance.role == "competitor",
            "需使用同版的已授权竞品观察")
    return ObservedActions(quotes=_quotes(performance), wording=_copy_changes(snapshot, performance.identity.sku))


def _market_index(snapshot, weeks):
    if not weeks or not market_available(snapshot):
        return {}, {}, {}
    members = read_market_map(snapshot).members
    market_by_sku = {m.sku: m.market for m in members if m.market}
    counts = defaultdict(int)
    rows = defaultdict(list)
    for sku, market in market_by_sku.items():
        counts[market] += 1
        for row in snapshot.catalog.retail.get(sku, ()):
            if row.week in weeks and row.quantity is not None:
                rows[market, row.channel, row.week].append(row)
    return market_by_sku, counts, rows


def _share_rows(own, peer, channel, comparisons, market_by_sku, counts, rows):
    market = market_by_sku.get(own)
    if not market or market != market_by_sku.get(peer):
        return ()
    shares = []
    for comparison in comparisons:
        entries = rows.get((market, channel, comparison.week), ())
        totals = {row.sku: row.quantity for row in entries}
        total = sum(totals.values())
        if total and own in totals and peer in totals:
            shares.append(ShareObservation(
                market=market, week=comparison.week, observed_market_units=total, observed_skus=len(totals),
                market_members=counts[market], own_units_share_pct=share(totals[own], total),
                competitor_units_share_pct=share(totals[peer], total),
                denominator_evidence_sha256=canonical_hash(sorted(row.evidence_id for row in entries))))
    return tuple(shares)


def _share_change(own, peer, channel, weeks, shares, rows):
    latest = tuple(s for s in shares if s.week in weeks[-3:])
    if len(latest) != 3 or any(monday(b.week) - monday(a.week) != timedelta(days=7) for a, b in pairwise(latest)):
        return None, 0, "unavailable"
    cohorts = [{r.sku: r.quantity for r in rows[s.market, channel, s.week]} for s in latest]
    matched = set.intersection(*(set(c) for c in cohorts))
    gaps = [share(c[peer] - c[own], sum(c[sku] for sku in matched)) for c in cohorts]
    if any(gap is None for gap in gaps):
        return None, len(matched), "unavailable"
    if all(b > a for a, b in pairwise(gaps)):
        drift = "toward_competitor"
    elif all(b < a for a, b in pairwise(gaps)):
        drift = "away_from_competitor"
    else:
        drift = "mixed_or_flat"
    return gaps[-1] - gaps[0], len(matched), drift


def _pressure(weeks, comparisons):
    latest = tuple(row for row in comparisons if row.week in weeks[-3:])
    if (len(latest) != 3 or any(monday(b.week) - monday(a.week) != timedelta(days=7) for a, b in pairwise(latest))
            or any(None in (p.own_minus_other_units, p.other_minus_own_cny) for p in latest)):
        return "unavailable"
    if all(b.own_minus_other_units < a.own_minus_other_units and
           b.other_minus_own_cny < a.other_minus_own_cny for a, b in pairwise(latest)):
        return "watch"
    return "no_sustained_signal"


def read_competitor_dynamics(snapshot: Snapshot, query: ImpactQuery) -> DynamicsData:
    require(query.competitor is not None and snapshot.catalog.grant.evidence, "竞争变化需要竞品编码及证据权限")
    relations = impact(snapshot, query.model_copy(update={"view": "both" if snapshot.choices else "rankings"}))
    ranking = relations.rankings if isinstance(relations, Impact) else relations
    linked = {m.own.sku for m in relations.matches} if isinstance(relations, Impact) else set()
    ranked = {m.own.sku for m in ranking.comparisons if "matched" in
              (m.own_to_competitor.status, m.competitor_to_own.status)} if ranking else set()
    peer = relations.competitor
    edition = snapshot.weekly_edition
    weeks = edition.weeks[-WEEKS:] if edition else ()
    products = []
    quotes, changes = (), ()
    if peer:
        performance = read_business_performance(snapshot, Selector(role="competitor", value=peer.sku),
                                                version=snapshot.version)
        actions = read_observed_actions(snapshot, performance)
        quotes, changes = actions.quotes, actions.wording
        comparison_weeks = edition.weeks[-8:] if edition else ()
        market_index = _market_index(snapshot, comparison_weeks)
        for sku in sorted(linked | ranked):
            own = read_business_performance(snapshot, Selector(role="own", value=sku), version=snapshot.version)
            by_channel = defaultdict(list)
            for row in compare_series(own.retail, performance.retail):
                if row.week in weeks:
                    by_channel[row.channel].append(row)
            channels = {}
            for channel in sorted(set(own.channels) | set(performance.channels)):
                comparisons = tuple(by_channel[channel])
                shares = _share_rows(sku, peer.sku, channel, comparisons, *market_index)
                share_change, share_skus, drift = _share_change(sku, peer.sku, channel, weeks, shares, market_index[2])
                channels[channel] = ChannelDynamics(comparisons=comparisons, unit_shares=shares,
                                                    share_gap_change_pp=share_change, comparable_share_skus=share_skus,
                                                    share_drift=drift, pressure=_pressure(weeks, comparisons),
                                                    review=review(own, performance, channel, market_index, comparison_weeks))
            products.append(RelatedProduct(own=own.identity, matches_choices=sku in linked,
                                           matches_rankings=sku in ranked, channels=channels))
    watch = sum(any(c.pressure == "watch" for c in p.channels.values()) for p in products)
    summary = relations.summary if peer is None else (
        f"本版关系与原榜去重命中 {len(products)} 款我品。{watch} 款在至少一个渠道出现连续压力观察信号。"
        f"另见同条件报价变动 {len(quotes)} 条、可核厂家资料变更 {len(changes)} 条。")
    snapshot.check_current()
    return DynamicsData(scope=ProductScope(**snapshot.scope.model_dump(include=set(ProductScope.model_fields))),
                        version=snapshot.version, weekly_edition=edition, weeks=weeks, summary=summary,
                        relations=relations, quote_changes=quotes, copy_changes=changes, products=products)


def dynamics_report(data: DynamicsData, query: Options) -> DynamicsReport:
    w = Writer()
    descriptions = {"toward_competitor": "同成员销量份额差也连续向竞品扩大",
                    "away_from_competitor": "同成员销量份额差连续向我品扩大",
                    "mixed_or_flat": "同成员销量份额差未同向连续变化", "unavailable": "同成员份额变化待核"}
    for i, product in enumerate(data.products):
        for channel, row in product.channels.items():
            if row.pressure == "watch":
                w.add(product.own.model, f"{channel}连续两次周对照均出现对竞品有利的均价差和销量差变化，"
                      f"{descriptions[row.share_drift]}。", f"/products/{i}/channels",
                      "T4 关联与同渠道连续周成交", "conditional")
    ref = w.add("竞争关系范围", data.summary, "/summary", "授权选购图、原榜和周表", "coverage")
    w.gaps.append("份额限同基础市场和渠道的观察分母。报价、厂家资料与成交保留各自的来源和时间。")
    if not data.copy_changes:
        w.gaps.append("本版未确认同源厂家资料变更，配置、上新与促销动作仍待对应记录。")
    questions = (
        answer("怎样判断压力信号？", "最近三周必须连续且两款均有成交均价与销量。"
               "竞品减我品的均价差连续下降，同时我品减竞品的销量差连续下降时标为观察信号。", ref),
        answer("报价变化和成交变化如何核对？", "先核同链接的采价时间、店铺及记录权益，再与各自成交周对照。"
               "同向变化只作为继续核查的线索。", ref),
        answer("为什么部分产品没有份额变化？", "两款须同属一个可观察基础市场，且同渠道同周销量和正分母均可用。", ref),
    )
    fields = w.finish(data, "竞品动态与影响清单", "对照周 " + ("、".join(data.weeks) or "待核"),
                      "优先核查持续的量价差和同条件报价，再核各项变化的原因。", questions, query)
    return DynamicsReport(**data.model_dump(), **fields)
