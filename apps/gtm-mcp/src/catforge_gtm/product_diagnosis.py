"""BA-06 checks possible explanations against comparable evidence."""

from datetime import timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from .brief import Options, Presentation, Writer, answer
from .business_performance import BusinessPerformance, WindowChange, read_business_performance
from .catalog import Product, ProductScope, Record, Selector, Text, require
from .competitor_dynamics import ChannelDynamics, CopyChange, QuoteObservation, read_competitor_dynamics
from .impact import ImpactQuery
from .market_size import SizingFilter, share, sizing_available
from .own_competitors import read_own_competitors
from .product_position import ProductPosition, read_product_position
from .release import Snapshot
from .retail import WeeklyEdition, monday


class Peer(Record):
    identity: Product
    relation: Literal["direct_mutual", "direct", "published_rank"]
    relation_evidence_ids: tuple[Text, ...]
    trends: dict[Text, WindowChange]
    dynamics: dict[Text, ChannelDynamics]
    quote_changes: tuple[QuoteObservation, ...]
    copy_changes: tuple[CopyChange, ...]


class MarketChange(Record):
    comparable_other_skus: int
    other_units_delta: Decimal
    other_revenue_delta: Decimal
    own_units_share_delta_pp: Decimal | None
    own_revenue_share_delta_pp: Decimal | None


class Check(Record):
    factor: Literal["market", "sibling", "competition", "own_price", "consumer"]
    status: Literal["supports", "counterexample", "inconclusive", "unknown"]
    detail: Text


class ChannelDiagnosis(Record):
    channel: Text
    own: WindowChange
    market: MarketChange | None
    sibling: WindowChange | None
    peer_alignment: dict[Text, Check]
    checks: tuple[Check, ...]


class Diagnosis(Record):
    question_id: Literal["BA-06"] = "BA-06"
    method_version: Literal["1.0"] = "1.0"
    confidence: Literal["conditional"] = "conditional"
    scope: ProductScope
    version: Text
    weekly_edition: WeeklyEdition | None
    own: BusinessPerformance
    position: ProductPosition | None
    sibling: Product | None
    competitor_candidates: int
    peers: tuple[Peer, ...]
    channels: tuple[ChannelDiagnosis, ...]
    summary: Text


class DiagnosisReport(Diagnosis, Presentation):
    pass


def _peers(snapshot, own_sku, channel):
    relations = read_own_competitors(snapshot, own=own_sku, lookup="sku", view="both", top_n=3)
    candidates = {}
    ranks = {}
    if relations.choices:
        for row in relations.choices.rows:
            direct = tuple(edge for edge in (row.own_to_competitor, row.competitor_to_own)
                           if edge and edge.types[0] == "直接竞品")
            if direct:
                candidates[row.competitor.sku] = ("direct_mutual" if len(direct) == 2 else "direct",
                                                  tuple(edge.evidence_id for edge in direct))
    if relations.rankings:
        for row in relations.rankings.rows:
            pairs = [d.pair for d in (row.own_to_competitor, row.competitor_to_own)
                     if d.status == "matched" and d.pair and d.pair.evidence]
            if pairs:
                ranks[row.competitor.sku] = min(p.rank for p in pairs)
                candidates.setdefault(row.competitor.sku, ("published_rank", tuple(p.evidence.evidence_id for p in pairs)))
    priority = {"direct_mutual": 0, "direct": 1, "published_rank": 2}
    rows = []
    for sku in sorted(candidates, key=lambda k: (priority[candidates[k][0]], ranks.get(k, 4), k))[:3]:
        relation, evidence = candidates[sku]
        performance = read_business_performance(snapshot, Selector(role="competitor", value=sku),
                                                channel=channel, version=snapshot.version)
        observed = read_competitor_dynamics(snapshot, ImpactQuery(competitor=sku, own_skus=[own_sku], top_n=3,
                                                                 version=snapshot.version))
        pair = next((r for r in observed.products if r.own.sku == own_sku), None)
        rows.append(Peer(identity=performance.identity, relation=relation, relation_evidence_ids=evidence,
                         trends={c: t.recent for c, t in performance.channel_trends.items()},
                         dynamics={k: v for k, v in pair.channels.items() if channel is None or k == channel} if pair else {},
                         quote_changes=observed.quote_changes, copy_changes=observed.copy_changes))
    return tuple(rows), len(candidates)


def _deltas(change):
    if change is None:
        return None
    a, b = change.current, change.previous
    if None in (a.units, b.units, a.revenue, b.revenue):
        return None
    return a.units - b.units, a.revenue - b.revenue


def _pp(now, before, market_now, market_before):
    current, previous = share(now, market_now), share(before, market_before)
    return current - previous if current is not None and previous is not None else None


def _market_change(position, channel, own):
    if not position or _deltas(own) is None:
        return None
    site = next((r for r in position.places if r.field is None and r.size.channel == channel), None)
    if not site or site.size.growth.matched_skus <= 1:
        return None
    m, a, b = site.size.growth, own.current, own.previous
    return MarketChange(comparable_other_skus=m.matched_skus - 1,
                        other_units_delta=(m.current_units - a.units) - (m.previous_units - b.units),
                        other_revenue_delta=(m.current_revenue - a.revenue) - (m.previous_revenue - b.revenue),
                        own_units_share_delta_pp=_pp(a.units, b.units, m.current_units, m.previous_units),
                        own_revenue_share_delta_pp=_pp(a.revenue, b.revenue, m.current_revenue, m.previous_revenue))


def _aligned(factor, label, own, other):
    if own is None or other is None:
        return Check(factor=factor, status="unknown", detail=f"{label}缺少同渠道两期完整可比量额。")
    directions = [a * b for a, b in zip(own, other, strict=True)]
    if all(x > 0 for x in directions):
        return Check(factor=factor, status="supports", detail=f"{label}与本款的销量、销额均同向变化。")
    if any(x < 0 for x in directions):
        return Check(factor=factor, status="counterexample", detail=f"{label}的销量或销额与本款方向相反。")
    return Check(factor=factor, status="inconclusive", detail=f"{label}部分指标持平，暂无法归为同向变化。")


def _competition(peers, channel):
    visible = [(p, p.dynamics[channel]) for p in peers if channel in p.dynamics]
    pressure = [p.identity.model for p, c in visible if c.pressure == "watch"]
    counter = [p.identity.model for p, c in visible if c.share_drift == "away_from_competitor"]
    if pressure:
        note = "观察到同成员份额差向我方扩大的对照为" + "、".join(counter) + "。" if counter else ""
        return Check(factor="competition", status="supports",
                     detail="连续价差及销量差信号涉及" + "、".join(pressure) + "，可回查对应周和采价条件。" + note)
    if counter:
        return Check(factor="competition", status="counterexample",
                     detail="同成员份额差连续向我方扩大，涉及" + "、".join(counter) + "。")
    if any(c.pressure == "no_sustained_signal" for _, c in visible):
        return Check(factor="competition", status="inconclusive", detail="有两款连续周对照，尚无持续价量差信号。")
    return Check(factor="competition", status="unknown", detail="缺已绑定的主要竞品关系或连续同渠道量价。")


def _price(trend):
    own, price = _deltas(trend), trend.average_change_cny
    if own is None or price is None:
        return Check(factor="own_price", status="unknown", detail="本款缺可比销量和成交均价。")
    if own[0] < 0 < price:
        return Check(factor="own_price", status="supports", detail="本款量跌、成交均价上涨，可回查价位结构及相同链接权益。")
    if own[0] < 0 and price < 0:
        return Check(factor="own_price", status="counterexample", detail="本款量跌时成交均价也下降，单以涨价解释缺依据。")
    return Check(factor="own_price", status="inconclusive", detail="本款可比量价未出现量跌价升的观察组合。")


def read_diagnosis(snapshot: Snapshot, own: Selector, sibling: Selector | None = None, *,
                   channel: str | None = None, version: str | None = None) -> Diagnosis:
    require(own.role == "own" and (sibling is None or sibling.role == "own"), "诊断仅接受授权本品及同门")
    subject = read_business_performance(snapshot, own, channel=channel, version=version)
    reference = read_business_performance(snapshot, sibling, channel=channel, version=version) if sibling else None
    require(reference is None or reference.identity.sku != subject.identity.sku, "请指定不同的同门型号")
    position = None
    weeks = snapshot.weekly_edition.weeks[-4:] if snapshot.weekly_edition else ()
    if (sizing_available(snapshot) and len(weeks) == 4
            and all(monday(b) - monday(a) == timedelta(days=7) for a, b in pairwise(weeks))):
        position = read_product_position(snapshot, subject.identity.sku, SizingFilter(weeks=4, week=weeks[-1]),
                                         channel=channel, version=subject.version)
    peers, candidates = _peers(snapshot, subject.identity.sku, channel) if snapshot.choices or snapshot.rankings else ((), 0)
    channels = []
    for name, trend in subject.channel_trends.items():
        market = _market_change(position, name, trend.recent)
        other = reference.channel_trends.get(name) if reference else None
        own_delta = _deltas(trend.recent)
        checks = (
            _aligned("market", "同基础市场其他可比机型", own_delta,
                     (market.other_units_delta, market.other_revenue_delta) if market else None),
            _aligned("sibling", "所选同门机型", own_delta, _deltas(other.recent) if other else None),
            _competition(peers, name), _price(trend.recent),
            Check(factor="consumer", status="unknown", detail="体验和购买变化需同款同窗口对应的 VOC 直接证据。"),
        )
        channels.append(ChannelDiagnosis(channel=name, own=trend.recent, market=market,
                                          sibling=other.recent if other else None,
                                          peer_alignment={p.identity.sku: _aligned("competition", p.identity.model,
                                                                                  own_delta, _deltas(p.trends.get(name)))
                                                          for p in peers}, checks=checks))
    snapshot.check_current()
    return Diagnosis(scope=subject.scope, version=subject.version, weekly_edition=subject.weekly_edition, own=subject,
                     position=position, sibling=reference.identity if reference else None, peers=peers,
                     channels=channels, competitor_candidates=candidates,
                     summary=f"{subject.identity.model} 按渠道比较近四周与前四周，"
                             f"核对 {len(peers)} 款可追溯竞品的变化线索。")


def diagnosis_report(data: Diagnosis, query: Options) -> DiagnosisReport:
    writer = Writer()
    ref = writer.add("口径", data.summary, "/own", "BA-05 同渠道成交", "coverage")
    for i, c in enumerate(data.channels):
        ordering = {"supports": 0, "counterexample": 1, "inconclusive": 2, "unknown": 3}
        ordered = sorted(c.checks, key=lambda check: ordering[check.status])
        for check in ordered[:3]:
            writer.add(c.channel, check.detail, f"/channels/{i}/checks/{c.checks.index(check)}",
                       "同渠道成交、市场位置或竞品证据", "conditional" if check.status != "unknown" else "coverage")
    if data.sibling is None:
        writer.gaps.append("尚无具名同门对照。指定另一款授权我品即可逐渠道比较。")
    writer.gaps.append("需求与体验线索等待直接 VOC。份额按观察样本解读，报价与成交各有时间和来源。")
    questions = (
        answer("怎样判断本款和大盘是否同步？", "同基础市场大盘趋势扣除本款后，再与本款同渠道、等长窗口量额比方向。", ref),
        answer("竞品价差可以解释销量变化吗？", "先对齐连续周、型号和渠道。再核真实活动、对应链接权益和份额变化，"
               "这些观测用于排序核查线索。", ref),
        answer("还要核对哪些消费者证据？", "需要能定位型号、时间和购买或体验场景的 VOC，才能检验体验解释。", ref),
    )
    return DiagnosisReport(**data.model_dump(), **writer.finish(
        data, data.own.identity.model + " 单品经营诊断", "成交观察按近四周及前四周分渠道对齐。",
        "先核支持和反例对应的周与证据，再检验同期活动、覆盖与消费者反馈。", questions, query))
