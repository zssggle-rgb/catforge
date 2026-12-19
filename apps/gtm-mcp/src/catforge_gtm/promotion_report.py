"""Present a promotion brief while retaining the conditional program result."""

from typing import Literal

from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .promotion_plan import PromotionPlan
from .retail import WeeklyEdition


class PromotionData(Record):
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition
    summary: Text
    status: Literal["draft", "partial"]
    promotion_plan: PromotionPlan


class PromotionReport(PromotionData, Presentation):
    def text(self):
        plan = self.promotion_plan
        return "\n\n".join((super().text(), "活动安排\n" + "\n".join(plan.schedule),
                            "观察指标\n" + "\n".join(plan.metrics)))


def promotion_report(plan, query):
    w = Writer()
    goals = {"traffic": "获客试行", "inventory": "库存周转", "volume": "销量测试"}
    label = goals.get(plan.brief.objective, "待选目标")
    summary = f"{plan.channel} · {label} · {len(plan.items)} 款 · 计划 {plan.brief.duration_weeks} 个业务周。"
    for i, item in enumerate(plan.items):
        offer = item.offer
        price = "待核" if item.promotional_hand_price_cny is None else f"{item.promotional_hand_price_cny:,.2f} 元"
        regular = "待核" if offer.regular_hand_price_cny is None else f"{offer.regular_hand_price_cny:,.2f} 元"
        reference = "待核" if item.revenue_neutral_units is None else f"{item.revenue_neutral_units:,.0f} 台"
        detail = f"常规到手价 {regular}，活动试算到手价 {price}，达到观察销额基准需 {reference}。"
        if item.sibling_price_order_changes:
            detail += "试算可能改变与指定同门的相对价序，先核对相邻产品常规价。"
        w.add(item.model, detail, f"/promotion_plan/items/{i}", "试算折让及同窗本品成交", "conditional")
        w.gaps.extend(f"{item.model}：{gap}" for gap in item.gaps)
    check = "预算支持度待核。"
    if plan.within_declared_budget is not None:
        check = "按持平销量估算的商家承担额未超过传入预算。" if plan.within_declared_budget else "持平销量所需承担超出传入预算。"
    ref = w.add("投入与停止条件", check + plan.schedule[2], "/promotion_plan/schedule", "试行安排", "conditional")
    w.gaps.extend(plan.gaps)
    questions = (answer("本次促销对准什么目标？", summary, ref),
                 answer("何时暂停或恢复常规条件？", plan.schedule[2] + plan.schedule[-1], ref),
                 answer("怎样核对对其他机型的影响？", plan.metrics[-1], ref))
    data = PromotionData(version=plan.version, scope=plan.scope, weekly_edition=plan.weekly_edition,
                         summary=summary, status=plan.status, promotion_plan=plan)
    context = "按同一成交渠道对比常态与促销情景。投入和执行日期由业务审核。"
    meta = w.finish(data, "单渠道促销方案", context, plan.schedule[0], questions, query)
    return PromotionReport(**data.model_dump(), **meta)
