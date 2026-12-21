"""Present a promotion brief while retaining the conditional program result."""

from typing import Literal

from pydantic import model_serializer, model_validator

from .brief import Finding, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, require
from .promotion_plan import PromotionPlan
from .promotion_review import PromotionReview, promotion_review
from .promotion_selection import PromotionSelection
from .retail import WeeklyEdition


class PromotionData(Record):
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition
    summary: Text
    status: Literal["draft", "partial", "screened"]
    promotion_plan: PromotionPlan | None = None
    promotion_review: PromotionReview | None = None
    promotion_selection: PromotionSelection | None = None

    @model_validator(mode="after")
    def check_mode(self):
        selection = self.status == "screened"
        require((self.promotion_selection is not None) == selection and
                (self.promotion_plan is None) == (self.promotion_review is None) == selection, "促销报告来源不一致")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        for key in ("promotion_selection", "promotion_plan", "promotion_review"):
            if getattr(self, key) is None:
                data.pop(key, None)
        return data


class PromotionReport(PromotionData, Presentation):
    def text(self):
        plan = self.promotion_plan
        if not plan:
            return super().text()
        return "\n\n".join((super().text(), "活动安排\n" + "\n".join(plan.schedule),
                            "观察指标\n" + "\n".join(plan.metrics)))


_GOALS = {"traffic": "获客试行", "inventory": "库存周转", "volume": "冲量测试"}
_TERMS = {"direct_rebate": "直减", "shop_coupon": "店铺券", "platform_coupon": "平台券"}
_REASONS = {
    "current_incomplete": "本期四周量额未报齐", "zero_units": "本期销量为零", "zero_revenue": "本期销额为零",
    "previous_incomplete": "前四周无完整可比基期", "zero_base": "基期量或额为零，不报增速",
    "volume_test": "量减且均价未降，先核试价条件",
    "price_already_lower": "均价已降仍减量，先查可售和权益", "gain": "同品牌增量对照，不能推断转单",
    "flat": "销量持平", "inventory_check": "仅核库存、账龄和清理目标", "traffic_check": "仅核流量和新客标识",
}


def _money(value):
    return "待核" if value is None else f"{value:,.2f} 元"


def _count(value):
    return "待核" if value is None else f"{value:,.0f} 台"


def _finding(writer, label, detail, *paths, confidence="conditional"):
    refs = tuple(writer.cite(detail, path, label) for path in paths)
    finding = Finding(label=label, detail=detail, evidence_refs=refs, confidence=confidence)
    writer.findings.append(finding)
    return finding


def _answer(question, row):
    return answer(question, row.detail, *row.evidence_refs)


def _member(row):
    change = row.contribution.matched_change
    detail = f"{row.model}，{_REASONS[row.reason]}。"
    if change:
        detail += (f"较前四周销量 {change.units_delta:+,f} 台，销额 {change.revenue_delta:+,.2f} 元。"
                   f"均价从 {_money(row.previous_price_cny)} 到 {_money(row.current_price_cny)}。")
    return detail


def selection_report(selection, query):
    w = Writer()
    w.gaps.extend(selection.limitations)
    rows = selection.members
    size = len(selection.candidate_skus)
    weeks = selection.portfolio_windows.current
    summary = (f"{selection.brand} · {selection.channel} · {_GOALS[selection.objective]}。"
               f"{weeks[0]} 至 {weeks[-1]} 查过 {len(rows)} 款授权本品。")
    summary += (f"先核 {size} 款试价候选。" if size else "暂未见可优先试价的减量款。") if (
        selection.objective == "volume") else "需先补目标证据，暂不推荐参加款。"
    paths = ["/promotion_selection/candidate_skus", "/promotion_selection/members"]
    lines = [_member(m) for m in rows[:min(5, size)]]
    if size > 5:
        lines.append(f"另有 {size - 5} 款候选，按完整清单核对。")
    if not lines:
        lines = ["不强选参加款。", _member(rows[0])]
    lead = _finding(w, "试销优先项", "".join(lines), *paths)
    excluded = [m for m in rows if m.reason != "volume_test"]
    examples = {}
    for row in excluded:
        examples.setdefault(row.reason, row)
    first = list(examples.values())[:3]
    detail = f"未选 {len(excluded)} 款。" + "".join(_member(m) for m in first)
    other = _finding(w, "反例与待核", detail, "/promotion_selection/excluded_skus", "/promotion_selection/members",
                     confidence="coverage")
    check = _finding(w, "谁承担补贴", selection.limitations[0] + "再核常规到手价、叠加规则、试行周数和预算。",
                     "/promotion_selection/limitations")
    if len(examples) > 3:
        _finding(w, "其他未选原因", "".join(_member(m) for m in list(examples.values())[3:]),
                 "/promotion_selection/members", confidence="coverage")
    data = PromotionData(version=selection.version, scope=selection.scope, weekly_edition=selection.weekly_edition,
                         summary=summary, status="screened", promotion_selection=selection)
    questions = (_answer("为什么选这些款？", lead), _answer("哪些款不宜直接参加？", other),
                 _answer("还缺什么试价条件？", check))
    meta = w.finish(data, "单渠道促销选款", "最新四周对照前四周。按主品牌与本品授权交集核查。",
                    "建议先核实可售库存、促销目标及券的实际出资方。", questions, query)
    return PromotionReport(**data.model_dump(), **meta)


def _split(term, split):
    parts = [f"{name} {_money(getattr(split, key))}" for key, name in (
        ("seller_cny", "商家"), ("brand_cny", "品牌"), ("platform_cny", "平台"), ("other_cny", "其他"))
        if getattr(split, key) is not None or key == "seller_cny"]
    if split.unassigned_cny:
        parts.append("未归属 " + _money(split.unassigned_cny))
    condition = "，假定符合「" + term.condition + "」" if term.condition else ""
    return f"{_TERMS[term.mechanism]} {_money(split.amount_cny)}（{'，'.join(parts)}{condition}）。"


def _trial(item, row):
    offer = item.offer
    current = item.baseline.baseline
    detail = (f"{item.model}，标价 {_money(offer.page_price_cny)}，常规到手价 {_money(offer.regular_hand_price_cny)}，"
              f"近四周成交均价 {_money(current.average_cny if current else None)}。"
              f"折算销额 {_money(item.revenue_reference_cny)}，常态保额需 {_count(row.regular_neutral_units)}。")
    if row.sibling:
        basis = "同场参促" if row.sibling_basis == "both_participate" else "仅按历史成交均价参照"
        detail += (f"同门 {item.baseline.sibling.model} {basis}，"
                   f"基准 {_money(row.sibling_regular_cny)}，对照价 {_money(row.sibling_hand_cny)}。")
        if not item.sibling_same_market:
            detail += "缺同市场依据，不认定实际冲突。"
    for variant in row.variants:
        detail += {"unconfirmed": "叠加待核，假设单用。", "exclusive": "互斥，单用。", "stacked": "假设可叠加。",
                   "pending": "优惠待核。", "single": "单项优惠。"}[variant.mode]
        detail += "".join(_split(offer.discounts[s.index], s) for s in variant.splits)
        detail += (f"试算到手价 {_money(variant.hand_cny)}，保额需 {_count(variant.neutral_units)}，"
                   f"商家承担 {_money(variant.seller_at_neutral_cny)}。")
        if variant.units_delta is not None:
            detail += f"相对折算量 {variant.units_delta:+,f} 台。"
        if variant.redemption_limit is not None:
            detail += f"预算最多核销 {_count(variant.redemption_limit)}。"
        detail += {"reversed": "同门价序可能反转。", "tied": "两款试算同价。", "was_equal": "基准同价，原无高低。",
                   "unknown": "同门价序待核。", "unchanged": "相对价序保持。", "not_requested": ""}[variant.sibling_order]
    return detail


def _budget_message(budget, schedule):
    detail = (f"商家预算 {_money(budget.budget_cny)}，已知小计 {_money(budget.known_seller_cny)}，"
              f"全单持平量对应商家承担 {_money(budget.required_cny)}。")
    detail += {"over": "超过整单预算。", "known_over": "只计已知部分也超预算。",
               "not_declared": "未给预算，不能判断投入是否足够。", "incomplete": "尚缺持平门槛或商家分摊。",
               "choose_offer": "待选定单券方案，不把不同方案相加。", "within": "持平量下未超过预算。"}[budget.status]
    if budget.balance_cny is not None:
        detail += f"余额 {_money(budget.balance_cny)}。"
    return detail + "下一次核销将超预算、同门触线或权益改变时暂停。" + schedule[-1]


def promotion_report(plan, query):
    review = promotion_review(plan)
    w = Writer()
    label = _GOALS.get(plan.brief.objective, "待选目标")
    summary = (f"{plan.channel} · {label} · {len(plan.items)} 款 · 计划 {plan.brief.duration_weeks} 个业务周。"
               + ("".join(review.alerts) or "仅作情景试算，核完投入和权益再试行。"))
    budget = _finding(w, "投入与停止条件", _budget_message(review.budget, plan.schedule), "/promotion_review/budget",
                      "/promotion_plan/brief", "/promotion_plan/schedule", "/promotion_review/items")
    terms, thresholds = [], []
    for i, (item, row) in enumerate(zip(plan.items, review.items, strict=True)):
        _finding(w, "常态与促销", _trial(item, row), f"/promotion_plan/items/{i}", f"/promotion_review/items/{i}",
                 "/promotion_plan/brief")
        for variant in row.variants:
            terms.append(f"{item.model} " + ("".join(_split(item.offer.discounts[s.index], s)
                                                      for s in variant.splits) or "优惠与分摊待核。"))
            thresholds.append(f"{item.model} 常态 {_count(row.regular_neutral_units)}，"
                              f"到手价 {_money(variant.hand_cny)} 时需 {_count(variant.neutral_units)}。")
        w.gaps.extend(f"{item.model} 的{gap}" for gap in item.gaps)
    w.gaps.extend(plan.gaps)
    w.gaps.append("只扣常态之外新增的优惠，按单台、每台全额核销试算。未声明的出资待核，券名不代表承担方。")
    if plan.brief.objective != "volume":
        w.gaps.append("保额门槛不能证明获客或库存消化效果。需独立核新客、流量、库存与账龄。")
    _finding(w, "试行与观察", plan.schedule[0] + plan.schedule[1] + plan.metrics[-1],
             "/promotion_plan/schedule", "/promotion_plan/metrics")
    def detail(lines):
        body = "".join(lines)
        if len(body) <= 1200:
            return body
        if len(lines[0]) > 1150:
            return "单项条件过长，请逐款核对原方案的优惠金额、出资方和适用条件。"
        return "先列首个情景。" + lines[0] + "其他机型或互斥情景请逐项核对原方案。"

    refs = (w.cite("逐款常规价与优惠", "/promotion_plan/items", "确认活动简报"),
            w.cite("按方案独立核出资和门槛", "/promotion_review/items", "同窗保额试算"))
    questions = (answer("钱由谁承担？", detail(terms), *refs),
                 answer("保额要卖几台？", detail(thresholds), *refs),
                 _answer("何时停券？", budget))
    data = PromotionData(version=plan.version, scope=plan.scope, weekly_edition=plan.weekly_edition,
                         summary=summary, status=plan.status, promotion_plan=plan, promotion_review=review)
    meta = w.finish(data, "单渠道促销方案", "按同一成交渠道近四周基准比较常态与促销，费用不含固定投入。",
                    "建议先核实分摊、库存、毛利与同门价序，试行中按核销进度复查预算。", questions, query)
    return PromotionReport(**data.model_dump(), **meta)
