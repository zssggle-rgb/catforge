"""Versioned decision briefs. Agent choices may add context, never suppress the countercase."""
from collections import Counter, defaultdict
from typing import Literal

from .brief import Answer
from .catalog import ProductScope, Record, Text, canonical_hash
from .categories import RoutingError
from .identity import candidates
from .manager_brief import name, period
from .operating_findings import direction
from .operating_language import (actual, before_after, brand_note, competition, gap_text, history, outlook, performance,
                                 price_story, quote_note, recovery, volumes, weekly)
from .operating_study import Events, Study, fingerprint, pair_priority, priority, study

Focus = Literal["review", "recovery", "revenue", "units", "learning", "prices", "offers", "impact"]


class Section(Record):
    label: Text
    body: Text
    evidence_refs: tuple[Text, ...]
    importance: str | None = None
    timing: str | None = None


class ManagerDecision(Record):
    method_version: Literal["1.3"] = "1.3"
    compact: Literal[True] = True
    question_id: Literal["BA-05", "CR-07"]
    scope: ProductScope
    category_code: Text
    version: Text
    weekly_version: str | None
    analysis_id: Text
    subjects: tuple[Text, ...]
    focus: Focus
    confidence: Literal["conditional"] = "conditional"
    headline: Text
    sections: tuple[Section, ...]
    options: tuple[Section, ...]
    next_checks: tuple[Text, ...]
    follow_ups: tuple[Answer, ...]
    evidence_paths: dict[Text, Text]
    records: tuple[Study, ...] | None
    events: Events | None
    manager_report: Text
    reply: Answer | None
    selection_hint: str = ""

    def text(self):
        if self.reply:
            return self.reply.answer
        return self.manager_report + ("\n\n" + self.selection_hint if self.selection_hint else "")


def selection_hint(options, suggestions, follow):
    def labels(values):
        return " ".join(f"{i+1}.{s}" for i, s in enumerate(values))
    supplement = "0.不补充 " + labels([o.label for o in options]) if options else "只有0可选，第一位填0"
    return ("内部选项。请只回复 PICK 加三个空格分隔的序号，依次为补充、建议、首个追问。"
            "补充 " + supplement + " 建议 " + labels(suggestions)
            + " 追问 " + ("末位必须选1至" + str(len(follow)) + "中的一个 " + labels(
                [a.question for a in follow]) if follow else "0.无"))


def unique(snapshot, field, value):
    found = candidates({snapshot.scope.category_code: snapshot}, field, value, "model")
    if len(found) != 1:
        raise RoutingError("请指定同品类已授权的完整型号，不能自行选款或跨品类比较。")
    return found[0].sku


def _rank(item, focus, peer=None):
    signals = [p for p in item.pairs if p.peer.sku == peer and p.choice]
    rows = sorted(item.channels, key=lambda c: priority(c, focus))
    if focus in ("prices", "impact", "learning"):
        if not peer:
            signals = [p for p in item.pairs if p.choice and p.prices]
        signals.sort(key=lambda p: pair_priority(p, focus))
        if signals:
            rows.sort(key=lambda c: c.name != signals[0].channel)
    return rows


def _event_lines(records, peer=None):
    # One competitor growth event per SKU/channel, even when linked to multiple own SKUs.
    groups = defaultdict(list)
    for r in records:
        for pair in r.pairs:
            if pair.choice and pair.peer.sku != peer and pair.gain and pair.gain > 0:
                groups[pair.peer.sku, pair.channel].append((r, pair))
    for group in sorted(groups.values(), key=lambda g: (-len(g), -g[0][1].gain, g[0][1].peer.sku)):
        pair = group[0][1]
        a = pair.facts.competitor.recent
        models = "、".join(name(r.identity) for r, _ in group)
        price = a.average_change_cny
        yield (f"{pair.channel}的{name(pair.peer)}从{a.previous.units:,.0f}台增至{a.current.units:,.0f}台，"
               f"成交均价{direction(price)}，与{models}有选购关联。不能据此认定转单。")


def _risk_order(item, focus, peer):
    rows = _rank(item, focus, peer)
    signals = [p for p in item.pairs if p.peer.sku == peer and p.choice]
    return (bool(peer and not signals), bool(peer and not any(p.pressure == "watch" for p in signals)),
            not rows, priority(rows[0], focus) if rows else ())


def _pair_set(item, peer, focus):
    allowed = [p for p in item.pairs if (p.peer.sku == peer if peer else p.choice)]
    if not allowed:
        return []
    first = min(allowed, key=lambda p: pair_priority(p, focus)).peer.sku
    return sorted((p for p in item.pairs if p.peer.sku == first),
                  key=lambda p: pair_priority(p, focus))


def _other_models(item, row, peer):
    """Contrast independently observed paths, including same-size opposite examples."""
    options = [p for p in item.pairs if p.channel == row.name and p.choice and p.peer.sku != peer
               and p.gain is not None]
    if not options:
        return ""
    high = max(options, key=lambda p: p.gain)
    low = min(options, key=lambda p: p.gain)
    selected = [high, low] if low.gain < 0 < high.gain else [max(options, key=lambda p: abs(p.gain))]
    return row.name + "的选购关联款分别观察。" + "".join(
        name(p.peer) + "销量" + before_after(p.facts.competitor.recent) + "。" for p in selected
    ) + "仅为选购关联，不能据此认定转单。"


def _summary(item, main):
    if main.significance == "机会":
        candidates = _pair_set(item, None, "learning")
        if candidates and candidates[0].prices and candidates[0].prices.reversed:
            pair = candidates[0]
            same = next(c for c in item.channels if c.name == pair.channel)
            if same.significance == "机会":
                return outlook(same) + performance(same) + price_story(pair) + "成交均价不能证明主动调价。"
        return outlook(main) + performance(main)
    return outlook(main) + gap_text(main) + volumes(main)


def primary(item, focus, peer, reverse=False):
    rows = _rank(item, focus, peer)
    pairs = _pair_set(item, peer, focus)
    if not rows:
        return ("本次没有可用的成交窗口。" if focus != "offers" else quote_note(item)), [item.price_note]
    first = rows[0]
    details = []
    if focus == "offers":
        return quote_note(item), []
    if focus in ("prices", "learning"):
        if pairs:
            first = next(c for c in rows if c.name == pairs[0].channel)
        lines = [price_story(p) for p in pairs] or ["没有可用的关联对手价格对照。"]
        if focus == "learning":
            lines.insert(0, outlook(first) + "仅凭成交不能验证调价效果或建议照搬。")
        elif reverse:
            lines.insert(0, "成交价差不能作为立即跟价的依据。")
        if focus == "prices" and pairs and all(p.prices for p in pairs):
            lower = [p.channel for p in pairs if p.prices.current < 0]
            lines.insert(0, ("近四周我品均价较低的渠道是" + "、".join(lower) if lower else
                             "所查渠道近四周我品均价均不低于对手") + "。")
        if focus == "learning":
            lines.extend((performance(first), recovery(first), volumes(first)))
        if pairs:
            lines.append("成交均价不能证明主动调价。")
        if focus == "prices" and reverse:
            lines.append("还需核实成本及双方成交权益。")
    elif focus == "impact":
        if not pairs:
            return "本版没有足够的关联依据，无法判断是否受到冲击。", []
        first = next(c for c in rows if c.name == pairs[0].channel)
        p = pairs[0]
        lines = ["不能据此确认或排除转单。", competition(p), outlook(first), recovery(first)]
        if not p.choice:
            lines.insert(0, "该渠道没有已核实的选购关联。")
        for other in pairs[1:]:
            if other.pressure == "unavailable" or other.gain is None:
                lines.append(f"{other.channel}缺完整对照，不能判断该渠道。")
            else:
                lines.append(competition(other))
    elif focus in ("revenue", "units"):
        lines = [actual(first, focus), gap_text(first, focus)]
    else:
        lines = [outlook(first), volumes(first), recovery(first), gap_text(first)]
        if focus == "review":
            lines.insert(1, performance(first))
        if first.trend.latest_units_weight_pct is not None and first.trend.latest_units_weight_pct > 50:
            lines.append("末周贡献超过一半，单周表现不足以确认趋势。")
    for row in rows:
        if row != first and focus not in ("prices", "impact"):
            if focus in ("revenue", "units"):
                lines.append(actual(row, focus) + gap_text(row, focus))
            elif focus != "learning":
                lines.append(outlook(row).removeprefix("先查") +
                             (performance(row) if focus == "review" else "") +
                             (gap_text(row) if row.market else ""))
        details.append(performance(row) + actual(row, "revenue") + recovery(row) + weekly(row))
    return "".join(lines), details


def checks(focus, row):
    if focus == "offers":
        return ("建议先核实同链接可购状态、库存、活动权益和最新采样时间。",)
    if not row or row.significance == "补证":
        return ("建议先核实缺报周与可比机型范围，再判断变化。",)
    next_week = "建议下一完整周用相同机型范围复查销量和销额份额，仍低于前期再核实在售与权益。"
    verify = f"建议核对{row.name}末周与此前三周的库存、在售和到手权益差异，份额均恢复后转为跟踪。"
    if focus in ("prices", "learning"):
        return ("建议先查双方成交条件及权益变化，下一完整周再核对价差与份额是否同时保持。",
                "建议先分渠道查双方可售商品和促销权益，下一完整周复查成交价差。")
    if focus == "impact":
        return ("建议下一完整周复查双方份额，若我方再次回落且对手走强，再核对双方活动条件。", next_week)
    if row.significance == "机会":
        return ("建议复盘该渠道在售与成交条件，下一完整周核对销量和销额份额能否保持。",)
    return (verify,) if row.significance == "核查" else (next_week,)


def make_decision(snapshot, q, reverse):
    focus = q.focus
    if reverse:
        peer = q.competitor
        own = tuple(unique(snapshot, "own", x) for x in q.own_skus or ())
        channel = q.trade_channel
    else:
        peer = unique(snapshot, "competitor", q.reference_model) if q.reference_model else None
        own = (q.own,) + tuple(unique(snapshot, "own", x) for x in q.other_own)
        channel = q.channel
    if len(set(own)) != len(own):
        raise RoutingError("请勿重复提交同一型号。")
    if q.version and q.version != snapshot.version:
        raise RoutingError("研究版本已切换，请重新查询。")
    records, actions = study(snapshot, own, peer, reverse=reverse, channel=channel,
                             top_n=q.top_n if reverse else 10)
    ordered = tuple(sorted(records, key=lambda x: (_risk_order(x, focus, peer), x.identity.sku)))
    paths = {fingerprint(r): f"/records/{i}" for i, r in enumerate(ordered)}
    if actions:
        paths[fingerprint(actions)] = "/events"
    refs = tuple(paths)
    subjects = [r.identity.model for r in ordered]
    if peer:
        subjects.append(snapshot.catalog.products[peer].model)
    version = snapshot.version
    analysis = canonical_hash([version, focus, channel, refs, subjects, reverse])
    sections, answers, options = [], [], []
    row = None
    alternatives = list(_event_lines(ordered, peer))

    def ask(title, body, evidence=refs):
        if body and len(body) <= 1200 and all(a.question != title for a in answers):
            answers.append(Answer(question=title, answer=body, evidence_refs=evidence))

    if not ordered:
        lead = "本次授权范围没有命中可核对的关联机型，不能据此排除竞争。"
    else:
        first = ordered[0]
        ranked = _rank(first, focus, peer)
        row = ranked[0] if ranked else None
        lead = ""
        if actions:
            lead = name(actions.competitor) + "｜"
        elif len(ordered) > 1 and row:
            tied = [name(x.identity) for x in ordered if _risk_order(x, focus, peer) == _risk_order(first, focus, peer)]
            verb = "并列关注" if len(tied) > 1 else "先看"
            lead = f"本次{len(ordered)}款，{verb}{'、'.join(tied)}。"
        if row:
            lead += period(row.trend.recent) + "，分渠道观察。"
        else:
            lead += "缺完整周成交窗口。"
        for i, item in enumerate(ordered):
            body, details = primary(item, focus, peer, reverse)
            item_rows = _rank(item, focus, peer)
            main = item_rows[0] if item_rows else None
            if len(ordered) > 1 and main and not peer and focus == "review":
                body = _summary(item, main)
            if len(ordered) > 1 and main and focus == "learning" and main.significance != "机会":
                body = outlook(main) + "暂无足够依据作为可复制经验。"
            evidence = (fingerprint(item),) + ((fingerprint(actions),) if actions else ())
            sections.append(Section(label=name(item.identity), body=body, evidence_refs=evidence,
                                    importance=main.significance if main and focus != "offers" else "补证",
                                    timing=main.timing if main and focus != "offers" else "时限未知"))
            if i == 0 and row:
                pairs = _pair_set(first, peer, focus)
                if focus == "impact" and pairs:
                    ask("双方的成交价差是怎样形成的？", price_story(pairs[0]) + "成交均价不能证明主动调价。", evidence)
                if focus in ("learning", "prices") and pairs:
                    ask("对手实际卖得怎么样？", competition(pairs[0]), evidence)
                if focus == "recovery":
                    ask("同渠道的关联对手表现一致吗？", _other_models(item, row, peer), evidence)
                if focus == "learning" and len(details) > 1:
                    ask("另一个渠道的相对位置怎么样？", details[1], evidence)
                ask(f"{row.name}四周分别卖了多少台？", weekly(row), evidence)
                ask("品牌整体的表现怎样？", brand_note(row), evidence)
                if focus != "offers":
                    ask("监测到的店铺报价能代表现在的价格吗？", quote_note(first), evidence)
                if len(details) > 1 and focus != "learning":
                    ask("其他渠道的销量和份额呢？", details[1], evidence)
                if details and focus != "offers":
                    options.append(Section(label="长期与峰值对照", body=history(row), evidence_refs=evidence))
                if focus in ("prices", "revenue", "recovery") and details and performance(row):
                    options.append(Section(label="销量与市场对照", body=performance(row), evidence_refs=evidence))
    if actions:
        pairs = [p for x in ordered for p in x.pairs if p.peer.sku == peer]
        states = Counter(p.pressure for p in pairs)
        count = sum(any(p.choice and p.peer.sku == peer for p in item.pairs) for item in ordered)
        note = (f"所查{len(ordered)}款中{count}款在所查渠道有选购依据。最近三周按型号对与渠道共{len(pairs)}组，"
                f"连续压力{states['watch']}组，未触发{states['no_sustained_signal']}组，缺报{states['unavailable']}组。")
        sections.append(Section(label="比较范围", body=note, evidence_refs=refs))
        if actions.changes:
            sections.append(Section(label="动作时间", body="。".join(actions.changes), evidence_refs=refs))
        ask("对手的链接报价如何变化？", quote_note(actions))
    if alternatives and focus in ("review", "impact"):
        note = alternatives[0] + f"共{len(alternatives)}组关联对手与渠道放量。"
        sections.append(Section(label="另需跟踪", body=note, evidence_refs=refs))
    if alternatives and not any(s.label == "另需跟踪" for s in sections):
        ask("还有哪些关联对手在放量？", " ".join(alternatives[:3]))
    if not options:
        options.append(Section(label="范围", body="仅限本次可核对范围，缺报不等于零。", evidence_refs=refs))
    report = "\n\n".join([lead] + [x.label + "　" + x.body for x in sections])
    suggestions = checks(focus, row)
    follow = tuple(answers[:3])
    reply = None
    if q.follow_up:
        reply = next((a for a in follow if a.question == q.follow_up.question), None)
        if not q.version or q.follow_up.analysis_id != analysis or not reply:
            raise RoutingError("追问须来自同版本、同题、同型号及同一份研究。")
    hint = selection_hint(options, suggestions, follow) if q.plan and not reply else ""
    return ManagerDecision(scope=snapshot.scope, version=version, category_code=snapshot.scope.category_code,
                           weekly_version=snapshot.weekly_edition.version if snapshot.weekly_edition else None,
                           analysis_id=analysis, question_id="CR-07" if reverse else "BA-05",
                           subjects=subjects, focus=focus, headline=lead, sections=sections, options=options,
                           next_checks=suggestions, follow_ups=follow, evidence_paths=paths, manager_report=report,
                           events=actions if q.with_evidence else None, records=ordered if q.with_evidence else None,
                           reply=reply, selection_hint=hint)
