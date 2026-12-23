"""PS-01 channel-specific price scenarios grounded in the accepted transaction window."""

from datetime import timedelta
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal, localcontext
from typing import Literal

from .business_performance import BusinessPerformance, Period, WindowChange, read_business_performance
from .business_watch import Watch, watch
from .catalog import Product, ProductScope, Record, Selector, Text, require
from .comparison import compare_products
from .competitive_comparison import CompetitiveComparison, read_competitive_comparison
from .market_size import SizingFilter, sizing_available
from .product_position import ProductPlace, ProductPosition, read_product_position
from .release import Snapshot
from .retail import WeeklyEdition, monday

CENT = Decimal("0.01")
HUNDRED = Decimal("100")


class PriceScenario(Record):
    action: Literal["hold", "raise", "lower"]
    test_price_cny: Decimal
    delta_cny: Decimal
    constant_volume_revenue_cny: Decimal
    revenue_neutral_units: Decimal
    required_units_change_pct: Decimal
    sibling_price_order_changes: bool | None


class PriceAdjustment(Record):
    question_id: Literal["PS-01"] = "PS-01"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None
    product: Product
    channel: Text
    baseline: Period | None
    observed_trend: WindowChange | None
    market_position: ProductPlace | None
    competitor: Product | None
    competitor_baseline: Period | None
    competitor_same_market: bool | None
    sibling: Product | None
    sibling_baseline: Period | None
    step_pct: Decimal
    status: Literal["draft", "partial", "unavailable"]
    price_options: tuple[PriceScenario, ...]
    review_after_weeks: Literal[4] = 4
    apply_checks: tuple[Text, ...]
    rollback_checks: tuple[Text, ...]
    gaps: tuple[Text, ...]
    operating_watch: Watch | None = None


class PriceThreshold(Record):
    action: Literal["raise", "lower"]
    units_delta: Decimal
    constant_volume_delta_cny: Decimal
    one_less_revenue_cny: Decimal
    threshold_revenue_cny: Decimal
    sibling_order: Literal["not_checked", "unchanged", "was_equal", "now_equal", "reversed"]


class PriceDecision(Record):
    method_version: Literal["1.0"] = "1.0"
    goal: Literal["hold_revenue"] = "hold_revenue"
    default_step: bool
    anchor_gaps: tuple[Text, ...]
    thresholds: tuple[PriceThreshold, ...]
    competitor_status: Literal["not_selected", "no_average", "background", "comparable"]
    competitor_gap_cny: Decimal | None
    sibling_status: Literal["not_selected", "no_average", "observed"]


def _anchor_gaps(period: Period | None) -> tuple[str, ...]:
    if not period:
        return ("暂无本款同渠道四周成交基线。",)
    require(period.expected_weeks == 4 and monday(period.last_week) - monday(period.first_week) == timedelta(weeks=3),
            "试价需要连续四周基线")
    gaps = []
    for name, count, value in (("销量", period.reported_volume_weeks, period.units),
                               ("销额", period.reported_revenue_weeks, period.revenue)):
        require(0 <= count <= 4, "报送周数超出试价窗口")
        if count < 4:
            gaps.append(f"{name}仅报送 {count}/4 周。")
        elif value is None:
            gaps.append(f"{name}待核。")
        elif value == 0:
            gaps.append(f"四周{name}为零。")
        else:
            require(value > 0, "成交量额不能为负")
    if len(set(period.evidence_ids)) < 4:
        gaps.append("不足四周可追溯的同渠道成交记录。")
    return tuple(gaps)


def _price_order(price, sibling):
    return (price > sibling) - (price < sibling)


def _order_transition(before, after, sibling):
    if sibling is None:
        return "not_checked"
    old, new = _price_order(before, sibling), _price_order(after, sibling)
    if old == new:
        return "unchanged"
    if not old:
        return "was_equal"
    return "now_equal" if not new else "reversed"


def _reference_status(plan):
    peer = plan.competitor_baseline
    if not plan.competitor:
        return "not_selected"
    if not peer or peer.average_cny is None:
        return "no_average"
    return "comparable" if plan.competitor_same_market else "background"


def price_decision(plan: PriceAdjustment, *, default_step: bool) -> PriceDecision:
    base, peer, other = plan.baseline, plan.competitor_baseline, plan.sibling_baseline
    status = _reference_status(plan)
    sibling = other.average_cny if other else None
    thresholds = []
    with localcontext() as ctx:
        ctx.prec = 64
        for option in plan.price_options:
            if option.action == "hold":
                continue
            units, price = option.revenue_neutral_units, option.test_price_cny
            short, reached = (units - 1) * price, units * price
            require(units == units.to_integral_value() and short < base.revenue <= reached, "保额销量未通过整台验算")
            thresholds.append(PriceThreshold(
                action=option.action, units_delta=units - base.units,
                constant_volume_delta_cny=option.constant_volume_revenue_cny - base.revenue,
                one_less_revenue_cny=short, threshold_revenue_cny=reached,
                sibling_order=_order_transition(base.average_cny, price, sibling)))
    gap = base.average_cny - peer.average_cny if status == "comparable" and base and base.average_cny is not None else None
    return PriceDecision(default_step=default_step, thresholds=tuple(thresholds), anchor_gaps=_anchor_gaps(base),
                         competitor_status=status, competitor_gap_cny=gap, sibling_status="not_selected"
                         if not plan.sibling else "observed" if sibling is not None else "no_average")


def _scenario(period, sibling_price, action, step):
    anchor = period.revenue / period.units
    reference = anchor.quantize(CENT, rounding=ROUND_HALF_UP)
    if reference <= 0:
        return None
    raw_price = anchor * (1 + step / HUNDRED)
    price = raw_price.quantize(CENT, rounding=ROUND_HALF_UP)
    if action == "hold":
        price = reference
        units, revenue = period.units, period.revenue
    else:
        if price <= 0 or (price <= reference if action == "raise" else price >= reference):
            return None
        units = (period.revenue / price).quantize(Decimal(1), rounding=ROUND_CEILING)
        revenue = (period.units * price).quantize(CENT, rounding=ROUND_HALF_UP)
    order_changes = None if sibling_price is None else _price_order(price, sibling_price) != _price_order(
        reference, sibling_price)
    ratio = ((units / period.units - 1) * HUNDRED).quantize(CENT, rounding=ROUND_HALF_UP)
    return PriceScenario(action=action, test_price_cny=price,
                         delta_cny=price - reference,
                         constant_volume_revenue_cny=revenue, revenue_neutral_units=units,
                         required_units_change_pct=ratio, sibling_price_order_changes=order_changes)


def _same_version(own, data):
    return (own.version == data.version and own.weekly_edition == data.weekly_edition
            and all(getattr(own.scope, field) == getattr(data.scope, field) for field in ProductScope.model_fields))


def build_price_adjustment(own: BusinessPerformance, channel: str, *, step_pct: Decimal,
                           position: ProductPosition | None = None, comparison: CompetitiveComparison | None = None,
                           sibling: BusinessPerformance | None = None) -> PriceAdjustment:
    require(own.role == "own" and own.channels == (channel,), "调价评估需限定授权我品和同一成交渠道")
    require(Decimal("0.01") <= step_pct <= 20 and step_pct == step_pct.quantize(CENT),
            "试算调幅需在 0.01% 到 20%，最多两位小数")
    trend = own.channel_trends.get(channel)
    baseline = trend.recent.current if trend else None
    if baseline and own.weekly_edition:
        require(monday(baseline.last_week) == monday(own.weekly_edition.weeks[-1]), "试价基线不是最近窗口")
    place = None
    if position:
        require(_same_version(own, position) and position.product.sku == own.identity.sku and position.role == "own",
                "MR-05 的机型、范围或版本不一致")
        require(next((row.retail for row in position.retail if row.channel == channel), None) == baseline,
                "MR-05 与 BA-05 的渠道及当期口径不一致")
        place = next((row for row in position.places if row.field is None and row.size.channel == channel), None)

    peer, peer_period, peer_same_market = None, None, None
    if comparison:
        require(_same_version(own, comparison) and comparison.own.definition.product.sku == own.identity.sku,
                "CR-06 的我品、范围或版本不一致")
        pair = comparison.channels.get(channel)
        require(pair is not None and trend is not None and pair.recent.own == trend.recent,
                "CR-06 与 BA-05 的渠道及窗口口径不一致")
        peer, peer_period = comparison.competitor.definition.product, pair.recent.competitor.current
        peer_same_market = pair.recent_shares is not None
        require(peer.sku != own.identity.sku and (peer_period.first_week, peer_period.last_week,
                peer_period.expected_weeks) == (baseline.first_week, baseline.last_week, 4), "竞品周窗不一致")

    sibling_period = None
    if sibling:
        require(_same_version(own, sibling) and sibling.role == "own" and sibling.channels == (channel,)
                and sibling.identity.sku != own.identity.sku, "同门机型需要为同版、同渠道且不同款的授权我品")
        sibling_trend = sibling.channel_trends.get(channel)
        sibling_period = sibling_trend.recent.current if sibling_trend else None
        require(sibling_period is not None and baseline is not None and sibling_period.expected_weeks == 4
                and (not peer or sibling.identity.sku != peer.sku)
                and (sibling_period.first_week, sibling_period.last_week) == (baseline.first_week, baseline.last_week),
                "同门机型周窗不一致")

    gaps = ["情景以近四周成交均价为锚点。实施前核对可执行的到手价、成本、最低毛利及渠道约束。",
            "没有销量弹性或替代效应估计，量变和跨型号影响需试行观测。"]
    options = ()
    missing = _anchor_gaps(baseline)
    gaps.extend(missing)
    if not missing:
        sibling_price = sibling_period.average_cny if sibling_period else None
        with localcontext() as ctx:
            ctx.prec = 64
            options = tuple(trial for action, rate in (("hold", Decimal(0)), ("raise", step_pct), ("lower", -step_pct))
                            if (trial := _scenario(baseline, sibling_price, action, rate)) is not None)
        if len(options) < 3:
            gaps.append("有价位按分取整后不为正或没有实际变化，请调整试算幅度。")
    if not place:
        gaps.append("本款基础市场位置或分母覆盖待补。")
    if not peer:
        gaps.append("本次未指定竞品。")
    elif peer_period.average_cny is None:
        gaps.append("已指定竞品，同期成交均价暂不可核。")
    elif not peer_same_market:
        gaps.append("竞品有同期成交均价，但同一基础市场未确认，仅供背景核对。")
    if not sibling:
        gaps.append("未指定同门，尚未比较价序。")
    elif sibling_period.average_cny is None:
        gaps.append("同门同期均价待核，暂不能比较价序。")
    checks = ("试行前核对调价权限、同渠道实际到手价、库存、活动权益、成本和毛利底线。",
              "保留同条件对照或基线，避免同时改变权益、库存口径和素材。记录本款与相邻型号的成交及价序。")
    rollback = ("连续四个完整业务周后，以同渠道同等长基线核对实际销额和销量。",
                "若达到业务事先约定的毛利或价序警戒线，或四周销量低于对应方案的持平门槛，回到核准的原价并复核。",
                "遇断货、渠道混入或促销权益变更，先暂停试行并复查对照口径。")
    status = "unavailable" if not options else "draft" if len(options) == 3 and place and peer_same_market \
        and peer_period and peer_period.average_cny is not None else "partial"
    scope = ProductScope.model_validate(own.scope.model_dump(include=set(ProductScope.model_fields)))
    return PriceAdjustment(version=own.version, scope=scope, weekly_edition=own.weekly_edition, product=own.identity,
                           channel=channel, baseline=baseline, observed_trend=trend.recent if trend else None,
                           market_position=place, competitor=peer,
                           competitor_baseline=peer_period, competitor_same_market=peer_same_market,
                           sibling=sibling.identity if sibling else None, sibling_baseline=sibling_period,
                           step_pct=step_pct, status=status, price_options=options,
                           apply_checks=checks, rollback_checks=rollback, gaps=tuple(gaps))


def read_price_adjustment(snapshot: Snapshot, own: Selector, *, channel: str, step_pct: Decimal,
                          competitor: Selector | None = None, sibling: Selector | None = None,
                          version: str | None = None) -> PriceAdjustment:
    require(any(row.channel == channel for rows in snapshot.catalog.retail.values() for row in rows), "周表未发布指定渠道")
    performance = read_business_performance(snapshot, own, channel=channel, version=version)
    position = None
    if sizing_available(snapshot):
        try:
            position = read_product_position(snapshot, performance.identity.sku, SizingFilter(weeks=4),
                                             channel=channel, version=performance.version)
        except ValueError as exc:
            if str(exc) != "周表未覆盖指定完整窗口":
                raise
    pair = None
    if competitor:
        comparison = compare_products(snapshot, own, competitor, version=performance.version)
        pair = read_competitive_comparison(snapshot, comparison, channel=channel)
    other = read_business_performance(snapshot, sibling, channel=channel, version=performance.version) if sibling else None
    snapshot.check_current()
    plan = build_price_adjustment(performance, channel, step_pct=step_pct, position=position, comparison=pair, sibling=other)
    if plan.price_options and not competitor and snapshot.category_pack:
        observed = watch(snapshot, performance)
        if observed and len(observed.channels) == 1:
            return plan.model_copy(update={"operating_watch": observed})
    return plan
