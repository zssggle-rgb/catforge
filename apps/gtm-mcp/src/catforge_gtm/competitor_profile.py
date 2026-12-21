"""CR-01. Compare the observed category layouts of authorized named brands."""

from collections import defaultdict
from typing import Literal

from .brand_audience import read_brand_audience
from .brief import Options, Presentation, Writer, answer
from .catalog import Material, ProductScope, Record, Text, known, require
from .categories import LABELS, RoutingError
from .competitor_layout import LayoutComparison, rank_brand_layouts
from .competitor_layout_brief import describe_layouts
from .market_size import (ChannelSize, Component, MarketSlice, MarketStudy, SizingFilter, Windows, channel_sizes,
                          composition, market_members)
from .product_value import ProductValueMap, ProductValueMember, read_product_value_map
from .portfolio import registered_series
from .release import Snapshot
from .retail import WeeklyEdition
from .semantic import Edition
from .value_brief import _literals


class AudienceEvidence(Record):
    sku: Text
    question_node: Text
    evidence_ids: tuple[Text, ...]


class AudienceGroup(Record):
    code: Text
    name: Text
    skus: tuple[Text, ...]
    evidence: tuple[AudienceEvidence, ...]


class ValuePlacement(Record):
    code: Text
    name: Text
    skus: tuple[Text, ...]


class LayoutChannel(Record):
    totals: ChannelSize
    market_mix: tuple[Component, ...]
    price_mix: tuple[Component, ...]


class RegisteredGroup(Record):
    series: Text
    member_evidence: dict[Text, tuple[Material, ...]]


class CompetitorProfile(Record):
    question_id: Literal["CR-01"] = "CR-01"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    brand: Text
    market: Text | None
    summary: Text
    windows: Windows
    weekly_edition: WeeklyEdition
    value_editions: dict[str, Edition]
    audience_editions: dict[str, Edition]
    members: tuple[ProductValueMember, ...]
    value_groups: tuple[ValuePlacement, ...]
    audience_groups: tuple[AudienceGroup, ...]
    no_common_audience_skus: tuple[Text, ...]
    series_status: Literal["available", "partial", "unavailable"]
    series_groups: tuple[RegisteredGroup, ...]
    series_unknown_skus: tuple[Text, ...]
    layouts: tuple[LayoutChannel, ...]


class ProfileAnalysis(CompetitorProfile):
    layout_version: Literal["1.1"] = "1.1"
    layout_comparison: LayoutComparison
    number_literals: dict[Text, Text] = {}


class CompetitorProfileReport(CompetitorProfile, Presentation):
    layout_version: Literal["1.1"] | None = None
    layout_comparison: LayoutComparison | None = None
    number_literals: dict[Text, Text] = {}


def read_competitor_profile(snapshot: Snapshot, study: MarketStudy, selection: SizingFilter, *, brand: str,
                            market: str | None = None, channel: str | None = None,
                            value_map: ProductValueMap | None = None) -> CompetitorProfile:
    all_brand = [m for m in market_members(study) if known(m.brand) == brand]
    if not any(m.sku in snapshot.catalog.grant.competitors for m in all_brand):
        raise RoutingError("请指定授权竞品中可核对的主品牌名称。")
    selection_members = market_members(study, MarketSlice(market=market))
    selected = tuple(m for m in selection_members if known(m.brand) == brand)
    skus = {m.sku for m in selected}
    if not skus:
        raise RoutingError("该品牌在所选市场没有授权机型。")
    if value_map is None:
        value_map = read_product_value_map(snapshot, selection, version=study.market_map.version)
    require(value_map.version == study.market_map.version and value_map.scope == study.market_map.scope,
            "竞品价值与市场图版本不符")
    value_members = tuple(m for m in value_map.members if m.market.sku in skus)
    require(value_map.windows == study.windows and value_map.weekly_edition == study.weekly_edition
            and tuple(m.market for m in value_members) == selected
            and all(m.role == ("own" if m.market.sku in snapshot.catalog.grant.own else "competitor")
                    for m in value_members), "授权角色、市场或同版周窗不一致")
    groups = [ValuePlacement(code=v.definition.code, name=v.definition.title,
                             skus=sorted(skus.intersection(v.skus))) for v in value_map.values if skus.intersection(v.skus)]
    groups.sort(key=lambda v: (-len(v.skus), v.code))
    audience = read_brand_audience(snapshot, brand, version=study.market_map.version)
    scope_fields = set(ProductScope.model_fields)
    shared_editions = audience.editions.keys() & value_map.editions.keys()
    require(audience.scope.model_dump() == value_map.scope.model_dump(include=scope_fields)
            and audience.version == value_map.version and {"battlefield", "parsed"} <= shared_editions
            and all(audience.editions[k] == value_map.editions[k] for k in shared_editions)
            and all(m.market.sku in audience.members and audience.members[m.market.sku].role == m.role
                    and audience.members[m.market.sku].product.node == m.market.node for m in value_members),
            "目标客群与品牌价值依据不是同一版产品")
    audience_groups = []
    for entry in audience.audiences:
        group_skus = tuple(s for s in entry.skus if s in skus)
        if not group_skus:
            continue
        refs = tuple(AudienceEvidence(sku=case.sku, question_node=case.question_node,
                                      evidence_ids=case.audience.source_ids)
                     for case in entry.cases if case.sku in skus)
        audience_groups.append(AudienceGroup(code=entry.audience.code, name=entry.audience.name,
                                             skus=group_skus, evidence=refs))
    audience_groups.sort(key=lambda group: (-len(group.skus), group.code))
    layouts = tuple(LayoutChannel(totals=totals, market_mix=composition(study, selected, totals, "market"),
                                  price_mix=composition(study, selected, totals, "price_band"))
                    for totals in channel_sizes(study, selected) if channel is None or channel == totals.channel)
    require(layouts, "未找到可核对的成交渠道")
    unknown = tuple(sku for sku in audience.no_common_audience_skus if sku in skus)
    mapped = sum(m.coverage == "mapped" for m in value_members)
    registered, unknown_series = defaultdict(dict), []
    for sku in sorted(skus):
        name, evidence = registered_series(snapshot.catalog.materials.get(sku, ()))
        if name:
            registered[name][sku] = evidence
        else:
            unknown_series.append(sku)
    series_groups = tuple(RegisteredGroup(series=name, member_evidence=data) for name, data in sorted(registered.items()))
    category = LABELS.get(value_map.scope.category_code, value_map.scope.category_code)
    summary = (f"{brand}在所选{category}范围内有 {len(selected)} 款授权机型，"
               f"{mapped} 款有价值依据，{len(selected) - len(unknown)} 款有厂家资料的共性客群依据。")
    return CompetitorProfile(scope=value_map.scope, version=value_map.version, brand=brand, market=market,
                             summary=summary, windows=value_map.windows, weekly_edition=value_map.weekly_edition,
                             value_editions=value_map.editions, audience_editions=audience.editions,
                             members=value_members, value_groups=groups, audience_groups=audience_groups,
                             no_common_audience_skus=unknown, layouts=layouts, series_groups=series_groups,
                             series_status="unavailable" if not series_groups else "partial" if unknown_series else "available",
                             series_unknown_skus=unknown_series)


def competitor_profile_report(data: CompetitorProfile, query: Options,
                              study: MarketStudy | None = None) -> CompetitorProfileReport:
    if study is not None:
        comparison = rank_brand_layouts(data, study)
        scope = f"基础市场「{data.market}」" if data.market else "全品类"
        summary = f"{scope}，观察周{'、'.join(data.windows.current)}。" + data.summary
        analysis = ProfileAnalysis(**data.model_dump(exclude={"summary"}), summary=summary, layout_comparison=comparison)
        analysis = analysis.model_copy(update={"number_literals": dict(_literals(analysis.model_dump(mode="json")))})
        return CompetitorProfileReport(**analysis.model_dump(), **describe_layouts(analysis, query))
    # Old saved profiles have no weekly rows. Do not infer battlefield turnover from a market total.
    w = Writer()
    for index, value in enumerate(data.value_groups[:2]):
        w.add("产品价值", f"{value.name}有 {len(value.skus)} 款可回查厂家价值依据。",
              f"/value_groups/{index}", "PR-03 价值地图")
    for index, group in enumerate(data.audience_groups[:2]):
        w.add("重点人群", f"{group.name}关联 {len(group.skus)} 款。",
              f"/audience_groups/{index}", "选购资料与厂家目标人群", "conditional")
    for index, layout in enumerate(data.layouts):
        market = next((r for r in layout.market_mix if r.key and r.revenue and r.revenue > 0), None)
        band = next((r for r in layout.price_mix if r.key and r.revenue and r.revenue > 0), None)
        if market or band:
            details = "。".join(f"销额最高的{label}「{row.label}」占该品牌所选范围的 {row.revenue_share_pct:.2f}%"
                                for label, row in (("基础市场", market), ("价带", band)) if row)
            w.add(layout.totals.channel, details + "。", f"/layouts/{index}", "MR-04 同渠道观察销额", "conditional")
    ref = w.add("品牌覆盖", data.summary, "/summary", "同品类授权名册", "coverage")
    if data.series_unknown_skus:
        w.gaps.append(f"{len(data.series_unknown_skus)} 款缺可唯一确认的登记系列。保留原机型和市场价格依据。")
    questions = (
        answer("怎样核实品牌主打的价值？", "回到关联机型和厂家引文，确认各价值的具体回应和使用条件。", ref),
        answer("这里的人群是实际买家吗？", "人群来自授权产品资料，实际买家组成需要销售或消费者资料。", ref),
        answer("怎样看品牌产品布局？", "在同一品类、同期和同渠道比较基础市场和价带的授权机型与观察销额。", ref),
    )
    fields = w.finish(data, f"{data.brand} 竞争品牌画像", "观察周 " + "、".join(data.windows.current),
                      "分别核对人群、价值、各价带的覆盖与厂家证据。", questions, query)
    return CompetitorProfileReport(**data.model_dump(), **fields)
