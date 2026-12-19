"""Render the purchase analysis without assigning a motive to a buyer."""

from .brief import Writer
from .catalog import ProductScope, Record, Text
from .demand_report import _condition, _join
from .purchase_decision import DecisionStatus, PurchaseDecision
from .recommendations import Suggestions

LABELS = {"shortlist": "可能影响入选", "compare": "值得比较", "other": "其他选购关注"}


class PurchaseDecisionData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    status: DecisionStatus
    purchase_decision: PurchaseDecision


def _factor_text(factor, points):
    need = factor.need
    lines = [need.question]
    for criterion in need.criteria:
        lines.append("核对条件　" + criterion.standard)
        names = _join(r.point.name for r in criterion.responses if r.point)
        lines.append("本款资料所示回应　" + (names or "缺少同一条件下直接关联的产品回应"))
        checks = _join(_condition(r.support) for r in criterion.responses if r.support)
        cautions = _join(spec.caution for r in criterion.responses if r.point
                         for spec in points[r.point.code].specifications if spec.caution)
        if checks or cautions:
            lines.append("尚需核对　" + _join((checks, cautions)))
    if factor.stage == "compare" and need.criteria:
        lines.append("选定同条件的对照款后，可逐项比较以上标准，再了解顾客愿意在哪些方面取舍。")
    return "\n".join(lines)


def describe_purchase_decision(d, query):
    w = Writer()
    shortlist = _join(f.need.factor for f in d.factors if f.stage == "shortlist")
    compare = _join(f.need.factor for f in d.factors if f.stage == "compare")
    parts = []
    if shortlist:
        parts.append(f"可能影响入选的条件涉及{shortlist}。")
    if compare:
        parts.append(f"值得对照的因素包括{compare}。")
    if not parts:
        parts.append("当前资料不足以提出有明确阶段的入选与比较假设。")
    parts.append("有消费者自述购买理由可查。" if d.direct.reasons else "暂缺可核验的消费者自述购买理由。")
    summary = "".join(parts)
    pool = Suggestions(query.displayed_summary or summary)
    for stage, label in LABELS.items():
        for i, factor in enumerate(d.factors):
            if factor.stage != stage:
                continue
            detail = _factor_text(factor, d.points)
            ref = w.add(f"{label} · {factor.need.factor}", detail, f"/purchase_decision/factors/{i}",
                        "同一选购问题与本款资料", "conditional")
            pool.offer(stage, 2, f"「{factor.need.factor}」需要核对哪些选购条件？", detail, ref,
                       anchors=(factor.need.factor,))

    for i, reason in enumerate(d.direct.reasons):
        detail = (f"有 {reason.topic_known} 个已核事件涉及「{reason.topic}」。"
                  f"支持 {reason.support}、反例 {reason.counter}、混合 {reason.mixed}，"
                  f"另有 {reason.unknown} 个待核。")
        detail += "原话示例　" + "、".join(f"“{s.quote}”" for s in reason.sources[:2]) + "。"
        w.add("消费者自述购买理由", detail, f"/purchase_decision/direct/reasons/{i}", "已核原评与去重事件")
    for i, choice in enumerate(d.direct.choices):
        direction = "选择本款" if choice.chosen == d.product.sku else "选择记录中的另一款"
        detail = f"个别记录显示{direction}，原话为“{choice.choice_quote}”。"
        detail += f"记录所述理由为“{choice.reason}”。" if choice.reason else "这条记录未交代取舍理由。"
        w.add("具名选择记录", detail, f"/purchase_decision/direct/choices/{i}", "同次比较的选择原句")

    w.gaps.extend(d.gaps)
    scope_ref = w.cite(summary, "/summary", "本次资料覆盖")
    pool.offer("direct", 0, "已经知道消费者最后为什么买吗？",
               "可核验的理由仅限所列消费者自述或取舍记录。"
               "仍需记录中明确说明的对照选项、理由和可比价格条件，才能进一步讨论取舍与支付意愿。",
               scope_ref)
    pool.offer("product", 20, "如何核对厂家的产品回应？",
               "沿本报告中对应的选购条件查看直接关联的卖点与配置，再用同版产品定义核对原文和适用条件。",
               scope_ref)
    pool.offer("tradeoff", 21, "如何验证顾客会在哪些因素间取舍？",
               "记录同一顾客考虑的具体型号、共同购买条件、最终选择和原话，再查同时间、同权益的报价。",
               scope_ref)
    data = PurchaseDecisionData(version=d.version, scope=d.scope, purchase_decision=d,
                                status=d.status, summary=summary)
    title = f"{d.product.brand or ''} {d.product.model} · 单款消费者购买决策分析".strip()
    context = "入选与比较部分来自本款产品资料，可用于提出访谈或对照测试假设。"
    meta = w.finish(data, title, context, summary, pool.choose(),
                    query.model_copy(update={"sku": d.product.sku, "category_code": d.scope.category_code}))
    return {**data.model_dump(), **meta}
