"""PI-01 short prototype briefs and explicitly staged decisions."""

from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .new_product import NewProductPlan
from .new_product_paths import ROUTES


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
    if plan.review:
        return _decision_report(plan, query)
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


LABELS = dict(zip(ROUTES, ("先核现款", "先试改款", "新品假设", "先补证据")))
STRENGTH = {"own_overrepresented": "本品销额份额相对偏高", "competitor_overrepresented": "本品销额份额相对偏低",
            "balanced": "差异未达门槛", "insufficient": "样本或分母不足", "own_not_observed": "只见对手成交",
            "competitor_not_observed": "只见本品成交", "none_observed": "无可分档成交"}


def _join(items):
    return "、".join(items[:2]) or "待核"


def _price(plan):
    review = plan.review
    if not review.rules:
        return plan.gaps[0] + "请先核本版分界及发布渠道，不使用别版或相邻市场的价位。"
    rule = review.rules
    return (f"用{plan.price_period}发布的{'、'.join(rule.labels)}档位，分界为"
            f"{'、'.join(map(str, rule.cuts))}元。按{plan.week}同渠道同款销额除以销量，"
            f"未舍入均价等于分界归高档。{len(review.unpriced)}款无法分档，不能按零价算。")


def _supply(review, example):
    decision = review.directions[example.index]
    cell, own = decision.cell, example.existing
    if own:
        p = own.response
        source = f"{p.model}在「{p.standard}」下回应「{p.quote}」，前提为{_join(p.prerequisites)}。"
        if own.state == "limited":
            source += f"记录为「{p.support}」。"
    elif cell.own:
        source = "同题布局有" + _join([review.roster[s].model for s in cell.own]) + "。先核对是否在相同战场回应同一标准。"
    elif cell.unresolved:
        source = "待核本品包括" + _join([review.roster[s].model if s in review.roster else s for s in cell.unresolved]) + "。"
    else:
        source = f"同档本品{len(cell.own_scope)}款，尚未取得同题同条件的现款依据。"
    return f"{cell.band} · {example.need}。{source}{decision.reason}"


def _brief(review, example):
    decision = review.directions[example.index]
    target = example.reference
    if not target:
        return _supply(review, example)
    p = target.response
    requirement = "拟保住" if target.core else "仅做首轮试验，先核"
    return (f"{decision.cell.band} · {example.need}。为{_join(target.people)}在{_join(target.scenes)}"
            f"解决「{_join(target.tasks)}」。对照{p.model}的「{p.quote}」，条件为{_join(p.prerequisites)}。"
            f"{requirement}「{p.standard}」。试验「{example.value}」能否比现款更好完成该任务。{decision.reason}")


def _tradeoff(review, example):
    row = review.directions[example.index]
    group = row.cell
    detail = (f"同题组合去重{group.observed_cells}/{group.expected_cells}款，"
              f"本周观察销额{group.observed_revenue:,.2f}元。")
    if example.strength:
        s = example.strength
        detail += f"{example.field}同档本品{len(s.own_skus)}款、对手{len(s.competitor_skus)}款，{STRENGTH[s.at_five]}。"
        if s.at_five in ("balanced", "own_overrepresented", "competitor_overrepresented"):
            detail += f"本品份额比同场渠道基准相差{s.gap_pp:+.2f}个百分点。"
    if row.removed:
        name = review.roster[row.removed].model
        detail += (f"移去{name}后，余下{len(row.supported) - 1}款同条件参照，观察销额{row.remaining_revenue:,.2f}元。"
                   if row.remaining_revenue is not None else f"移去{name}就没有合格对照，不能凭单款立项。")
        if len(row.supported) == 2:
            detail += "只剩单款，需再找独立样本。"
    else:
        detail += "缺完整的同条件核心参照，先核实参数、场景和适用范围。"
    return detail


def _decision_report(plan, query):
    w, r = Writer(), plan.review
    counts = r.totals
    prefix = f"{plan.market} · {plan.channel} · {plan.week}"
    if plan.selected_band:
        prefix += " · " + plan.selected_band
    if plan.selected_need:
        prefix += " · " + plan.selected_need
    if not r.directions:
        conclusion = plan.gaps[0]
    elif counts["prototype"]:
        conclusion = "先查现款和供给，保留新品验证方向，暂不立项。"
    elif counts["existing"] == len(r.directions):
        conclusion = "各方向都有现款回应，先核能否承接，暂不新增。"
    else:
        conclusion = "先核现款、同档供给与未决条件。现有证据不足以另开一款。"
    summary = f"{prefix}。{conclusion}"
    if r.directions:
        text = "、".join(f"{LABELS[k]}{counts[k]}项" for k in ROUTES)
        market = plan.market_observation.current
        text += (f"。展开{len(r.examples)}/{len(r.directions)}项，按路径保留反例，同档同需求的试验只展开一项。"
                 f"市场周报{market.observed_cells}/{market.expected_cells}款，销额有效{market.revenue_cells}款，"
                 f"销量有效{market.units_cells}款。所选组合并集{len(r.combined_skus)}款，销额{r.combined.revenue:,.2f}元。")
    else:
        text = "请核对市场登记名、渠道、需求编码和同版分档条件。没有候选不代表没有需求。"
    overview = w.add("选择依据", text, "/new_product_plan/review", "同版布局和渠道周表", "coverage")
    location = "/new_product_plan/review/examples/"
    price = _price(plan)
    if r.examples:
        first = _supply(r, r.examples[0])
        supply = w.add("现款能否承担", first, location + "0", "同题本品与反例", "conditional")
        priority = next((i for i, e in enumerate(r.examples) if r.directions[e.index].action == "prototype"),
                        next((i for i, e in enumerate(r.examples) if e.index in r.trials), 0))
        example = r.examples[priority]
        for i, e in enumerate(r.examples):
            if i and e.index not in r.trials:
                w.add(LABELS[r.directions[e.index].action], _supply(r, e), location + str(i), "备选路径", "conditional")
            if e.index in r.trials:
                w.add(LABELS[r.directions[e.index].action], _brief(r, e), location + str(i), "同题直接回应及原文", "conditional")
        stability = _tradeoff(r, example)
        w.add("对照能否成立", stability, location + str(priority), "同档样本及撤去主参照", "conditional")
        test = ("产品经理确认任务。渠道排除缺货。工程同条件对照现款、改款和样机，原有任务也须通过。"
                "暂缓没有独立收益的附加功能。现款可用、改款达标或成本超限时停止新增。")
        if example.reference:
            test = f"先核「{example.reference.response.standard}」。" + test
    else:
        first = "当前无法对齐同档本品和同题标准。须核实在售、渠道库存与直接回应，不能断言现款不行。"
        supply = w.cite(first, "/new_product_plan/review/roster", "本次市场名单与未分档成员")
        test = "先补同版分界、同款选择标准、厂家原文和使用条件，再比较现款、改款和样机。"
    pricing = w.add("价位依据", price, "/new_product_plan/review/" + ("rules" if r.rules else "unpriced"),
                    "发布分界与单周均价", "coverage")
    check = w.add("试样与停止条件", test, location + str(priority) if r.examples else "/new_product_plan/review/directions",
                  "同题标准与试验建议", "conditional")
    w.gaps.extend(plan.gaps)
    tips = (answer("为什么不先用现款？", first, supply), answer("候选价位怎样确定？", price, pricing),
            answer("样机先验什么，何时停止？", test, check))
    data = NewProductData(scope=plan.scope, version=plan.version, summary=summary, new_product_plan=plan)
    meta = w.finish(data, f"{plan.market} · 新品定义书", "本周按授权机型去重。优先核查会改变取舍的反例。",
                    "核实在售和同条件对照，未过关前不定目标价或立项。", tips, query)
    return NewProductReport(**data.model_dump(), **meta)
