"""PS-01 summary and direct MCP result."""

from typing import Literal

from .brief import Finding, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .price_adjustment import PriceAdjustment, PriceDecision, price_decision
from .retail import WeeklyEdition


class PriceData(Record):
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None
    summary: Text
    status: Literal["draft", "partial", "unavailable"]
    price_adjustment: PriceAdjustment
    price_decision: PriceDecision


class PriceReport(PriceData, Presentation):
    def text(self):
        plan = self.price_adjustment
        return "\n\n".join((super().text(), "试行前核对\n" + "\n".join(plan.apply_checks),
                            "复查及恢复\n" + "\n".join(plan.rollback_checks)))


def _amount(number):
    return format(number, ",f").rstrip("0").rstrip(".") if number.as_tuple().exponent < 0 else f"{number:,f}"


def _finding(writer, label, detail, *paths):
    refs = tuple(writer.cite(detail, path, label) for path in paths)
    writer.findings.append(Finding(label=label, detail=detail, evidence_refs=refs, confidence="conditional"))
    return writer.findings[-1]


def _cut_advice(plan, option):
    context = plan.operating_watch.channels[0]
    peer = next((r for r in context.ordered if r.active_weeks >= 2), None)
    if not peer or context.active_weeks < 2:
        return "缺少在同渠道至少两周都有销量的主榜对照，先核查在售和权益，不跟零星低价。"
    after = option.test_price_cny - peer.change.current.average_cny
    detail = (f"主榜第{peer.rank}位{peer.model}近四周{peer.change.current.units:,}台，"
              f"若对方均价不变，本款减对方的价差将由{peer.gap:+,.2f}元变为{after:+,.2f}元。")
    trend = context.subject
    if peer.gap <= 0:
        detail += "本款均价已不高于对方，不建议再跟降。"
    elif not peer.near or not peer.shared:
        detail += "同价带或共同主打条件不齐，不宜拿这款的均价定降幅。"
    elif trend.units_growth_pct is None:
        detail += "前期基数不足，先核实供货和实际优惠。"
    elif trend.units_growth_pct >= 0:
        detail += "本款未缩量，先守价观察活动结束后的成交。"
    elif after < 0:
        detail += "试价将从高于对方转为低于对方，先测更小幅度能否保额。"
    else:
        detail += "先核对同权益到手价和转化流失，再做单渠道小流量对照。"
    if trend.average_change_cny is not None and trend.average_change_cny < 0 and trend.units_growth_pct is not None:
        detail += ("本款均价、销量同期均降，未见以价换量。" if trend.units_growth_pct < 0 else
                   "历史量价同变不能证明继续降价会带来增量。")
    return detail + "保销额不等于保毛利，须排除同门销量转移。"


def _threshold_text(plan, option, threshold, default):
    direction = "下调" if option.action == "lower" else "上调"
    prefix = "默认试算" if default else "试算"
    change = threshold.units_delta
    delta = (f"需多卖 {_amount(change)} 台" if change > 0 else
             f"最多可少卖 {_amount(-change)} 台" if change < 0 else "无需增量")
    difference = threshold.constant_volume_delta_cny
    body = (f"{plan.product.model} 在{plan.channel}{prefix}{direction} {_amount(plan.step_pct)}% 至 "
            f"{option.test_price_cny:,.2f} 元，四周至少卖 {option.revenue_neutral_units:,.0f} 台才能保住销额，"
            f"{delta}（{option.required_units_change_pct:+,.2f}%）。"
            f"销量不变时销额 {option.constant_volume_revenue_cny:,.2f} 元，比原来{difference:+,.2f} 元。"
            f"少一台仅 {threshold.one_less_revenue_cny:,.2f} 元，达标时 {threshold.threshold_revenue_cny:,.2f} 元。")
    if threshold.sibling_order != "not_checked":
        other = plan.sibling_baseline.average_cny
        relation = "高于" if option.test_price_cny > other else "低于" if option.test_price_cny < other else "等于"
        transition = {"unchanged": "价序未变", "now_equal": "变为同价",
                      "was_equal": "由同价拉开", "reversed": "价序反转"}[threshold.sibling_order]
        body += f"试价{relation}同门 {plan.sibling.model} 的观察均价 {other:,.2f} 元，{transition}。"
    if option.action == "lower" and plan.operating_watch:
        body += _cut_advice(plan, option)
    return body


def _comparison(plan, decision):
    status = decision.competitor_status
    paths = ["/price_decision/competitor_status", "/price_decision/sibling_status"]
    if status == "not_selected":
        body = "本次未指定竞品。"
    else:
        paths.extend(("/price_adjustment/competitor", "/price_adjustment/competitor_baseline"))
        peer = plan.competitor_baseline
        body = (f"竞品 {plan.competitor.model} 同期销量报送 {peer.reported_volume_weeks}/4 周、"
                f"销额报送 {peer.reported_revenue_weeks}/4 周。")
        if status == "no_average":
            body += "暂不能核对均价。"
        else:
            paths.append("/price_adjustment/competitor_same_market")
            body += f"成交均价 {peer.average_cny:,.2f} 元。"
            if status == "background":
                body += "同一基础市场未确认，仅供背景核对。"
            elif decision.competitor_gap_cny is not None:
                paths.extend(("/price_decision/competitor_gap_cny", "/price_adjustment/baseline"))
                body += f"本款与该同市场竞品的均价差为 {decision.competitor_gap_cny:+,.2f} 元。"
        body += "执行价与活动权益仍须另核。"
    if plan.sibling:
        paths.extend(("/price_adjustment/sibling", "/price_adjustment/sibling_baseline"))
        price = plan.sibling_baseline.average_cny
        body += f"同门 {plan.sibling.model} " + (f"同期均价 {price:,.2f} 元。" if price is not None else "均价待核。")
    else:
        body += "未指定同门，尚未比较价序。"
    return body, paths


def _decision_findings(w, plan, decision):
    base = plan.baseline
    paths = ["/price_adjustment/baseline"] if base else []
    if decision.anchor_gaps:
        message = f"{plan.product.model} 在{plan.channel}" + "".join(decision.anchor_gaps) + "暂不报保额台数。"
        anchor = _finding(w, "基线缺口", message, "/price_decision/anchor_gaps", *paths)
    else:
        kind = "折算销量" if base.units != base.units.to_integral_value() else "销量"
        anchor = _finding(w, "计算锚点", f"{plan.channel} {base.first_week}–{base.last_week}，"
                          f"{kind} {_amount(base.units)} 台，销额 {_amount(base.revenue)} 元，"
                          f"成交均价 {base.average_cny:,.2f} 元。以未舍入均价试算，再按分取整。",
                          *paths)
    options = {item.action: (i, item) for i, item in enumerate(plan.price_options)}
    thresholds = {item.action: (i, item) for i, item in enumerate(decision.thresholds)}
    trials = []
    if not decision.anchor_gaps:
        for action, label in (("lower", "下调试算"), ("raise", "上调试算")):
            if action not in options:
                mode = "默认" if decision.default_step else "指定"
                trials.append(_finding(w, label, f"{mode}幅度 {_amount(plan.step_pct)}% 的{label}按分取整后"
                                       "价格不为正或未改变，请换一个幅度。", "/price_adjustment/step_pct",
                                       "/price_adjustment/price_options", "/price_adjustment/baseline"))
                continue
            i, scenario = options[action]
            j, threshold = thresholds[action]
            refs = [f"/price_adjustment/price_options/{i}", f"/price_decision/thresholds/{j}",
                    "/price_adjustment/baseline", "/price_adjustment/step_pct", "/price_decision/default_step"]
            if threshold.sibling_order != "not_checked":
                refs.extend(("/price_adjustment/sibling", "/price_adjustment/sibling_baseline"))
            if action == "lower" and plan.operating_watch:
                refs.append("/price_adjustment/operating_watch")
            trials.append(_finding(w, label, _threshold_text(plan, scenario, threshold, decision.default_step), *refs))
    body, paths = _comparison(plan, decision)
    reference = _finding(w, "同门与竞品", body, *paths)
    controls = _finding(w, "试行与撤回", "先维持核准价。" + plan.apply_checks[0] + "".join(plan.rollback_checks),
                        "/price_adjustment/apply_checks", "/price_adjustment/rollback_checks",
                        "/price_adjustment/review_after_weeks")
    if "hold" in options:
        i, hold = options["hold"]
        _finding(w, "维持对照", f"沿用原量额，参考均价 {hold.test_price_cny:,.2f} 元，"
                 f"{_amount(hold.revenue_neutral_units)} 台对应 {_amount(hold.constant_volume_revenue_cny)} 元。",
                 f"/price_adjustment/price_options/{i}", "/price_adjustment/baseline")
    place = plan.market_position
    if place and place.revenue_rank and place.ranked_revenue_skus >= place.revenue_rank:
        _finding(w, "本款市场位置", f"{place.label} 同期可排位的 {place.ranked_revenue_skus} 款中，"
                 f"本款销额排第 {place.revenue_rank}。排位不能证明降价有用。", "/price_adjustment/market_position")
    return (answer("保销额门槛怎么算？", anchor.detail + "原销额除以试价向上取整，少一台须低于原销额。"
                   + "".join(f.detail for f in trials), *anchor.evidence_refs, *(r for f in trials for r in f.evidence_refs)),
            answer("同门或对手改变了判断吗？", reference.detail, *reference.evidence_refs),
            answer("什么时候暂停或恢复？", controls.detail, *controls.evidence_refs))


def price_report(plan, query):
    w = Writer()
    decision = price_decision(plan, default_step=query.price_step_pct is None)
    summary = (f"{plan.product.model} 在{plan.channel}先维持核准价格。"
               + ("可比较保额台数，实际销量与利润仍待验证。" if decision.thresholds else "暂不能给出有效调价门槛。"))
    w.gaps.extend(plan.gaps)
    questions = _decision_findings(w, plan, decision)
    data = PriceData(version=plan.version, scope=plan.scope, weekly_edition=plan.weekly_edition,
                     summary=summary, status=plan.status, price_adjustment=plan, price_decision=decision)
    context = "固定单品、同渠道和近四周口径。价位为成交均价锚定情景，执行价由业务审核。"
    focus = "先核对库存、渠道权益、成本和毛利警戒线，再决定是否小范围试价。"
    meta = w.finish(data, f"{plan.product.model} · 调价建议书", context, focus, questions,
                    query.model_copy(update={"own": plan.product.sku, "competitor": plan.competitor.sku if plan.competitor else None,
                                             "sibling": plan.sibling.sku if plan.sibling else None}))
    return PriceReport(**data.model_dump(), **meta)
