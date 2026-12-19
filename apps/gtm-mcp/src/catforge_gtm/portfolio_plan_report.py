"""Introduce the candidate portfolio choices with their review gates."""

from collections import Counter

from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .portfolio_plan import PortfolioPlan

LABELS = {"core_sales_candidate": "主销候选", "upgrade_candidate": "升级候选",
          "coverage_candidate": "覆盖或补位候选", "verify": "分工待核"}


class PortfolioPlanData(Record):
    scope: ProductScope
    version: Text
    summary: Text
    portfolio_plan: PortfolioPlan

    @property
    def weekly_edition(self):
        return self.portfolio_plan.weekly_edition


class PortfolioPlanReport(PortfolioPlanData, Presentation):
    pass


def describe_portfolio_plan(plan: PortfolioPlan, query: Options) -> PortfolioPlanReport:
    counts = Counter(r.role for r in plan.roles)
    market = plan.business.selection.market or "冰箱品类"
    summary = (f"{market}在{plan.channel}评估 {len(plan.roles)} 款本品，"
               + "、".join(f"{name} {counts[role]} 款" for role, name in LABELS.items()) + "。")
    w = Writer()
    basis = w.add("已有机型分工", summary, "/portfolio_plan/roles", "本品名单、同题布局与可比成交", "conditional")
    for i, gap in enumerate(plan.gaps_to_investigate):
        detail = f"「{gap.need}」与「{gap.value}」的同档参考有 {len(gap.cell.market_reference)} 款。"
        detail += "本品已知资料不足，先补齐同档证据。" if gap.evidence_unknown else "核对是否值得试制补位。"
        w.add(f"{gap.cell.market} · {gap.cell.band}", detail, f"/portfolio_plan/gaps_to_investigate/{i}",
              "PR-04 和 CR-04 同档覆盖证据", "conditional")
    for i, role in enumerate(plan.roles):
        if role.role == "core_sales_candidate":
            w.add(f"主销候选 · {role.identity.model}", role.reasoning, f"/portfolio_plan/roles/{i}",
                  "BA-04 同渠道可比量与定位", "conditional")
    reviews = len(plan.replacement_reviews)
    w.add("合并与退出复核", f"当前有 {reviews} 对需要复核的重叠与下滑记录。先核库存、上市阶段和替换影响。",
          "/portfolio_plan/replacement_reviews", "原同档组合与可比销额变化", "conditional")
    models = {role.identity.sku: role.identity.model for role in plan.roles}
    for i, review in enumerate(plan.replacement_reviews[:2]):
        pair = "、".join(models[sku] for sku in review.overlap.own_skus)
        w.add("优先复核组合", f"{pair}。同档共有 {len(review.overlap.combinations)} 种已证组合。"
              + review.tests[0], f"/portfolio_plan/replacement_reviews/{i}", "同档交集和可比销额变化", "conditional")
    if plan.unknown_series:
        w.gaps.append(f"{len(plan.unknown_series)} 款仍缺可确认的系列，按机型和价带展示。")
    w.gaps.append("成本、库存、完整生命周期和实际款间替代需另核。")
    questions = (
        answer("怎样安排主销和升级？", "同基础市场先验证主销候选，升级款还需有更高价带的可核新增价值。", basis),
        answer("没有看到本品的价带要上新吗？", "先核补位方向、竞品实际在售、本品资料和目标买家，再决定是否试制。", basis),
        answer("可以直接合并或退出某一款吗？", "先在可控渠道核对库存、同题覆盖和替换下的组合量额，再决定是否替换。", basis),
    )
    data = PortfolioPlanData(scope=plan.scope, version=plan.version, summary=summary, portfolio_plan=plan)
    title = f"{market} · 产品线布局方案"
    context = f"定位价档使用 {plan.layout_week}，组合变化使用" + "、".join(plan.business.windows.current) + "。"
    meta = w.finish(data, title, context, plan.gates[0], questions, query)
    return PortfolioPlanReport(**data.model_dump(), **meta)
