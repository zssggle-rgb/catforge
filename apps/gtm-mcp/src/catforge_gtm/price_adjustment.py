"""PS-01 channel-specific price scenarios grounded in the accepted transaction window."""

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Literal

from .business_performance import BusinessPerformance, Period, WindowChange, read_business_performance
from .catalog import Product, ProductScope, Record, Selector, Text, require
from .comparison import compare_products
from .competitive_comparison import CompetitiveComparison, read_competitive_comparison
from .market_size import SizingFilter, sizing_available
from .product_position import ProductPlace, ProductPosition, read_product_position
from .release import Snapshot
from .retail import WeeklyEdition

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


def _price_order(price, sibling):
    return (price > sibling) - (price < sibling)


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
        units = (period.revenue / price).to_integral_value(rounding=ROUND_CEILING)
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
    require(Decimal("0.01") <= step_pct <= 20, "试算调幅需在 0.01% 到 20%")
    trend = own.channel_trends.get(channel)
    baseline = trend.recent.current if trend else None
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

    sibling_period = None
    if sibling:
        require(_same_version(own, sibling) and sibling.role == "own" and sibling.channels == (channel,)
                and sibling.identity.sku != own.identity.sku, "同门机型需要为同版、同渠道且不同款的授权我品")
        sibling_trend = sibling.channel_trends.get(channel)
        sibling_period = sibling_trend.recent.current if sibling_trend else None
        require(sibling_period is not None and baseline is not None
                and (sibling_period.first_week, sibling_period.last_week) == (baseline.first_week, baseline.last_week),
                "同门机型周窗不一致")

    gaps = ["情景以近四周成交均价为锚点。实施前核对可执行的到手价、成本、最低毛利及渠道约束。",
            "没有销量弹性或替代效应估计，量变和跨型号影响需试行观测。"]
    options = ()
    if baseline and baseline.units and baseline.units > 0 and baseline.revenue and baseline.revenue > 0:
        sibling_price = sibling_period.average_cny if sibling_period else None
        options = tuple(trial for action, rate in (("hold", Decimal(0)), ("raise", step_pct), ("lower", -step_pct))
                        if (trial := _scenario(baseline, sibling_price, action, rate)) is not None)
    if len(options) < 3:
        gaps.append("缺少可用的完整同渠道量额，或按分取整后试算价位过近。")
    if not place:
        gaps.append("本款基础市场位置或分母覆盖待补。")
    if not peer_period or peer_period.average_cny is None or not peer_same_market:
        gaps.append("缺同一基础市场、同渠道同周窗的竞品成交均价，竞品仅供背景核对。")
    if not sibling_period or sibling_period.average_cny is None:
        gaps.append("缺同门成交基线，暂缺价序核对。")
    checks = ("先维持当前可执行价格。若要测试，上线前核对同渠道当前到手价、库存、权益和可承受的毛利底线。",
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
    return build_price_adjustment(performance, channel, step_pct=step_pct, position=position, comparison=pair, sibling=other)
