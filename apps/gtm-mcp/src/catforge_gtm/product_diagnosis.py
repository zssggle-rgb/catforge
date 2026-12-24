"""BA-06 checks possible explanations against comparable evidence."""

from datetime import timedelta
from itertools import pairwise
from typing import Literal

from .brief import Options, Presentation, Writer, answer
from .brand_performance import read_brand_performance
from .business_performance import BusinessPerformance, WindowChange, read_business_performance
from .business_priority import Priority, priority as action_priority
from .decision_inputs import DecisionInputs, decision_inputs
from .catalog import Product, ProductScope, Record, Selector, Text, known, require
from .diagnosis_context import BrandChange, MarketChange, brand_change, market_change
from .diagnosis_findings import DiagnosticFindings, diagnostic_findings, headline, split_text, urgency
from .competitor_dynamics import ChannelDynamics, CopyChange, QuoteObservation, read_competitor_dynamics
from .impact import ImpactQuery
from .market_size import SizingFilter, read_market_study, sizing_available
from .own_competitors import read_own_competitors
from .product_position import ProductPosition, position_from_study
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


class Check(Record):
    factor: Literal["market", "sibling", "competition", "own_price", "consumer"]
    status: Literal["supports", "counterexample", "inconclusive", "unknown"]
    detail: Text


class ChannelDiagnosis(Record):
    channel: Text
    own: WindowChange
    market: MarketChange | None
    brand: BrandChange | None
    sibling: WindowChange | None
    peer_alignment: dict[Text, Check]
    checks: tuple[Check, ...]


class Diagnosis(Record):
    question_id: Literal["BA-06"] = "BA-06"
    method_version: Literal["1.1"] = "1.1"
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
    investigate_channels: tuple[Text, ...]
    largest_unit_gaps: tuple[Text, ...]
    business_review: Priority | None = None
    decision_inputs: DecisionInputs | None = None
    summary: Text


class ReviewedDiagnosis(Diagnosis):
    assessment: DiagnosticFindings


class DiagnosisReport(ReviewedDiagnosis, Presentation):
    pass


class DiagnosisBrief(Presentation):
    """Same immutable report as the full view, without the raw ledger."""
    question_id: Literal["BA-06"]
    method_version: Literal["1.1"]
    compact: Literal[True] = True
    manager_report: Text
    version: Text
    scope: ProductScope
    identity: Product
    summary: Text
    investigate_channels: tuple[Text, ...]
    largest_unit_gaps: tuple[Text, ...]

    def text(self) -> str:
        return self.reply.answer if self.reply else self.manager_report


def concise(report: DiagnosisReport) -> DiagnosisBrief:
    values = {key: getattr(report, key) for key in DiagnosisBrief.model_fields
              if key not in {"identity", "compact", "manager_report"}}
    # Preserve pointers to the full report inside source and use locally resolvable pointers here.
    refs = tuple(e.model_copy(update={"field_path": f"/report/findings/{i}/detail",
                                      "source": f"{e.source}（同版完整报告 {e.field_path}）"})
                 for i, e in enumerate(report.provenance.evidence))
    values["provenance"] = report.provenance.model_copy(update={"evidence": refs})
    return DiagnosisBrief(identity=report.own.identity, manager_report=_manager_report(report), **values)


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
    position, study, brand_channels = comparison_context(snapshot, subject, channel, position_comparison=True)
    return _diagnose(snapshot, subject, reference, channel, position, study, brand_channels)


def comparison_context(snapshot, subject, channel=None, *, position_comparison=False):
    """Share the same fixed denominator and brand ledger with BA-05, without running BA-06."""
    position = study = None
    brand_channels = {}
    weeks = snapshot.weekly_edition.weeks[-4:] if snapshot.weekly_edition else ()
    if (sizing_available(snapshot) and len(weeks) == 4
            and all(monday(b) - monday(a) == timedelta(days=7) for a, b in pairwise(weeks))):
        study = read_market_study(snapshot, SizingFilter(weeks=4, week=weeks[-1]), version=subject.version)
        position = position_from_study(snapshot, study, subject.identity.sku, channel=channel,
                                       position_comparison=position_comparison)
        if study.windows.previous and known(position.product.brand):
            brand = read_brand_performance(snapshot, study, position.product.brand, channel=channel)
            brand_channels = {c.channel: c for c in brand.channels}
    return position, study, brand_channels


def _diagnose(snapshot, subject, reference, channel, position, study, brand_channels):
    peers, candidates = _peers(snapshot, subject.identity.sku, channel) if snapshot.choices or snapshot.rankings else ((), 0)
    channels = []
    for name, trend in subject.channel_trends.items():
        market = market_change(study, position, name, trend) if position else None
        context = brand_change(study, position, brand_channels[name]) if name in brand_channels else None
        other = reference.channel_trends.get(name) if reference else None
        own_delta = _deltas(trend.recent)
        checks = (
            _aligned("market", "同基础市场其他可比机型", own_delta,
                     (market.other_units_delta, market.other_revenue_delta) if market else None),
            _aligned("sibling", "所选同门机型", own_delta, _deltas(other.recent) if other else None),
            _competition(peers, name), _price(trend.recent),
            Check(factor="consumer", status="unknown", detail="体验和购买变化需同款同窗口对应的 VOC 直接证据。"),
        )
        channels.append(ChannelDiagnosis(channel=name, own=trend.recent, market=market, brand=context,
                                          sibling=other.recent if other else None,
                                          peer_alignment={p.identity.sku: _aligned("competition", p.identity.model,
                                                                                  own_delta, _deltas(p.trends.get(name)))
                                                          for p in peers}, checks=checks))
    urgent = [c for c in channels if c.market and c.market.signal == "investigate"]
    priority = tuple(c.channel for c in sorted(urgent, key=lambda c: (c.market.revenue.gap, c.channel)))
    gaps = {c.channel: c.market.units.gap for c in channels if c.market and c.market.units.gap is not None
            and c.market.units.gap < 0}
    volume = tuple(k for k, gap in gaps.items() if gap == min(gaps.values()))
    snapshot.check_current()
    inputs = decision_inputs(snapshot, subject, position, study, channels)
    return Diagnosis(scope=subject.scope, version=subject.version, weekly_edition=subject.weekly_edition, own=subject,
                     investigate_channels=priority, largest_unit_gaps=volume,
                     business_review=action_priority(snapshot, subject, channels, inputs),
                     decision_inputs=inputs,
                     position=position, sibling=reference.identity if reference else None, peers=peers,
                     channels=channels, competitor_candidates=candidates,
                     summary=f"{subject.identity.brand or ''} {subject.identity.model} 分渠道核对前后四周，"
                             "市场项和相对项按前期固定组份额拆分。")


_SIGNALS = {
    "investigate": "量额份额均降，末周至少一项仍低于原基线，先查在售、库存、到手价和权益",
    "rebound": "近四周有份额回落，末周量额份额均已回到基线或以上，复查能否持续",
    "mixed": "末周至少一项份额低于前四周，回查最近一周的供货、在售和活动变化",
    "resilient": "四周和末周量额份额均不低于原基线，核实增长能否持续",
    "unknown": "可比基数不足，暂不判断恢复程度",
}


def _fmt(value, unit="", signed=False):
    if value is None:
        return "待核"
    return (f"{value:+,.2f}" if signed else f"{value:,.2f}") + unit


def _pct(value):
    return _fmt(value, "%", True)


def _amount(value):
    return f"{value / 10000:,.2f}万元" if value is not None and value >= 10000 else _fmt(value, "元")


def _count(value):
    return f"{value:,.0f}" if value == int(value) else f"{value:,}"


def _trend_text(t):
    r, w = t.recent, t.latest
    coverage = ""
    if None in (r.previous.units, r.previous.revenue, r.current.units, r.current.revenue):
        coverage = (f"前期、当期有销量记录的周数分别为{r.previous.reported_volume_weeks}/4、"
                    f"{r.current.reported_volume_weeks}/4，销额分别为{r.previous.reported_revenue_weeks}/4、"
                    f"{r.current.reported_revenue_weeks}/4。缺期指标不得补零或反推。")
    return (f"近13周对前13周销量{_pct(t.long_term.units_growth_pct)}。{coverage}"
            f"前期{r.previous.first_week}至{r.previous.last_week}→本期{r.current.first_week}至{r.current.last_week}，"
            f"销量{_fmt(r.previous.units)}→{_fmt(r.current.units)}台（{_pct(r.units_growth_pct)}），"
            f"销额{_amount(r.previous.revenue)}→{_amount(r.current.revenue)}（{_pct(r.revenue_growth_pct)}），"
            f"均价{_fmt(r.previous.average_cny)}→{_fmt(r.current.average_cny)}元。"
            f"末两周销量{_fmt(w.previous.units)}→{_fmt(w.current.units)}台（{_pct(w.units_growth_pct)}），"
            f"均价{_fmt(w.previous.average_cny)}→{_fmt(w.current.average_cny)}元。"
            f"末周占四周{_fmt(t.latest_units_weight_pct, '%')}。")


def _brand_text(brand, limit=2):
    if not brand:
        return ""
    body = (f"{brand.name}品类可比销额{_pct(brand.category_revenue_growth_pct)}，"
            f"销额份额{_fmt(brand.category_revenue_share_delta_pp, '个百分点', True)}。")
    if brand.product_decline_rank:
        body += (f"本款在品牌内按可比销额减少额排第{brand.product_decline_rank}，"
                 f"占全部减量款降额{_fmt(brand.decline_contribution_pct, '%')}。")
    fields = [f for f in brand.fields if f.brand_revenue_delta_pp is not None and f.product_revenue_delta_pp is not None]
    if fields:
        for field in sorted(fields, key=lambda f: (f.role != "核心选购因素", f.role != "重点比较因素",
                                                   f.brand_revenue_delta_pp, f.label))[:limit]:
            body += (f"{field.label}销额份额变动，品牌{_fmt(field.brand_revenue_delta_pp, '个百分点', True)}，"
                     f"本款{_fmt(field.product_revenue_delta_pp, '个百分点', True)}。")
        body += "战场有重叠。"
    return body


def _peer_text(data, channel):
    parts = []
    for p in data.peers:
        t = p.trends.get(channel.channel)
        label = "原榜对照" if p.relation == "published_rank" else "直接竞品"
        name = f"{label}{p.identity.brand or ''} {p.identity.model}（{p.identity.sku}）"
        if _deltas(t) is None:
            parts.append(f"{name}缺完整周记录。")
            continue
        aligned = channel.peer_alignment[p.identity.sku].status
        contrast = {"counterexample": "与本款有反向变化，优先对照。",
                    "supports": "与本款销量、销额均同向。",
                    "unknown": "本款缺可比记录，不判相对走势。",
                    "inconclusive": "部分指标持平。"}[aligned]
        dynamic = p.dynamics.get(channel.channel)
        if dynamic and dynamic.pressure == "watch":
            contrast += "最近三周均价差和销量差连续向对手有利方向变化，需复核。"
        if dynamic and dynamic.share_drift == "away_from_competitor":
            contrast += "同成员份额差连续向我方扩大。"
        parts.append(f"{name}销量{_fmt(t.previous.units)}→{_fmt(t.current.units)}台（{_pct(t.units_growth_pct)}），"
                     f"销额{_amount(t.previous.revenue)}→{_amount(t.current.revenue)}，"
                     f"均价{_fmt(t.previous.average_cny)}→{_fmt(t.current.average_cny)}元。{contrast}")
    return "".join(parts)


def review_window(week: str) -> tuple[str, ...]:
    end = monday(week)
    return tuple(f"{year % 100:02d}W{number:02d}" for year, number, _ in
                 ((end + timedelta(weeks=i)).isocalendar() for i in range(1, 5)))


def _channel_lines(data, c, row):
    t = data.own.channel_trends[c.channel]
    r, w = t.recent, t.latest
    if _deltas(r) is None:
        return [f"**{c.channel}**　前四周→近四周，销量有记录{r.previous.reported_volume_weeks}/4"
                f"→{r.current.reported_volume_weeks}/4周，销额有记录{r.previous.reported_revenue_weeks}/4"
                f"→{r.current.reported_revenue_weeks}/4周。缺周不能按零成交处理，先查报送与在售状态。"]
    m = c.market
    lines = [
        f"**{c.channel}**　{_SIGNALS[m.signal] if m else '市场可比样本不足，暂不判断份额'}。",
        f"- 近13周较前13周销量{_pct(t.long_term.units_growth_pct)}。近4周较前4周销量"
        f"{_count(r.previous.units)}→{_count(r.current.units)}台（{_pct(r.units_growth_pct)}），"
        f"销额{_amount(r.previous.revenue)}→{_amount(r.current.revenue)}（{_pct(r.revenue_growth_pct)}），"
        f"均价{_fmt(r.previous.average_cny)}→{_fmt(r.current.average_cny)}元。",
        f"- {w.previous.last_week}→{w.current.last_week}销量{_count(w.previous.units)}→{_count(w.current.units)}台"
        f"（{_pct(w.units_growth_pct)}），均价{_fmt(w.previous.average_cny)}→{_fmt(w.current.average_cny)}元，"
        f"末周占近4周{_fmt(t.latest_units_weight_pct, '%')}。",
    ]
    if m:
        name = data.position.product.market if data.position else None
        lines.append(f"- {name or '同市场'}固定{m.comparable_other_skus + 1}款，其他款销量{_pct(m.units.other_growth_pct)}。"
                     "份额依次为前4周、近4周、末周，差额按前4周份额折算。")
        for label, metric, unit, split in (("销量", m.units, "台", row.units), ("销额", m.revenue, "元", row.revenue)):
            gap = metric.gap
            if unit == "元" and gap is not None and abs(gap) >= 10000:
                gap, unit = gap / 10000, "万元"
            shares = "→".join(_fmt(v, "%") for v in
                              (metric.previous_share_pct, metric.current_share_pct, metric.latest_share_pct))
            state = {"below": "末周仍低于前4周", "restored": "末周已回到前4周水平或以上",
                     "above_or_equal": "末周不低于前4周", "unknown": "基线待核"}[metric.recovery]
            lines.append(f"- {label}份额{shares}，四周变化{_fmt(metric.delta_pp, '个百分点', True)}，"
                         f"市场项{_fmt(split.market_delta, split.unit, True)}，相对差额{_fmt(gap, unit, True)}，{state}。")
    if c.brand:
        lines.append("- " + _brand_text(c.brand, limit=1))
    if c.sibling:
        lines.append(f"- 同门{data.sibling.model}同期销量{_pct(c.sibling.units_growth_pct)}，"
                     f"销额{_pct(c.sibling.revenue_growth_pct)}。")
    for peer in data.peers:
        change = peer.trends.get(c.channel)
        dynamic = peer.dynamics.get(c.channel)
        watch = dynamic and dynamic.pressure == "watch"
        if not watch and _deltas(change) is None:
            continue
        role = "原榜对照" if peer.relation == "published_rank" else "直接竞品"
        note = {"counterexample": "量或额与本款反向，值得核查", "supports": "量额与本款同向",
                "inconclusive": "有指标持平", "unknown": "方向待核"}[c.peer_alignment[peer.identity.sku].status]
        name = f"- {role}{peer.identity.brand or ''} {peer.identity.model}"
        fact = (f" 近4周销量{_pct(change.units_growth_pct)}，均价{_fmt(change.previous.average_cny)}→"
                f"{_fmt(change.current.average_cny)}元，{note}。" if _deltas(change) is not None else " 四周缺记录。")
        if watch:
            fact += "最近三周均价差和销量差连续向对手有利方向变化，复核实际权益与可售状态。"
        lines.append(name + fact)
    return lines


def _manager_report(data: DiagnosisReport) -> str:
    lines = [data.summary, *(f.detail for f in data.report.findings[:3])]
    if data.channels:
        r = data.channels[0].own
        lines.append(f"前4周 {r.previous.first_week}–{r.previous.last_week}，近4周 "
                     f"{r.current.first_week}–{r.current.last_week}。分渠道比较。")
    for c, row in zip(data.channels, data.assessment.channels, strict=True):
        lines.append("\n".join(_channel_lines(data, c, row)))
        if _deltas(c.own) is not None:
            lines.append("".join(check.detail for check in c.checks if check.factor in ("competition", "own_price")
                                 or check.factor == "sibling" and data.sibling))
    if any(_deltas(c.own) is not None for c in data.channels):
        lines.extend(data.gaps)
        lines.append(data.report.focus)
    else:
        lines.append("可比成交不足，暂停判断增减、市场影响及调价，补齐缺周后再比较。")
    lines.append("你可能还想问\n" + "\n".join(f"{i}. {q.question}" for i, q in enumerate(data.follow_ups, 1)))
    return "\n\n".join(lines)


def _counter(data, c):
    checks = {r.factor: r for r in c.checks}
    if _deltas(c.own) is None:
        return "本款两期量额未齐，不判断同向或反向，先核报送和在售状态。"
    pieces = [checks["market"].detail]
    if data.sibling:
        pieces.append(data.sibling.model + "，" + checks["sibling"].detail)
        if _deltas(c.sibling) is not None:
            pieces.append(f"同门销量{_pct(c.sibling.units_growth_pct)}，销额{_pct(c.sibling.revenue_growth_pct)}。")
    pieces.append(f"本款成交均价{_fmt(c.own.previous.average_cny)}→{_fmt(c.own.current.average_cny)}元。")
    pieces.append(checks["own_price"].detail)
    pieces.append(checks["competition"].detail)
    pieces.append(_peer_text(data, c))
    return "".join(pieces)


def diagnosis_report(data: Diagnosis, query: Options) -> DiagnosisReport:
    writer = Writer()
    result = diagnostic_findings(data)
    reviewed = ReviewedDiagnosis(**dict(data), assessment=result)
    writer.gaps.extend(result.limitations)
    main = [writer.add(label, headline(reviewed, key), "/assessment/" + key + "_order",
                       "各渠道固定名单的负差额，保留并列", "conditional")
            for label, key in (("保销量", "units"), ("保销额", "revenue"))]
    now = urgency(result)
    immediate = writer.add("当下核查", now, "/assessment/channels", "四周及末周对前四周份额", "conditional")
    splits, counters = {}, {}
    for i, (c, row) in enumerate(zip(data.channels, result.channels, strict=True)):
        splits[c.channel] = []
        for label, key in (("销量拆分", "units"), ("销额拆分", "revenue")):
            detail = split_text(c, row, key)
            confidence = "conditional" if getattr(row, key).status == "comparable" else "coverage"
            ref = writer.add(c.channel + label, detail, f"/assessment/channels/{i}/{key}",
                             "本款周成交与同版基础市场", confidence)
            splits[c.channel].append((detail, ref))
        counter = _counter(data, c)
        ref = writer.add(c.channel + "反例与核查", counter, f"/channels/{i}", "同渠道量价与同门竞品对照", "conditional")
        counters[c.channel] = (counter, ref)
    for i, c in enumerate(data.channels):
        pointer = c.channel.replace("~", "~0").replace("/", "~1")
        writer.add(c.channel + "成交", _trend_text(data.own.channel_trends[c.channel]),
                   f"/own/channel_trends/{pointer}", "周成交与覆盖")
        if c.brand and _deltas(c.own) is not None:
            writer.add(c.channel + "品牌", _brand_text(c.brand), f"/channels/{i}/brand",
                       "品类及战场可比销额", "conditional")
    if plan := data.business_review:
        for label, key in (("下周只做一件事", "choice"), ("取舍依据", "basis"), ("怎么验证", "verify")):
            writer.add(label, getattr(plan, key), "/business_review/" + key, "同渠道成交、市场及厂家资料", "conditional")
        for i, item in enumerate(plan.watch.channels):
            writer.add(item.channel + "重点跟踪", item.detail, f"/business_review/watch/channels/{i}",
                       "主要跟踪款同期成交，不推断转单", "conditional")
    complete = [c.channel for c in data.channels if _deltas(c.own) is not None]
    if complete:
        target = next((c.channel for c in result.channels if c.signal == "investigate"), None)
        target = target or next((c.channel for c in result.channels if c.signal == "mixed"), None)
        target = target or next((c.channel for c in result.channels if c.signal == "rebound"), None) or complete[0]
        detail, ref = counters[target]
        focus = ("先核对同一链接的在售、库存、到手价和活动权益。成交均价不能证明实际优惠或转单，现有成交不能单独支持调价。"
                 "下一完整周沿用同渠道同名单，量额份额均回到前四周基线或以上则跟踪，任一项低于基线时重查。")
        if not any(r.signal != "unknown" for r in result.channels):
            focus = "先补齐同市场固定名单和有效分母，恢复程度待核。" + focus
        questions = (
            answer(f"{target}的市场变化能解释多少？", "".join(t for t, _ in splits[target]),
                   *(r for _, r in splits[target])),
            answer(f"{target}还有哪些反例或缺口？", detail + "同向不能确定原因，反向也不能证明转单。", ref),
            answer("下一周看什么，何时重查？", now + focus, immediate, *main),
        )
    else:
        focus = "先逐渠道核对报送范围、缺周和在售状态，补齐后重算。"
        questions = (
            answer("哪些渠道的成交覆盖不全？", now, immediate),
            answer("缺少的记录能当成没有成交吗？", "不能。应核实是否有报送、是否在售以及是否明确记录零成交。", immediate),
            answer("何时可以重新判断经营变化？", "前后各四周量额完整后再比较，同市场份额还需要同渠道可比机型。", *main),
        )
    return DiagnosisReport(**dict(reviewed), **writer.finish(
        reviewed, data.own.identity.model + " 单品经营诊断", "按渠道独立比较相邻等长窗口，未做同比。", focus, questions, query))
