"""PS-02 unit funding, alternative offers, same-order revenue thresholds and stop rules."""

from decimal import Decimal, localcontext
from typing import Literal

from .catalog import Record, Text, require
from .promotion_plan import PromotionPlan, compare_joint_prices, hand_price, sibling_prices, threshold


class Split(Record):
    index: int
    amount_cny: Decimal
    seller_cny: Decimal | None
    platform_cny: Decimal | None
    brand_cny: Decimal | None
    other_cny: Decimal | None
    unassigned_cny: Decimal


class Variant(Record):
    mode: Literal["single", "stacked", "exclusive", "unconfirmed", "pending"]
    splits: tuple[Split, ...]
    hand_cny: Decimal | None
    neutral_units: Decimal | None
    units_delta: Decimal | None
    seller_per_unit_cny: Decimal | None
    seller_at_neutral_cny: Decimal | None
    known_seller_cny: Decimal | None
    redemption_limit: Decimal | None
    sibling_order: Literal["not_requested", "unknown", "was_equal", "tied", "reversed", "unchanged"]


class Trial(Record):
    sku: Text
    sibling: Text | None
    sibling_basis: Literal["both_participate", "observed", "not_requested"]
    sibling_regular_cny: Decimal | None
    sibling_hand_cny: Decimal | None
    baseline_units: Decimal | None
    regular_neutral_units: Decimal | None
    variants: tuple[Variant, ...]


class Budget(Record):
    status: Literal["not_declared", "incomplete", "over", "known_over", "within", "choose_offer"]
    budget_cny: Decimal | None
    known_seller_cny: Decimal | None
    required_cny: Decimal | None
    balance_cny: Decimal | None


class PromotionReview(Record):
    method_version: Literal["1.0"] = "1.0"
    channel: Text
    version: Text
    weekly_version: Text
    items: tuple[Trial, ...]
    budget: Budget
    alerts: tuple[Text, ...]


def funding_breakdown(i, term):
    shares = (term.seller_cny, term.platform_cny, term.brand_cny, term.other_cny)
    residual = term.amount_cny - sum(v for v in shares if v is not None)
    require(residual >= 0, "分摊金额超过单件优惠")
    return Split(index=i, amount_cny=term.amount_cny, seller_cny=term.seller_cny, platform_cny=term.platform_cny,
                 brand_cny=term.brand_cny, other_cny=term.other_cny, unassigned_cny=residual)


def _variant(item, offers, units, budget, mode, indexes):
    discounts = item.offer.discounts
    splits = tuple(funding_breakdown(i, discounts[i]) for i in indexes)
    hand = hand_price(item.offer, [discounts[i] for i in indexes])
    count = threshold(item.revenue_reference_cny, hand)
    declared = [s.seller_cny for s in splits if s.seller_cny is not None]
    seller = sum(declared) if splits and len(declared) == len(splits) else None
    return Variant(
        mode=mode, splits=splits, hand_cny=hand, neutral_units=count,
        units_delta=count - units if count is not None else None,
        seller_per_unit_cny=seller,
        seller_at_neutral_cny=seller * count if seller is not None and count is not None else None,
        known_seller_cny=sum(declared) * count if declared and count is not None else None,
        redemption_limit=budget // seller if budget is not None and seller else None,
        sibling_order=compare_joint_prices(item, offers, hand))


def offer_variants(plan, item, offers):
    offer = item.offer
    n = len(offer.discounts)
    units = item.baseline.baseline.units * plan.brief.duration_weeks / 4 if item.revenue_reference_cny else None
    budget = plan.brief.seller_budget_cny if len(offers) == 1 else None
    if n > 1 and offer.can_stack is not True:
        mode = "exclusive" if offer.can_stack is False else "unconfirmed"
        variants = tuple(_variant(item, offers, units, budget, mode, (i,)) for i in range(n))
    else:
        mode = "stacked" if n > 1 else "single" if n else "pending"
        variants = (_variant(item, offers, units, budget, mode, range(n)),)
        require((variants[0].hand_cny, variants[0].neutral_units, variants[0].seller_at_neutral_cny) ==
                (item.promotional_hand_price_cny, item.revenue_neutral_units, item.seller_outlay_at_neutral_cny),
                "单款活动条件与持平门槛不符")
    prior, after = sibling_prices(item, offers)
    return Trial(sku=offer.sku, sibling=offer.sibling,
                 sibling_basis="both_participate" if offer.sibling in offers else
                 "observed" if offer.sibling else "not_requested",
                 sibling_regular_cny=prior, sibling_hand_cny=after, baseline_units=units,
                 regular_neutral_units=threshold(item.revenue_reference_cny, offer.regular_hand_price_cny),
                 variants=variants)


def budget_review(plan, items):
    budget = plan.brief.seller_budget_cny
    # Mutually exclusive cases are alternatives. Count only fixed, independently known costs.
    fixed = [row.variants[0] for row in items if len(row.variants) == 1]
    known = [v.known_seller_cny for v in fixed if v.known_seller_cny is not None]
    subtotal = sum(known) if known else None
    total = plan.total_seller_outlay_at_neutral_cny
    if total is not None:
        require(len(fixed) == len(items) and subtotal == total, "多款费用与逐款持平门槛不符")
    balance = budget - total if budget is not None and total is not None else None
    status = ("not_declared" if budget is None else "over" if balance is not None and balance < 0 else
              "known_over" if subtotal is not None and subtotal > budget else
              "choose_offer" if len(fixed) < len(items) else "incomplete" if total is None else "within")
    return Budget(status=status, budget_cny=budget, known_seller_cny=subtotal, required_cny=total, balance_cny=balance)


def promotion_review(plan: PromotionPlan):
    with localcontext() as ctx:
        ctx.prec = 64
        offers = {r.offer.sku: r for r in plan.items}
        rows = tuple(offer_variants(plan, item, offers) for item in plan.items)
        budget = budget_review(plan, rows)
    alerts = []
    if budget.status in ("over", "known_over"):
        alerts.append("已知商家投入超过预算，先暂停。")
    for item, row in zip(plan.items, rows, strict=True):
        if any(v.sibling_order in ("reversed", "tied") for v in row.variants):
            alerts.append(f"{item.model} 存在同门反转或同价情景，先核权益及可比性。")
        if any(v.redemption_limit is not None and v.neutral_units is not None and
               v.redemption_limit < v.neutral_units for v in row.variants) and budget.status == "choose_offer":
            alerts.append(f"{item.model} 有单券情景超过预算，先排除该项。")
    return PromotionReview(version=plan.version, weekly_version=plan.weekly_edition.version, channel=plan.channel,
                           items=rows, budget=budget, alerts=alerts)
