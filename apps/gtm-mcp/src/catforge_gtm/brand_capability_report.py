"""Brand-level comparison summary and a page of the underlying same-condition evidence."""

from typing import Literal

from .benchmark import InstallationCondition
from .brand_capability import BrandCapability, CapabilityMember
from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .categories import RoutingError


class ConditionOverview(Record):
    condition: InstallationCondition
    leading: int
    comparable: int
    lagging: int
    insufficient: int
    not_comparable: int
    declared_failure: int
    leading_scope: Text
    leading_series: tuple[Text, ...]


class BrandCapabilityData(Record):
    question_id: Literal["PR-02"] = "PR-02"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    summary: Text
    brand: Text
    channel: Text
    price_period: Text
    weekly_version: Text
    band_basis: Text
    source_methods: dict[Text, Text]
    authorized: int
    unknown_series: int
    unknown_band: int
    flagship_identification: Literal["unavailable"] = "unavailable"
    conditions: tuple[ConditionOverview, ...]
    selected_metric: Text
    members: tuple[CapabilityMember, ...]
    next_offset: int | None


class BrandCapabilityReport(BrandCapabilityData, Presentation):
    pass


def describe_brand_capability(result: BrandCapability, query) -> BrandCapabilityReport:
    selected = next((c for c in result.capabilities if query.metric in (None, c.condition.metric)), None)
    if selected is None:
        raise RoutingError("请在安装条件中提供要查看的指标。")
    if query.offset and query.offset >= len(selected.members):
        raise RoutingError("当前品牌机型页已超出范围。")
    stop = query.offset + query.limit
    comparison = [ConditionOverview(condition=c.condition, leading=len(c.leading), comparable=len(c.comparable),
                                    lagging=len(c.lagging), insufficient=len(c.insufficient),
                                    not_comparable=len(c.not_comparable), declared_failure=len(c.declared_failure),
                                    leading_scope=c.leading_scope, leading_series=[s.name for s in c.series if s.leading])
                  for c in result.capabilities]
    summary = f"{result.brand}在{result.channel} {result.price_period} 对照 {len(result.authorized_skus)} 款授权冰箱。"
    data = BrandCapabilityData(
        scope=result.scope, version=result.version, brand=result.brand, channel=result.channel,
        price_period=result.price_period, weekly_version=result.weekly_version, band_basis=result.band_basis,
        source_methods=result.source_methods, summary=summary, authorized=len(result.authorized_skus),
        unknown_series=len(result.unknown_series_skus), unknown_band=len(result.unknown_band_skus),
        conditions=comparison, selected_metric=selected.condition.metric, members=selected.members[query.offset:stop],
        next_offset=stop if stop < len(selected.members) else None)
    w = Writer()
    for i, item in enumerate(comparison):
        w.add(item.condition.metric,
              f"领先 {item.leading} 款，相当 {item.comparable} 款，落后 {item.lagging} 款，证据不足 {item.insufficient} 款，"
              f"不可比 {item.not_comparable} 款。厂家原文明示不满足条件 {item.declared_failure} 款。",
              f"/conditions/{i}", "同版 PR-06 参考组与条件", "conditional")
    gaps = f"系列待核 {data.unknown_series} 款，价带待核 {data.unknown_band} 款。旗舰归属等待明确名单。"
    w.gaps.append(gaps)
    w.gaps.append("当前对比只覆盖指定条件和冰箱品类，实际安装与体验需同条件证据。")
    evidence = w.cite(summary, "/authorized", "PR-01 主品牌与授权范围")
    conditions = w.cite("同组有足量可判断证据时使用已知多数。", "/conditions", "PR-06 同档比较口径")
    notes = w.cite(gaps, "/unknown_series", "系列、价带与旗舰证据覆盖")
    questions = (
        answer("如何核对品牌比较范围？", summary, evidence),
        answer("本款超限和相对落后怎么区分？", "本款原文超限说明不满足指定条件。相对落后还需要同档多数证据。", conditions),
        answer("如何判断跨系列优势？", "只使用有直接证据且系列已确认的样例。" + gaps, notes),
    )
    meta = w.finish(data, "品牌产品能力对比", "按单款同档及统一条件汇总已核证据。", w.gaps[-1], questions,
                    query.model_copy(update={"brand": result.brand}))
    return BrandCapabilityReport(**data.model_dump(), **meta)
