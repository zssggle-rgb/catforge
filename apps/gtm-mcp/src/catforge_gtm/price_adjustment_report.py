"""PS-01 summary and direct MCP result."""

from typing import Literal

from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .price_adjustment import PriceAdjustment
from .retail import WeeklyEdition


class PriceData(Record):
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None
    summary: Text
    status: Literal["draft", "partial", "unavailable"]
    price_adjustment: PriceAdjustment


class PriceReport(PriceData, Presentation):
    def text(self):
        plan = self.price_adjustment
        return "\n\n".join((super().text(), "试行前核对\n" + "\n".join(plan.apply_checks),
                            "复查及恢复\n" + "\n".join(plan.rollback_checks)))


def price_report(plan, query):
    w = Writer()
    summary = {"unavailable": "本期成交证据不足以形成调价情景。",
               "partial": "目前仅可试算。先补齐对照条件，尚不能确定调价方向。",
               "draft": "可比较三种价格情景。试行前需另核成本、权益和同门价序。"}[plan.status]
    if plan.baseline and plan.baseline.average_cny is not None:
        base = plan.baseline
        w.add("计算锚点", f"{plan.channel} {base.first_week}–{base.last_week} 的观察成交均价 {base.average_cny:,.2f} 元。",
              "/price_adjustment/baseline", "BA-05 同渠道近四周", "conditional")
    labels = {"hold": "维持", "raise": "上调试算", "lower": "下调试算"}
    for i, scenario in enumerate(plan.price_options):
        detail = (f"参考价 {scenario.test_price_cny:,.2f} 元，变动 {scenario.delta_cny:+,.2f} 元。"
                  f"销量持平时销额 {scenario.constant_volume_revenue_cny:,.2f} 元。"
                  f"当前销额持平需至少 {scenario.revenue_neutral_units:,.0f} 台，"
                  f"相对基线销量变化 {scenario.required_units_change_pct:+,.2f}%。")
        if scenario.action != "hold" and plan.baseline:
            delta = scenario.revenue_neutral_units - plan.baseline.units
            detail += f"保销额所需销量较基线 {delta:+,.0f} 台，未估算利润或需求弹性。"
        if scenario.sibling_price_order_changes:
            detail += "试算价会改变与授权同门的观测价序，先复核现行价差。"
        w.add(labels[scenario.action], detail, f"/price_adjustment/price_options/{i}", "按同渠道成交试算", "conditional")
    if plan.market_position:
        place = plan.market_position
        rank = f"观察销额排位 {place.revenue_rank}" if place.revenue_rank is not None else "观察销额排位待核"
        w.add("本款市场位置", f"{place.label}，{rank}。份额和排位以该范围的观察覆盖为准。",
              "/price_adjustment/market_position", "MR-05 同窗口市场位置", "conditional")
    if plan.competitor_baseline and plan.competitor_baseline.average_cny is not None:
        context = "同一基础市场" if plan.competitor_same_market else "不同或未知基础市场，供背景核对"
        w.add("竞品观察均价", f"{context}，{plan.competitor_baseline.average_cny:,.2f} 元。",
              "/price_adjustment/competitor_baseline", "CR-06 同渠道同窗口成交", "conditional")
    focus = "审核渠道、成本、同门与成交记录后决定是否试行。"
    w.gaps.extend(plan.gaps)
    questions = ()
    if w.findings:
        ref = w.cite(summary, "/summary", "调价建议")
        checks = w.cite("\n".join(plan.rollback_checks), "/price_adjustment/rollback_checks", "复查及恢复条件")
        questions = (answer("当前建议先采取什么动作？", summary, ref),
                     answer("什么时候复查或恢复？", "\n".join(plan.rollback_checks), checks),
                     answer("试算能预测利润或销量吗？", "持平门槛为数学试算，实际利润和销量需成本与试行数据。", ref))
    data = PriceData(version=plan.version, scope=plan.scope, weekly_edition=plan.weekly_edition,
                     summary=summary, status=plan.status, price_adjustment=plan)
    context = "固定单品、同渠道和近四周口径。价位为成交均价锚定情景，执行价由业务审核。"
    meta = w.finish(data, f"{plan.product.model} · 调价建议书", context, focus, questions,
                    query.model_copy(update={"own": plan.product.sku, "competitor": plan.competitor.sku if plan.competitor else None,
                                             "sibling": plan.sibling.sku if plan.sibling else None}))
    return PriceReport(**data.model_dump(), **meta)
