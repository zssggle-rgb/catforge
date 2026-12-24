"""PS-03 review of all comparable pairs before selecting a short manager report."""

from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import combinations, product
from typing import Literal

from .catalog import Record, Text, require
from .pricing_ladder import PricingLadder, price_ratio
from .pricing_trial import PricingTrial, TrialPrice, after_price


class OrderReview(Record):
    basis: Literal["trial", "channel"]
    lower_sku: Text
    upper_sku: Text
    adjacent_index: int | None
    status: Literal["base_tie", "reversed", "tied", "narrowed", "unchanged", "widened", "unknown"]
    before_gap_cny: Decimal
    after_gap_cny: Decimal | None
    revenue_cny: Decimal | None
    shared: tuple[tuple[Text, Text], ...]
    upper_only: tuple[tuple[Text, Text], ...]


class Counterfactual(Record):
    removed_sku: Text
    removed_term: int | None
    prices_cny: dict[Text, Decimal]
    comparisons: tuple[OrderReview, ...]


class RangeReview(Record):
    left: int
    right: int
    relation: Literal["overlap", "touch", "separate"]
    width_cny: Decimal
    inside: tuple[Text, ...]


class TierReview(Record):
    tier: int
    status: Literal["observed_gap", "check_unknown", "no_reference"]
    unresolved: tuple[Text, ...]
    lower_tier: int | None
    upper_tier: int | None
    shared: tuple[tuple[Text, Text], ...]


class PricingReview(Record):
    method_version: Literal["1.0"] = "1.0"
    version: Text
    weekly_version: Text
    week: Text
    channel: Text
    compare_channel: Text | None
    bands_available: bool
    items: tuple[TrialPrice, ...]
    comparisons: tuple[OrderReview, ...]
    withdrawals: tuple[Counterfactual, ...]
    series: tuple[RangeReview, ...]
    vacancies: tuple[TierReview, ...]
    missing_price: dict[Text, Literal["missing", "zero_units", "zero_revenue", "unknown_market", "no_band"]]
    risk_skus: tuple[Text, ...]
    risk_revenue_cny: Decimal | None
    limitations: tuple[Text, ...]


def _decimal(value):
    if value is None:
        return None
    with localcontext() as context:
        context.prec = 50
        return Decimal(value.numerator) / Decimal(value.denominator)


def compare_order(low, high, before, after, index=None):
    """Use exact ratios for signs even if the two displayed prices are equal."""
    gap = before[high.sku] - before[low.sku]
    require(gap >= 0, "原始价序相反")
    first, second = after.get(low.sku), after.get(high.sku)
    change = None if first is None or second is None else second - first
    status = ("base_tie" if not gap else "unknown" if change is None else "reversed" if change < 0
              else "tied" if not change else "narrowed" if change < gap else "unchanged" if change == gap
              else "widened")
    left, right = ({(p.value, p.need) for p in m.pairs if p.question_nodes} for m in (low, high))
    revenues = [m.transaction.amount if m.transaction else None for m in (low, high)]
    return OrderReview(
        basis="channel" if index is not None else "trial", adjacent_index=index,
        lower_sku=low.sku, upper_sku=high.sku, status=status,
        before_gap_cny=_decimal(gap), after_gap_cny=_decimal(change),
        revenue_cny=sum(revenues) if None not in revenues else None,
        shared=sorted(left & right), upper_only=sorted(right - left) if left and right else (),
    )


def review_ranges(data):
    for (i, a), (j, b) in combinations(enumerate(data.series_ranges), 2):
        if (a.brand, a.market) != (b.brand, b.market):
            continue
        prices = {sku: price_ratio(data.members[sku].transaction) for sku in (*a.priced_skus, *b.priced_skus)}
        low = max(prices[group.priced_skus[0]] for group in (a, b))
        high = min(prices[group.priced_skus[-1]] for group in (a, b))
        yield RangeReview(left=i, right=j, width_cny=_decimal(abs(high - low)),
                          relation="overlap" if high > low else "touch" if high == low else "separate",
                          inside=sorted(k for k, value in prices.items() if low <= value <= high))


def _vacancies(data):
    for index, tier in enumerate(data.tiers):
        if tier.selected_own:
            continue
        unresolved = sorted(k for k, m in data.members.items() if m.in_brand_scope
                            and (not m.market or (m.market == tier.market and not m.band)))
        occupied = [i for i, row in enumerate(data.tiers) if row.market == tier.market and row.selected_own]
        lower = max((i for i in occupied if i < index), default=None)
        upper = min((i for i in occupied if i > index), default=None)

        def links(t):
            return {(p.value, p.need) for k in data.tiers[t].selected_own
                    for p in data.members[k].pairs if p.question_nodes} if t is not None else set()

        yield TierReview(tier=index, unresolved=unresolved, lower_tier=lower, upper_tier=upper,
                         shared=sorted(links(lower) & links(upper)),
                         status="no_reference" if not tier.market_members else
                         "check_unknown" if unresolved else "observed_gap")


def _sort_key(row):
    risk = {"reversed": 0, "tied": 1, "narrowed": 2, "base_tie": 3, "unknown": 4, "unchanged": 5, "widened": 6}
    return (risk[row.status] >= 2, risk[row.status] > 2, row.basis != "trial", risk[row.status],
            row.revenue_cny is None, -(row.revenue_cny or 0),
            row.lower_sku, row.upper_sku)


def review_trial(data: PricingLadder, trial: PricingTrial):
    items = tuple(TrialPrice(**row.model_dump(), before_cny=Decimal(row.basis_cny), after_cny=after_price(row))
                  for row in trial.items)
    selected = {item.sku for item in items}
    for item in items:
        m = data.members.get(item.sku)
        require(m and m.role == "own" and m.in_brand_scope and m.market and m.model == item.model
                and m.brand == item.brand and item.channel == data.channel, "试价对象与同版授权组合不符")
    market = data.members[items[0].sku].market
    require(all(data.members[k].market == market for k in selected), "试价须为同一基础市场")
    if not data.tiers or any(not data.members[k].band for k in selected):
        return items, (), ()
    # Starting prices are fixed before any substitution. Other members retain their
    # observed weekly reference, never a supposed approved regular price.
    before = {k: price_ratio(m.transaction) for k, m in data.members.items()
              if m.in_brand_scope and m.market == market and m.brand == items[0].brand and m.band}
    before.update({i.sku: Fraction(i.before_cny) for i in items})
    order = sorted(before, key=lambda k: (before[k], k))
    pairs = {(a, b) if (before[a], a) < (before[b], b) else (b, a)
             for a, b in product(selected, order) if a != b}
    if len(items) == 1:
        one, = items
        sign = 1 if one.role == "upper" else -1
        require(any((before[one.sku] - value) * sign > 0 for value in before.values()),
                "缺少支持指定高低角色的同组原始参照")

    def compare(prices):
        after = before | {k: Fraction(v) for k, v in prices.items()}
        rows = (compare_order(data.members[a], data.members[b], before, after) for a, b in pairs)
        return tuple(sorted(rows, key=_sort_key))

    current = {row.sku: row.after_cny for row in items}
    withdrawals = []
    for item in items:
        for index in range(len(item.discounts)) if item.discounts else (None,):
            restored = after_price(item, index) if index is not None else item.before_cny
            revised = current | {item.sku: restored}
            withdrawals.append(Counterfactual(removed_sku=item.sku, removed_term=index,
                                             prices_cny=revised, comparisons=compare(revised)))
    return items, compare(current), tuple(withdrawals)


def _missing(member):
    row = member.transaction
    if row is None or row.quantity is None or row.amount is None:
        return "missing"
    if row.quantity == 0:
        return "zero_units"
    if row.amount == 0:
        return "zero_revenue"
    return "no_band" if member.market else "unknown_market"


def pricing_review(data: PricingLadder, trial: PricingTrial | None = None) -> PricingReview:
    items, trials, withdrawals = review_trial(data, trial) if trial else ((), (), ())
    current = {k: price_ratio(m.transaction) for k, m in data.members.items()}
    other = {k: price_ratio(m.compare_transaction) for k, m in data.members.items()}
    rows = list(trials)
    if data.tiers:
        for i, pair in enumerate(data.adjacent):
            rows.append(compare_order(data.members[pair.lower_sku], data.members[pair.upper_sku], current, other, i))
    rows.sort(key=_sort_key)
    risk = sorted({sku for pair in rows if pair.status in ("tied", "reversed", "narrowed")
                   for sku in (pair.lower_sku, pair.upper_sku)})
    limits = ["成交均价不代表执行价。未核关键规格、权益、成本与价格权限，不能认定政策倒挂或批准活动。"]
    if not data.tiers:
        limits.append("本版缺少该渠道的价格带分界，无法核对价序、系列重叠或缺档。")
    elif trial and not trials:
        limits.append("点名款缺可比成交或档位，本次仅列假设价，不判断越档。")
    if items:
        limits.append("活动条件均为假设。其他款沿用同周观察均价，叠加按输入顺序逐项取分。")
    return PricingReview(
        version=data.version, weekly_version=data.weekly_edition.version, week=data.week, channel=data.channel,
        compare_channel=data.compare_channel, bands_available=bool(data.tiers), comparisons=rows, items=items,
        withdrawals=withdrawals, series=tuple(review_ranges(data)) if data.tiers else (),
        vacancies=tuple(_vacancies(data)), missing_price={k: _missing(m) for k, m in data.members.items() if not m.band},
        risk_skus=risk, risk_revenue_cny=sum(data.members[k].transaction.amount for k in risk) if risk else None,
        limitations=limits,
    )
