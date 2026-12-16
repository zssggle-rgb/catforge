"""Select first-layer findings from authorized observations, before choosing follow-ups."""

from dataclasses import dataclass
from typing import Literal

from .brief import Finding, Writer
from .layer_one import LayerOne, _lead, _move, _qty
from .product_evidence import position
from .retail import Series


Rule = Literal[
    "conditions",
    "performance",
    "pair_units",
    "sample",
    "channel",
    "unit_price",
    "pair_channel",
    "pair_price",
    "product_focus",
]


class SummaryItem(Finding):
    rule: Rule


@dataclass(frozen=True)
class Candidate:
    rule: Rule
    label: str
    detail: str
    paths: tuple[str, ...]
    priority: int


def _product(info):
    """Quote only aligned topics, never infer a missing feature from an unlinked slot."""
    if info.other:
        if not info.axes:
            return
        axis = min(
            info.axes,
            key=lambda a: (
                not (a.own.ranks and a.other.ranks),
                a.own.role == a.other.role,
                a.own.ranks == a.other.ranks,
                a.axis,
            ),
        )
        a, b = axis.own, axis.other
        dates = "、".join(" / ".join(s.periods) or "待核" for s in (info.own, info.other))
        if a.ranks and b.ranks:
            text = (
                f"“{a.factor}”在我品商详排第 {a.ranks[0]} 项（{a.role}），"
                f"在竞品排第 {b.ranks[0]} 项（{b.role}）。"
            )
        else:
            text = f"围绕“{a.factor}”，我品列为{a.role}（{position(a)}），竞品列为{b.role}（{position(b)}）。"
        text += f"双方资料期依次为 {dates}，仅比较所见版本。"
    else:
        story = info.own
        core = [t for t in story.topics if t.role.startswith("核心")]
        if not core:
            return
        topic = min(core, key=lambda t: (t.status != "outside_ranked_copy", t.number))
        dates = " / ".join(story.periods) or "资料期待核"
        text = f"按 {dates} 资料，“{topic.factor}”是核心选购问题（{position(topic)}）。"
        ranked = sorted(
            (t.ranks[0], t.factor) for t in story.topics if t.ranks and t.ranks[0] <= 3 and t != topic
        )
        if ranked:
            text += "商详中，" + "、".join(f"第 {n} 项涉及“{name}”" for n, name in ranked[:2]) + "。"
    yield Candidate("product_focus", "产品表达", text, ("/layer1/products",), 3)


def _sample(layer):
    rows = []
    for row in layer.sample.comparable:
        if row.weeks != layer.weeks[-2:] or row.members < 2:
            continue
        for who, side in (("我品", row.own), ("竞品", row.other)):
            if not side or side.direction != "opposite":
                continue
            diff = side.units[1] - side.units[0]
            total = row.sample_units[1] - row.sample_units[0]
            text = f"{row.channel} {row.members} 款合计{_move(total)}，{who}{_move(diff)}"
            rows.append((-abs(diff), row.channel, text))
    if rows:
        text = f"{' 至 '.join(layer.weeks[-2:])}，只看两周均有记录的授权型号，"
        text += "。".join(note for _, _, note in sorted(rows)[:2]) + "。"
        yield Candidate("sample", "与固定样本反向", text, ("/layer1/sample/comparable",), 5)


def _performance(layer, series):
    if not series.totals or not layer.weeks or series.totals[-1].week != layer.weeks[-1]:
        return
    p = series.totals[-1]
    if p.units is None or p.missing_channels or series.channels.keys() != set(layer.channels):
        return
    text = f"{p.week} 销量 {_qty(p.units)} 台"
    if p.change_units is not None:
        text += f"，比前周{_move(p.change_units)}"
        if p.growth_rate is not None:
            text += f"（环比 {p.growth_rate:+.2f}%）"
        else:
            text += "（前周为零，不计算增长率）"
    paths = ("/own/retail/totals",)
    if p.average_cny is not None:
        text += f"，成交均价 {p.average_cny:,.2f} 元"
        if layer.own.split and layer.own.split.change_cny:
            text += f"（{_price_move(layer.own.split.change_cny)}）"
            paths += ("/layer1/own/split",)
    if p.revenue is not None:
        text += f"，销额 {p.revenue:,.2f} 元"
    yield Candidate("performance", "本周表现", text + "。", paths, 1)

    side = layer.own
    rows = side.distribution
    if len(rows) < 2 or side.change_units is None or any(r.change_units is None for r in rows):
        return
    moves = sorted(rows, key=lambda r: (-abs(r.change_units), r.channel))
    if not moves[0].change_units:
        return
    opposing = any(r.change_units * moves[0].change_units < 0 for r in rows)
    if opposing:
        positive = next(r for r in moves if r.change_units > 0)
        negative = next(r for r in moves if r.change_units < 0)
        text = f"{positive.channel}{_move(positive.change_units)}，{negative.channel}{_move(negative.change_units)}，各渠道增减相抵后合计{_move(side.change_units)}。"
    else:
        tied = [r.channel for r in moves if r.change_units == moves[0].change_units]
        if len(tied) > 1:
            text = f"{'、'.join(tied)}并列变化最大，各{_move(moves[0].change_units)}。"
        else:
            top = moves[0]
            if top.net_contribution_pct is not None and top.net_contribution_pct > 50:
                kind = "增量" if side.change_units > 0 else "减量"
                text = f"{top.channel}占本周{kind}的 {top.net_contribution_pct:.2f}%。"
            else:
                text = f"{top.channel}变化最大，{_move(top.change_units)}。"
    yield Candidate("channel", "渠道变化", text, ("/layer1/own/distribution",), 4 if opposing else 7)

    split = side.split
    if split and split.mix is not None and split.within * split.mix < 0:
        first, second = ("拉低", "推高") if split.within < 0 else ("推高", "拉低")
        text = f"渠道内价格变化{first}了合计均价，销量构成变化则{second}了均价。"
        yield Candidate("unit_price", "均价分解", text, ("/layer1/own/split",), 8)


def _price_move(value):
    return f"{'上升' if value > 0 else '下降'} {abs(value):,.2f} 元"


def _cheaper(gap):
    return "两款同价" if not gap else f"{'竞品' if gap < 0 else '我品'}便宜 {abs(gap):,.2f} 元"


def _gap_text(before, after, change):
    if before * after <= 0 and before != after:
        return f"从{_cheaper(before)}变为{_cheaper(after)}"
    if not change or before == after:
        return f"{_cheaper(after)}，价差按分计持平"
    wider = (change > 0) == (after > 0)
    return f"{_cheaper(after)}，价差{'扩大' if wider else '收窄'} {abs(change):,.2f} 元"


def _prices(layer):
    gap = layer.price_gap
    if not gap:
        return
    scope = "各渠道合计" if len(layer.pair) > 1 else layer.channels[0]
    text = (
        f"{layer.weeks[-1]} {scope}，" + _gap_text(gap.previous_cny, gap.current_cny, gap.change_cny) + "。"
    )
    paths = ("/layer1/price_gap",)
    movements = []
    for p in layer.pair:
        a, b = (w.other_minus_own_cny for w in p.weeks[-2:])
        if a is None or b is None:
            continue
        movements.append((abs(b) - abs(a), p.channel, a, b))
    divergent = any(v[0] < 0 for v in movements) and any(v[0] > 0 for v in movements)
    if divergent:
        for delta, channel, a, b in (min(movements), max(movements)):
            if a * b <= 0:
                text += channel + _gap_text(a, b, b - a) + "。"
            else:
                text += f"{channel}价差{'扩大' if delta > 0 else '收窄'} {abs(delta):,.2f} 元。"
        paths += ("/layer1/pair",)
    yield Candidate("pair_price", "成交价差", text, paths, 2 if divergent else 6)


def _pair(layer):
    result = layer.aggregate
    path = "/layer1/aggregate"
    if len(layer.pair) == 1:
        result, path = layer.pair[0], "/layer1/pair/0"
    if result and result.units:
        change = result.units
        time = " 至 ".join(result.comparison_weeks)
        text = f"{time}，我品从{_lead(change.before)}变为{_lead(change.after)}。"
        if not change.net_change:
            text = (
                f"{time}，两周均为我品{_lead(change.after)}。"
                if change.after
                else f"{time}，两周销量均持平。"
            )
        if change.before * change.after < 0:
            text += "我品反超竞品。" if change.after > 0 else "竞品反超我品。"
        elif change.before and not change.after:
            text += "双方销量追平。"
        yield Candidate("pair_units", "销量对比", text, (path,), 1)
        if len(layer.pair) > 1 and all(p.units for p in layer.pair):
            moves = sorted(
                ((p.units.net_change, p.channel) for p in layer.pair), key=lambda v: (-abs(v[0]), v[1])
            )
            if moves[0][0] and sum(v for v, _ in moves) == change.net_change:
                selected = [moves[0], next((p for p in moves if p[0] * moves[0][0] < 0), moves[1])]
                if change.before >= 0 and change.after > change.before and all(v >= 0 for v, _ in moves):
                    text = (
                        f"领先扩大 {_qty(change.net_change)} 台，其中"
                        + "，".join(c + _move(v) for v, c in selected)
                        + "。"
                    )
                else:
                    text = (
                        "按我品减竞品计算，销量差在" + "，在".join(c + _move(v) for v, c in selected) + "。"
                    )
                yield Candidate(
                    "pair_channel", "分渠道销量差", text, ("/layer1/pair", "/layer1/aggregate"), 4
                )
    yield from _prices(layer)


def summary_items(w: Writer, layer: LayerOne, series: Series) -> tuple[SummaryItem, ...]:
    """Select at most four independent findings. Quote the requested constraint first."""
    items = []
    condition = next((f for f in w.findings if f.label == "入选条件"), None)
    if condition:
        items.append(SummaryItem(rule="conditions", **condition.model_dump()))
    candidates = list(_pair(layer) if layer.other else _performance(layer, series))
    if layer.other and not any(x.rule == "pair_units" for x in candidates) and layer.weeks:
        observed = [
            f for f in w.findings if f.label == "竞品对照" and f.detail.startswith(layer.weeks[-1] + " ")
        ]
        if observed:
            items.append(
                SummaryItem(
                    rule="pair_units",
                    label="共同周成交",
                    confidence="observed",
                    detail="".join(f.detail for f in observed[:2]),
                    evidence_refs=tuple(ref for f in observed[:2] for ref in f.evidence_refs),
                )
            )
    candidates.extend(_sample(layer))
    candidates.extend(_product(layer.products))
    chosen = sorted(candidates, key=lambda item: item.priority)[: 4 - len(items)]
    # End with the product perspective, regardless of its priority for inclusion.
    for item in sorted(chosen, key=lambda x: (x.rule == "product_focus", x.priority)):
        refs = tuple(w.cite(item.detail, path, item.label) for path in item.paths)
        items.append(
            SummaryItem(
                rule=item.rule,
                label=item.label,
                detail=item.detail,
                evidence_refs=refs,
                confidence="conditional" if item.rule == "product_focus" else "observed",
            )
        )
    return tuple(items)


def offer_details(pool, report):
    """Drill into the denominator or the two contributions behind a visible change."""
    for item in report.summary_items:
        if not pool.contains(item.detail):
            continue
        pool.visible_rules.add(item.rule)
        layer = report.layer1
        if item.rule == "channel":
            top = max(layer.own.distribution, key=lambda x: abs(x.change_units))
            pct = top.net_contribution_pct
            if top.share_pct is None or pct is None or not pool.covers_share(top.channel, f"{pct:.2f}"):
                continue
            kind = "增量" if top.change_units > 0 else "减量"
            detail = (
                f"{top.channel}占本周{kind}的 {pct:.2f}%，占当周销量的 {top.share_pct:.2f}%。"
                "前者按两周的销量变化计算，后者按当周销量计算。"
            )
            pool.offer(
                "channel_level",
                3,
                f"{top.channel}占本周销量的比例，和它占{kind}的比例一样吗？",
                detail,
                *item.evidence_refs,
                anchors=(top.channel,),
            )
        if item.rule == "pair_channel":
            change = layer.aggregate.units
            detail = (
                f"我品从{_lead(change.before)}变为{_lead(change.after)}。"
                f"我品{_move(change.own_change)}，竞品{_move(change.other_change)}。"
                f"我品减竞品的销量差变化 {'+' if change.net_change > 0 else ''}{_qty(change.net_change)} 台。销量差不能证明订单转移。"
            )
            ref = next(i for i in report.summary_items if i.rule == "pair_units")
            pool.offer(
                "pair_contribution",
                2,
                "销量差的变化中，两款各自多卖或少卖了多少台？",
                detail,
                *ref.evidence_refs,
                anchors=("销量", "台"),
            )
