"""Small, deterministic reading views. Full results remain the canonical evidence."""
from dataclasses import dataclass
from typing import Literal

from .brief import Answer, Presentation
from .catalog import Record, Text
from .categories import RoutingError


# Only a next check is delegated to the agent. Its choice does not change the facts.
CHECKS = {
    "CR-05": ("建议核对双向选购条件与未覆盖的榜单。", "建议按使用场景复核能否相互替代。"),
    "BA-05": ("建议核对缺报周、在售情况和活动权益。", "建议分渠道追踪下周销量与成交均价。"),
    "PR-05": ("建议核对标称性能的测试条件。", "建议回看厂家规格和功能启用前提。"),
    "CI-04": ("建议以实际访谈验证购买动机。", "建议按选购问题逐项核对产品回应。"),
    "CR-06": ("建议优先核对双方可比的选购条件。", "建议按同渠道同周期跟踪成交差距。"),
}


class ManagerBrief(Record):
    compact: Literal[True] = True
    question_id: Literal["PR-05", "CI-04", "BA-05", "CR-05", "CR-06", "CR-07"]
    method_version: Literal["1.2"] = "1.2"
    next_checks: tuple[Text, ...] = ()
    manager_report: Text
    version: Text
    analysis_id: Text
    category_code: Text
    snapshot: Text
    confidence: Literal["conditional"] = "conditional"
    follow_ups: tuple[Answer, ...]
    reply: Answer | None
    evidence_paths: dict[str, str]

    def text(self):
        return self.reply.answer if self.reply else self.manager_report


@dataclass(frozen=True)
class Delivery:
    original: Presentation
    question_id: str
    report: str
    checks: tuple[str, ...] = ()

    def brief(self, full):
        # The original version and analysis_id also resolve the unabridged evidence.
        refs = {r for a in (*full.follow_ups, full.reply) if a for r in a.evidence_refs}
        return ManagerBrief(question_id=self.question_id, manager_report=self.report, version=full.version,
                            next_checks=() if full.reply else self.checks or CHECKS[self.question_id],
                            category_code=full.scope.category_code, snapshot=full.scope.snapshot,
                            analysis_id=full.analysis_id, follow_ups=full.follow_ups, reply=full.reply,
                            evidence_paths={e.evidence_id: e.field_path for e in full.provenance.evidence
                                            if e.evidence_id in refs})


def name(p):
    return f"{p.brand or ''} {p.model}".strip()


def num(v, suffix="", places=2):
    return f"{v:,.{places}f}{suffix}" if v is not None else "待核"


def units(v):
    return num(v, "台", 0 if v is not None and v == int(v) else 2)


def period(change):
    a, b = change.previous, change.current
    return f"{a.first_week}–{a.last_week} → {b.first_week}–{b.last_week}"


def movement(t):
    a, b = t.previous, t.current
    if a.units is None or b.units is None:
        return (f"销量{units(a.units)}→{units(b.units)}，前后各有"
                f"{a.reported_volume_weeks}、{b.reported_volume_weeks}周记录，缺周不算增幅")
    rate = num(t.units_growth_pct, "%") if t.units_growth_pct is not None else "基数不足"
    return (f"销量{units(a.units)}→{units(b.units)}（{rate}），"
            f"均价{num(a.average_cny)}→{num(b.average_cny)}元")


def business(p):
    lines = [name(p.identity) + "｜分渠道成交，不能跨渠道相加。"]
    for channel, t in p.channel_trends.items():
        lines.append(channel)
        for title, w in (("四周", t.recent), ("十三周", t.long_term), ("末周", t.latest)):
            lines.append(f"{title} {period(w)}　{movement(w)}，本期销额{num(w.current.revenue, '元')}。")
        w = t.recent.current
        recent = [o for o in p.retail.channels.get(channel, ()) if w.first_week <= o.week <= w.last_week]
        if recent:
            lines.append("近四周明细 " + "、".join(f"{o.week} {units(o.units)}/{num(o.average_cny, '元')}"
                                             for o in sorted(recent, key=lambda x: x.week)))
    if not p.channel_trends:
        lines.append("未取得可用成交窗口。")
    lines.append(quote(p))
    return "\n".join(lines)


def quote(p, *, single=True):
    listing = next((g for g in p.offers if g.low_cny is not None and g.low_runs), None)
    if not listing:
        return "缺少可核对的链接到手报价。"
    run = max(listing.low_runs, key=lambda r: r.observed_days)
    label = "最低采样到手报价" if single else "本款链接采样到手报价"
    observed = (f"{run.start}当日命中" if run.observed_days == 1
                else f"{run.start}至{run.end}连续{run.observed_days}个采样日命中")
    return (f"{label}{num(listing.low_cny)}元，{listing.platform}·{listing.shop or '店铺待核'}，"
            f"链接{listing.goods_id or listing.platform_sku}，"
            f"{observed}。"
            "权益、可购条件和持续性另核，不代表成交均价。")


def _distinct(items):
    return "、".join(dict.fromkeys(x for x in items if x))


def definition(d):
    lines = [name(d.product) + "｜厂家资料，效果与适用条件须另核。"]
    if d.positioning:
        lines.append(str(d.positioning[0].value))
    for g in d.groups:
        points = [d.points[k] for k in g.point_codes]
        if g.section == "core":
            lines.append(f"主张 {g.benefit}。支撑卖点 " + _distinct(p.name for p in points))
            facts = _distinct(p.statement for p in points if p.statement and p.statement != p.name)
            if facts:
                lines.append(facts)
    if not any(g.section == "core" for g in d.groups):
        lines.append("缺少完整价值分组，仅列可核实的厂家资料。")
        lines.extend(str(o.value or o.label) for o in d.originals[:5] if o.value or o.label)
    else:
        support = _distinct(g.benefit for g in d.groups if g.section != "core")
        if support:
            lines.append("配套与背书 " + support)
    cautions = _distinct(s.caution for p in d.points.values() for s in p.specifications if s.caution)
    if cautions:
        lines.append("待核 " + cautions)
    return "\n".join(lines)


def demand(d):
    lines = [name(d.product) + "｜设计目标，不代表实际买家、购买原因或用户评价。"]
    if not d.needs:
        return lines[0] + "缺少可核对的选购问题，请保留未知。"
    audiences = _distinct(a.name for n in d.needs for a in n.audiences)
    lines.append(f"目标人群 {audiences or '待核'}。共{len(d.needs)}项选购问题。")
    for n in d.needs:
        scenes = _distinct(x.name for x in n.scenes)
        tasks = _distinct(x.name for x in n.tasks)
        response = _distinct(r.point.name if r.point else r.statement for c in n.criteria for r in c.responses)
        lines.append(f"{n.factor}｜{n.question} 场景 {scenes or '未标明'}，任务 {tasks or '待核'}，"
                     f"本款回应 {response or '未找到同题直接回应'}。")
    return "\n".join(lines)


def pair(data):
    a, b = data.own, data.competitor
    lines = [f"我品 {name(a.definition.product)} 对 竞品 {name(b.definition.product)}。", data.summary]
    left = {n.number: n for n in a.demand.needs}
    right = {n.number: n for n in b.demand.needs}
    common = [r for r in data.comparison.rows if r.left in left and r.right in right]

    def responses(n):
        return _distinct(r.point.name if r.point else r.statement for c in n.criteria for r in c.responses)

    for row in common[:3]:
        x, y = left[row.left], right[row.right]
        lines.append(f"共同关注 {x.factor} / {y.factor}。我品回应 {responses(x) or '待核'}。"
                     f"竞品回应 {responses(y) or '待核'}。")
    if not common:
        lines.append("缺少可配对的共同选购题。仅对比资料，缺少记载不代表没有功能。")
    for label, side in (("我品", a), ("竞品", b)):
        d = side.definition
        points = [g.benefit for g in d.groups if g.section == "core"]
        if not points:
            points = [str(x.value) for x in d.originals if x.value]
        lines.append(label + "主张 " + (_distinct(points[:3]) or "待核"))
    for ch, row in data.channels.items():
        w = row.recent
        lines.extend([f"{ch} {period(w.own)}", f"我品 {movement(w.own)}，销额{num(w.own.current.revenue, '元')}。",
                      f"竞品 {movement(w.competitor)}，销额{num(w.competitor.current.revenue, '元')}。"])
        long = row.long_term
        lines.append(f"另看十三周 {period(long.own)}，我品 {movement(long.own)}，竞品 {movement(long.competitor)}。")
        if row.recent_shares:
            s = row.recent_shares
            lines.append(f"{s.market}本期观察销量份额，我品{num(s.own_units_share_pct, '%')}、"
                         f"竞品{num(s.competitor_units_share_pct, '%')}，限当期观察范围。")
        if w.price_difference_cny is not None:
            lines.append(f"同期均价我品减竞品为{num(w.price_difference_cny)}元。")
        else:
            lines.append("两款缺少同渠道可比均价。")
    lines.append("分渠道观察，不跨渠道加总。主张不能证明实际购买动机。")
    return "\n".join(lines)


def delivery(data):
    if hasattr(data, "business_performance"):
        return Delivery(data, "BA-05", business(data.business_performance))
    if hasattr(data, "definition") and not hasattr(data, "strategy"):
        return Delivery(data, "PR-05", definition(data.definition))
    if hasattr(data, "demand"):
        return Delivery(data, "CI-04", demand(data.demand))
    if getattr(data, "question_id", None) == "CR-06":
        return Delivery(data, "CR-06", pair(data))
    raise RoutingError("当前视图不支持简报，请去掉 compact。")
