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
    lines = []
    for label, items in (("目标客群", need.audiences), ("场景", need.scenes), ("任务", need.tasks)):
        if items:
            lines.append(f"{label}　" + _join(item.name for item in items))
    if not need.criteria:
        return "\n".join([*lines, need.question, "缺少同题选择标准，暂不能判断这项要求能否满足。"])
    incomplete = False
    for criterion in need.criteria:
        lines.append("核对条件　" + _condition(criterion.standard))
        names = _join(r.point.name for r in criterion.responses if r.point)
        if names:
            lines.append("厂家资料　" + names)
        if not names or any(not r.point for r in criterion.responses):
            incomplete = True
            lines.append("部分回应缺少同题依据，不能据此排除本款。" if names else "缺少直接回应，是否满足仍未知。")
        checks = _join(_condition(r.support) for r in criterion.responses if r.support)
        cautions = _join(spec.caution for r in criterion.responses if r.point
                         for spec in points[r.point.code].specifications if spec.caution)
        if checks or cautions:
            lines.append("尚需核对　" + _join((checks, cautions)))
    if factor.stage == "shortlist":
        lines.append("若顾客把这项要求列为必备，核实不满足时才考虑放弃。"
                     + ("先补齐缺少的依据。" if incomplete else "满足时可列入备选。"))
    elif factor.stage == "compare":
        lines.append("用上述标准核对另一款。同等条件下仍有差异，再向顾客确认是否影响选择。")
    else:
        lines.append("这项关注尚未被列为入选门槛或重点比较因素。")
    return "\n".join(lines)


def _reason_text(reason, window):
    # Several excerpts can belong to one event. Show dissent even when it
    # follows multiple positive excerpts, without counting quotations as buyers.
    examples = []
    for stance, label in (("support", "支持"), ("counter", "反例")):
        source = next((s for s in reason.sources if s.stance == stance), None)
        if source:
            examples.append(f"{label}原话（{source.day}，{source.evidence_id}）“{source.quote}”")
    period = f"{window.start} 至 {window.end}，" if window else ""
    return (f"{period}已核购买理由共 {reason.denominator} 个事件，涉及「{reason.topic}」的有 "
            f"{reason.topic_known} 个。支持 {reason.support}、反例 {reason.counter}、混合 {reason.mixed}，"
            f"另有 {reason.unknown} 个待核。\n" + "\n".join(examples))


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
    if d.direct.choices:
        declined = sum(c.chosen != d.product.sku for c in d.direct.choices)
        parts.append(f"具名选择共 {len(d.direct.choices)} 条，其中 {declined} 条选择另一款。仅代表所列记录。")
    else:
        parts.append("没有可核验的双款选择记录。")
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

    if d.factors and not (d.direct.reasons or d.direct.choices):
        w.add("实际购买动机待核", "没有可核验的购买理由原评或具名选择记录。"
              "本款资料只能提供选购假设，不能确认实际下单、放弃原因或支付意愿。",
              "/purchase_decision/direct", "授权原评及选择记录覆盖", "coverage")
    for i, reason in enumerate(d.direct.reasons):
        detail = _reason_text(reason, d.direct.review_window)
        w.add("消费者自述购买理由", detail, f"/purchase_decision/direct/reasons/{i}", "已核原评与去重事件")
    for i, choice in enumerate(d.direct.choices):
        direction = "选择本款" if choice.chosen == d.product.sku else "选择记录中的另一款"
        detail = f"{choice.day} 的个别记录（{choice.evidence_id}）显示{direction}，原话为“{choice.quote}”。"
        detail += f"记录所述理由为“{choice.reason}”。" if choice.reason else "这条记录未交代取舍理由。"
        detail += "不能由成交价差推断支付意愿。" if choice.comparable else "缺少同条件可比报价。"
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
    focus = ("建议按原话复核选择方向和原因，保留反例，另查顾客对价差的明确表达。"
             if d.direct.reasons or d.direct.choices else
             "建议记录顾客考虑过的完整型号、必备条件及最后取舍的原话。")
    meta = w.finish(data, title, context, focus, pool.choose(),
                    query.model_copy(update={"sku": d.product.sku, "category_code": d.scope.category_code}))
    return {**data.model_dump(), **meta}
