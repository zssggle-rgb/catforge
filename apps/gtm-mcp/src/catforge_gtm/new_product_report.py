"""PI-01 short prototype briefs and explicitly staged decisions."""

from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .new_product import NewProductPlan


class NewProductData(Record):
    scope: ProductScope
    version: Text
    summary: Text
    new_product_plan: NewProductPlan

    @property
    def weekly_edition(self):
        return self.new_product_plan.weekly_edition


class NewProductReport(NewProductData, Presentation):
    pass


def describe_new_product(plan: NewProductPlan, query: Options) -> NewProductReport:
    writer = Writer()
    summary = f"{plan.market} · {plan.channel} · {plan.week}，可进入定义验证的候选共 {len(plan.candidates)} 个。"
    coverage = writer.add("观察范围", summary, "/new_product_plan/market_observation", "同市场同渠道周成交", "coverage")
    for i, option in enumerate(plan.candidates):
        refs = "、".join(r.model for r in option.references)
        people = "、".join(dict.fromkeys(a for r in option.references for a in r.audiences)) or "待验证"
        scenes = "、".join(dict.fromkeys(s for r in option.references for s in r.scenes)) or "待验证"
        required = "、".join(option.required[:3]) or "待用样机任务验证"
        qualifier = "首轮试验标准" if option.required_basis == "prototype_check" else "核心问题待核条件"
        optional = "、".join(option.optional[:3]) or "待核"
        label = f"{option.position.band} · {option.need} · {option.value}"
        detail = (f"待验目标人群 {people}，使用场景 {scenes}。用 {refs} 对照同题回应。"
                  f"{qualifier}为 {required}。可选规格先评审 {optional}。{option.defer[0]}")
        writer.add(label, detail, f"/new_product_plan/candidates/{i}", "同题需求、价值和价带证据", "conditional")
    writer.gaps.extend(plan.gaps)
    tips = (
        answer("候选价位怎样确定？", "现用同渠道已发布的观察价带作为试验范围。拟定实际零售价前核对需求、竞品在售与成本。", coverage),
        answer("有哪些标准应先实测？", "先用同题核心选购标准和明确使用场景比较样机与已列机型。缺少核心标准时先核任务与负责人。", coverage),
        answer("哪些能力可留到下一轮？", "先复核可选标准的独立收益和投入。研究范围以外的功能进入后续验证，当前仅确定样机范围。", coverage),
    )
    data = NewProductData(scope=plan.scope, version=plan.version, summary=summary, new_product_plan=plan)
    meta = writer.finish(data, f"{plan.market} · 新品定义候选", "候选按观察覆盖与同题证据排序。",
                         "结合实测与用户访谈决定是否进入新品试制。", tips, query)
    return NewProductReport(**data.model_dump(), **meta)
