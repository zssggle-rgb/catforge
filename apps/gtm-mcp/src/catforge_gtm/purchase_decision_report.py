"""CI-05. Keep conditional gates distinct from attributed purchase decisions."""

import json

from .brief import Finding, Writer, answer
from .catalog import ProductScope, Record, Text
from .demand_report import _condition, _join
from .purchase_decision import DecisionStatus, PurchaseDecision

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
    if need.scenes and not need.tasks:
        lines.append("只有场景线索，缺少同题任务，不能据此认定具体需求。")
    if not need.criteria:
        return "\n".join([*lines, need.question, "缺少同题选择标准，暂不能判断这项要求能否满足。"])
    incomplete = False
    for criterion in need.criteria:
        local = _join(v for k, v in criterion.local_audiences.items() if not any(a.local == k for a in need.audiences))
        if local:
            lines.append("该标准涉及的人群　" + local)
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
        prerequisites = _join(_condition(p) for r in criterion.responses for p in r.prerequisites)
        if prerequisites:
            lines.append(f"适用前提　{prerequisites}。核实前不能认定满足。")
    if factor.stage == "shortlist":
        lines.append("若顾客把这项要求列为必备，核实不满足时才考虑放弃。"
                     + ("先补齐缺少的依据。" if incomplete else "满足时可列入备选。"))
    elif factor.stage == "compare":
        lines.append("用上述标准核对另一款。同等条件下都能满足，就不能靠这一项解释最终选择。")
    else:
        lines.append("这项关注尚未被列为入选门槛或重点比较因素。")
    if factor.stage != "shortlist":
        lines.append("只有顾客明确要求且核实本款不满足时，才有放弃依据。")
    return "\n".join(lines)


def _factor_findings(w, d):
    specs = {}
    name = f"{d.product.brand or ''} {d.product.model}".strip()
    for stage, label in LABELS.items():
        for i, factor in enumerate(d.factors):
            if factor.stage != stage:
                continue
            need = factor.need
            detail = _factor_text(factor, d.points)
            path = f"/purchase_decision/factors/{i}"
            refs = [w.cite(detail, path, f"同题选购 · {need.number}")]
            for j, criterion in enumerate(need.criteria):
                source = f"{path}/need/criteria/{j}"
                refs.append(w.cite(criterion.standard, source, "本款选择标准"))
                for k, response in enumerate(criterion.responses):
                    if not response.point:
                        continue
                    for n, quote in enumerate(response.quotes):
                        refs.append(w.cite(quote.excerpt, f"{source}/responses/{k}/quotes/{n}", "同题厂家引文"))
                    code = response.point.code
                    key = code.replace("~", "~0").replace("/", "~1")
                    for n, spec in enumerate(d.points[code].specifications):
                        pointer = f"/purchase_decision/points/{key}/specifications/{n}"
                        if pointer not in specs:
                            # Keep the exact registered scalar, including zero and decimal notation.
                            literal = json.dumps(spec.material.value, ensure_ascii=False)
                            specs[pointer] = w.cite(literal, pointer, "本款登记值与适用边界")
                        refs.append(specs[pointer])
            w.findings.append(Finding(label=f"{label} · {need.factor}", detail=detail,
                                      evidence_refs=tuple(dict.fromkeys(refs)), confidence="conditional"))
            if not any(r.point for c in need.criteria for r in c.responses):
                lead = f"「{need.factor}」缺少同题回应，是否满足仍待核。"
            elif stage == "shortlist":
                lead = f"「{need.factor}」可能影响入选，先核实顾客是否把它当作必备条件。"
            elif stage == "compare":
                lead = f"「{need.factor}」值得同条件比较，暂不能据此认定最终选择。"
            else:
                lead = f"「{need.factor}」是补充关注项，尚不能当作入选门槛。"
            w.add("选购判断", f"{name} · {lead}", path + "/need", f"选购角色 · {need.number}", "conditional")


def _examples(sources):
    # Prefer an independent counterexample to treating one mixed account as two buyers.
    ordered = sorted(enumerate(sources), key=lambda x: (-x[1].day.toordinal(), x[1].evidence_id))
    positive = [s for s in ordered if s[1].stance == "support"]
    negative = [s for s in ordered if s[1].stance == "counter"]
    if not positive or not negative:
        return ordered[:1]
    if positive[0][1].event == negative[0][1].event:
        for alternate in ordered:
            if alternate[1].event != positive[0][1].event:
                return ([positive[0], alternate] if alternate[1].stance == "counter"
                        else [alternate, negative[0]])
    return [positive[0], negative[0]]


def _reason_finding(w, reason, window, index):
    path = f"/purchase_decision/direct/reasons/{index}"
    examples = _examples(reason.sources)
    lines = [f"{window.start} 至 {window.end}，已核购买理由共 {reason.denominator} 个事件，"
             f"涉及「{reason.topic}」的有 {reason.topic_known} 个。支持 {reason.support}、反例 {reason.counter}、"
             f"混合 {reason.mixed}，另有 {reason.unknown} 个待核。"]
    if len(examples) == 2 and examples[0][1].event == examples[1][1].event:
        lines.append("以下两句来自同一事件，顾客在一次陈述中有保留。")
    for _, source in examples:
        label = "支持" if source.stance == "support" else "反例"
        lines.append(f"{label}原话（{source.day}，{source.evidence_id}）“{source.quote}”")
    detail = "\n".join(lines)
    refs = [w.cite(detail, path, "购买理由去重事件")]
    refs.extend(w.cite(s.quote, f"{path}/sources/{n}", "已核购买原话") for n, s in examples)
    w.findings.append(Finding(label="消费者自述购买理由", detail=detail, evidence_refs=refs))


def _direct_findings(w, d, coverage):
    direct = d.direct
    if d.status == "unavailable":
        return
    if not direct.reasons or not direct.choices:
        w.add("直接证据覆盖", coverage, "/purchase_decision/direct", "授权原评及选择记录覆盖", "coverage")
    for i, reason in enumerate(direct.reasons):
        _reason_finding(w, reason, direct.review_window, i)
    for i, choice in enumerate(direct.choices):
        pair = [direct.participants[key] for key in (choice.own, choice.competitor)]
        names = "与".join(f"{item.brand} {item.model}" for item in pair)
        direction = "选择本款" if choice.chosen == d.product.sku else "选择记录中的另一款"
        detail = f"{choice.day} 对照{names}（{choice.evidence_id}），{direction}。原话为“{choice.quote}”。"
        detail += f"记录所述理由为“{choice.reason}”。" if choice.reason else "这条记录未交代取舍理由。"
        detail += "不能由成交价差推断支付意愿。" if choice.comparable else "缺少同条件可比报价。"
        refs = [w.cite(detail, f"/purchase_decision/direct/choices/{i}", "同次比较的选择原句")]
        for item in pair:
            key = item.sku.replace("~", "~0").replace("/", "~1")
            refs.append(w.cite(item.model, f"/purchase_decision/direct/participants/{key}", "授权型号"))
        w.findings.append(Finding(label="具名选择记录", detail=detail, evidence_refs=refs))
    for i, row in enumerate(direct.directions):
        direction = "选择本款" if row.chose_target else "选择记录中的另一款"
        w.add("仅核实选择方向", f"{row.day} 的记录显示{direction}。双方身份未核全，不展示型号、原话或原因。",
              f"/purchase_decision/direct/directions/{i}", "同次选择方向")


def _follow_ups(w, direct, coverage):
    # The same three questions are safe for a request restricted to buyer accounts.
    review = ("只核对注明日期和来源的购买理由，支持与反例分别查看。同一事件可涉及多个主题。"
              if direct.reasons else "当前没有已核购买理由原评。需补有原句、日期及本款归属的购买记录。")
    choice = ("按每条记录中的两个完整型号核对选择方向。原话没有说理由时，只能确认选了哪款。"
              if direct.choices else "当前没有双方身份均可核实的具名记录，无法确认指定两款之间的取舍理由。")
    items = (
        ("买家自己说过为什么买吗？", review, "reasons"),
        ("另一款也能满足时，如何查最后选了谁？", choice, "choices"),
        ("还需要向顾客核实什么？", coverage + "先问哪些条件必须满足，再记录还有哪款入围、最终选择和改变决定的原话。", ""),
    )
    return tuple(answer(question, body, w.cite(body, "/purchase_decision/direct" + ("/" + key if key else ""), question))
                 for question, body, key in items)


def describe_purchase_decision(d, query):
    w = Writer()
    direct = d.direct
    reviews = "有可核验的消费者购买理由原评。" if direct.reasons else "暂未取得可核验的购买理由原评。"
    if direct.choices:
        declined = sum(c.chosen != d.product.sku for c in direct.choices)
        choices = f"本款全部具名选择共 {len(direct.choices)} 条，其中 {declined} 条选择另一款。仅代表所列记录。"
    else:
        choices = "暂未取得双方身份均可核实的具名选择记录。"
    summary = reviews + choices
    if not direct.reasons and not any(c.reason for c in direct.choices):
        summary += "不能确认实际下单或放弃的原因。"
    _factor_findings(w, d)
    _direct_findings(w, d, summary)
    w.gaps.extend(d.gaps)
    questions = _follow_ups(w, direct, summary) if w.findings else ()
    data = PurchaseDecisionData(version=d.version, scope=d.scope, purchase_decision=d, status=d.status, summary=summary)
    name = f"{d.product.brand or ''} {d.product.model}".strip()
    title = name + (" · 单款消费者购买决策分析" if direct.reasons or direct.choices else " · 暂未取得买家原话")
    context = "仅把同款、同次记录中的购买理由及选择方向作为直接证据，不能据此推断全部买家。"
    focus = ("建议按原话复核选择方向和原因，保留反例，另查顾客对价差的明确表达。"
             if direct.reasons or direct.choices else
             "建议记录顾客考虑过的完整型号、必备条件及最后取舍的原话。")
    meta = w.finish(data, title, context, focus, questions,
                    query.model_copy(update={"sku": d.product.sku, "category_code": d.scope.category_code}))
    return {**data.model_dump(), **meta}
