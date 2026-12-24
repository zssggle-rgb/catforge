"""PS-02 trial offers based on same-channel PS-01 and BA-04 receipts."""

from collections import defaultdict
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_validator

from .catalog import ProductScope, Record, Selector, Text, require
from .market_size import MarketStudy, SizingFilter, Windows, week_windows
from .portfolio import Portfolio, SKUContribution, read_portfolio
from .price_adjustment import PriceAdjustment, read_price_adjustment
from .release import Snapshot
from .retail import WeeklyEdition, mean, monday

Money = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2)]
CENT = Decimal("0.01")


class Discount(Record):
    mechanism: Literal["direct_rebate", "shop_coupon", "platform_coupon"]
    amount_cny: Money = Field(gt=0)
    seller_cny: Money | None = None
    platform_cny: Money | None = None
    brand_cny: Money | None = None
    other_cny: Money | None = None
    condition: Text | None = None

    @model_validator(mode="after")
    def validate_funding(self):
        shares = (self.seller_cny, self.platform_cny, self.brand_cny, self.other_cny)
        require(sum(v for v in shares if v is not None) <= self.amount_cny, "各方承担合计不能超过优惠面额")
        return self


class OfferInput(Record):
    sku: Text = Field(max_length=256)
    sibling: Text | None = Field(default=None, max_length=256)
    page_price_cny: Money | None = Field(default=None, gt=0)
    regular_hand_price_cny: Money | None = Field(default=None, gt=0)
    discounts: tuple[Discount, ...] = Field(default=(), max_length=3)
    can_stack: StrictBool | None = None

    @model_validator(mode="after")
    def validate_terms(self):
        require(self.sibling != self.sku, "对照款不能与参加款相同")
        if self.page_price_cny is not None and self.regular_hand_price_cny is not None:
            require(0 < self.regular_hand_price_cny <= self.page_price_cny, "常规到手价须为正且不高于参考标价")
        mechanisms = {item.mechanism for item in self.discounts}
        require(len(mechanisms) == len(self.discounts), "同种优惠需合并为一项")
        return self


class PromotionInput(Record):
    objective: Literal["traffic", "inventory", "volume"] | None = None
    duration_weeks: int = Field(default=1, ge=1, le=4, strict=True)
    seller_budget_cny: Money | None = None
    items: tuple[OfferInput, ...] = Field(min_length=1, max_length=5)

    @model_validator(mode="after")
    def validate_items(self):
        require(len({item.sku for item in self.items}) == len(self.items), "同一款促销机型重复")
        return self


class PromotionItem(Record):
    offer: OfferInput
    model: Text
    baseline: PriceAdjustment
    portfolio_sku: SKUContribution
    promotional_hand_price_cny: Decimal | None
    revenue_reference_cny: Decimal | None
    revenue_neutral_units: Decimal | None
    seller_outlay_at_neutral_cny: Decimal | None
    sibling_price_order_changes: bool | None
    sibling_same_market: bool | None
    gaps: tuple[Text, ...]


class PromotionPlan(Record):
    question_id: Literal["PS-02"] = "PS-02"
    method_version: Literal["1.0"] = "1.0"
    source_methods: dict[Text, Text]
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition
    channel: Text
    portfolio_windows: Windows
    brief: PromotionInput
    status: Literal["draft", "partial"]
    items: tuple[PromotionItem, ...]
    total_seller_outlay_at_neutral_cny: Decimal | None
    within_declared_budget: bool | None
    schedule: tuple[Text, ...]
    metrics: tuple[Text, ...]
    gaps: tuple[Text, ...]


def threshold(reference, price):
    if reference is None or price is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 64
        count = (reference / price).to_integral_value(rounding=ROUND_CEILING)
        require((count - 1) * price < reference <= count * price, "持平量未通过整台验算")
        return count


def hand_price(offer, discounts):
    if offer.regular_hand_price_cny is None or not discounts:
        return None
    hand = offer.regular_hand_price_cny - sum(item.amount_cny for item in discounts)
    require(hand > 0, "优惠合计需低于常规到手价")
    return hand


def _item(base, evidence, offer, weeks, comparable):
    gaps = []
    hand = None
    if offer.regular_hand_price_cny and offer.discounts and (len(offer.discounts) == 1 or offer.can_stack is True):
        hand = hand_price(offer, offer.discounts)
    else:
        gaps.append("常规到手价、优惠力度或能否叠加仍待核对。")
    reference = None
    if base.baseline and base.baseline.revenue and base.baseline.units:
        reference = (base.baseline.revenue * Decimal(weeks) / 4).quantize(CENT, rounding=ROUND_HALF_UP) or None
    if reference is None:
        gaps.append("同渠道四周成交缺报、量额为零或折算销额不足一分，持平门槛待核。")
    neutral = threshold(reference, hand)
    funding = tuple(item.seller_cny for item in offer.discounts)
    spend = None
    if funding and all(amount is not None for amount in funding) and neutral is not None:
        spend = sum(funding) * neutral
    else:
        gaps.append("商家承担或销额持平销量待确认，活动费用留空。")
    return PromotionItem(offer=offer, model=base.product.model, baseline=base, portfolio_sku=evidence,
                         promotional_hand_price_cny=hand, revenue_reference_cny=reference,
                         revenue_neutral_units=neutral, seller_outlay_at_neutral_cny=spend,
                         sibling_price_order_changes=None, sibling_same_market=comparable, gaps=tuple(gaps))


def sibling_prices(item, offers):
    sku = item.offer.sibling
    if sku in offers:
        other = offers[sku]
        return other.offer.regular_hand_price_cny, other.promotional_hand_price_cny
    baseline = item.baseline.sibling_baseline
    observed = baseline.average_cny if baseline and baseline.average_cny else None
    return observed, observed


def compare_joint_prices(item, offers, hand):
    anchor, after = sibling_prices(item, offers)
    normal = item.offer.regular_hand_price_cny
    if not item.offer.sibling:
        return "not_requested"
    if None in (normal, hand, anchor, after):
        return "unknown"
    if normal == anchor:
        return "was_equal"
    if hand == after:
        return "tied"
    return "reversed" if (normal > anchor) != (hand > after) else "unchanged"


def _verify_period(period, weeks, row):
    totals = row.current
    require(period and period.expected_weeks == 4 and
            (monday(period.first_week), monday(period.last_week)) == (monday(weeks[0]), monday(weeks[-1]))
            and period.reported_volume_weeks == totals.units_cells
            and period.reported_revenue_weeks == totals.revenue_cells
            and period.units == (totals.units if totals.units_cells == 4 else None)
            and period.revenue == (totals.revenue if totals.revenue_cells == 4 else None)
            and period.average_cny == mean(period.units, period.revenue)
            and len(period.evidence_ids) == len(set(period.evidence_ids)) == totals.observed_cells
            and set(period.evidence_ids) <= set(row.evidence_ids), "组合和调价基线周窗或量额证据不一致")


def build_promotion_plan(portfolio: Portfolio, prices: dict[str, PriceAdjustment], channel: str,
                         brief: PromotionInput) -> PromotionPlan:
    require(portfolio.windows == week_windows(portfolio.weekly_edition, SizingFilter(weeks=4))
            and prices.keys() == {offer.sku for offer in brief.items},
            "促销计划需四周组合及同一授权机型集")
    existing = next((entry for entry in portfolio.channels if entry.channel == channel), None)
    require(existing is not None, "所选渠道缺少本品组合结果")
    by_sku = {row.sku: row for row in existing.products}
    roster = {row.sku: row for row in portfolio.members}
    require(roster.keys() == by_sku.keys() and len(roster) == len(portfolio.members) == len(existing.products),
            "授权组合与单款记录不一致")
    items = []
    for offer in brief.items:
        base = prices[offer.sku]
        evidence = by_sku.get(offer.sku)
        require(evidence and base.product.sku == offer.sku and base.weekly_edition == portfolio.weekly_edition
                and base.scope == portfolio.scope and base.version == portfolio.version and base.channel == channel,
                "促销对象或 PS-01、BA-04 的授权、渠道、版本不一致")
        member = roster[offer.sku]
        require(base.product.model == member.model and base.product.brand == member.brand and not base.competitor
                and (base.observed_trend is None or base.observed_trend.current == base.baseline),
                "促销款与原始调价身份不一致")
        _verify_period(base.baseline, portfolio.windows.current, evidence)
        comparable = None
        if offer.sibling:
            other = roster.get(offer.sibling)
            require(other and base.sibling and base.sibling.sku == other.sku and base.sibling.model == other.model
                    and base.sibling.brand == other.brand, "同门对照款未按原角色绑定")
            _verify_period(base.sibling_baseline, portfolio.windows.current, by_sku[other.sku])
            comparable = bool(member.market and member.market == other.market)
        else:
            require(base.sibling is None and base.sibling_baseline is None, "未指名的同门不能代入")
        items.append(_item(base, evidence, offer, brief.duration_weeks, comparable))
    require(len({item.baseline.product.sku for item in items}) == len(items), "同款促销机型重复")
    offers = {item.offer.sku: item for item in items}
    for i, item in enumerate(items):
        status = compare_joint_prices(item, offers, item.promotional_hand_price_cny)
        changed = None if status in ("not_requested", "unknown") else status != "unchanged"
        if status == "was_equal":
            changed = item.promotional_hand_price_cny != sibling_prices(item, offers)[1]
        items[i] = item.model_copy(update={"sibling_price_order_changes": changed})
    costs = tuple(item.seller_outlay_at_neutral_cny for item in items)
    total = sum(costs) if all(cost is not None for cost in costs) else None
    budget_ok = total <= brief.seller_budget_cny if total is not None and brief.seller_budget_cny is not None else None
    ready = brief.objective is not None and budget_ok is True and all(not item.gaps for item in items)
    return PromotionPlan(source_methods={"BA-04": portfolio.method_version, "PS-01": next(iter(prices.values())).method_version},
                         version=portfolio.version, scope=portfolio.scope, weekly_edition=portfolio.weekly_edition,
                         channel=channel, portfolio_windows=portfolio.windows, brief=brief,
                         status="draft" if ready else "partial", items=items,
                         total_seller_outlay_at_neutral_cny=total, within_declared_budget=budget_ok,
                         schedule=("上线前确认可购库存、优惠规则、活动范围和商家承担额。",
                                   f"试行 {brief.duration_weeks} 个完整业务周，记录实付、成交、权益和店铺覆盖。",
                                   "检查本款及同门量额、价差和预算消耗。触发费用或价序预警时暂停优惠。",
                                   "结束后恢复核准常规条件，按原口径复核销量、销额和同门变化。"),
                         metrics=("同渠道活动成交销量与销额、实际到手价与优惠使用覆盖。",
                                  "达到同期观察销额所需的销量、商家实际承担额与预算余额。",
                                  "同门和可比本品组合的同期销量、销额及价序；替代关系需独立证据。"),
                         gaps=("同期销额基准按近四周观察均值折算到计划周数。实际活动价、资金分账、毛利和反馈各自核验。",
                               "计划目标与预算由调用方提供。实际库存、排期与试行条件需业务方审核。"))


def read_promotion_plan(snapshot: Snapshot, study: MarketStudy, channel: str, brief: PromotionInput) -> PromotionPlan:
    portfolio = read_portfolio(snapshot, study, channel=channel)
    prices = {offer.sku: read_price_adjustment(snapshot, Selector(role="own", value=offer.sku), channel=channel,
              step_pct=Decimal(5), sibling=Selector(role="own", value=offer.sibling) if offer.sibling else None,
              version=portfolio.version) for offer in brief.items}
    # A portfolio row carries both windows. Check the current observations
    # separately so that equal totals cannot conceal evidence from a prior week.
    current = defaultdict(list)
    for row in study.observations:
        if row.channel == channel and row.week in portfolio.windows.current:
            current[row.sku].append(row.evidence_id)
    for base in prices.values():
        for product, period in ((base.product, base.baseline), (base.sibling, base.sibling_baseline)):
            if product:
                require(period and sorted(current[product.sku]) == sorted(period.evidence_ids),
                        "当前四周逐款成交证据与调价基线不一致")
    with localcontext() as ctx:
        ctx.prec = 64
        return build_promotion_plan(portfolio, prices, channel, brief)
