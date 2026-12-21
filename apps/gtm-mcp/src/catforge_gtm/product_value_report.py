"""A complete directory with paged solution or member evidence."""

from collections.abc import Callable
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .battlefield_strength import read_battlefield_strength
from .battlefield_strength_report import StrengthReport, strength_report
from .benchmark import InstallationCondition
from .brand_capability import read_brand_capability
from .brand_capability_comparison import read_comparison
from .brand_capability_report import BrandCapabilityReport as LegacyCapabilityReport, describe_brand_capability
from .capability_comparison_report import CapabilityReviewReport, describe_comparison
from .brand_value import project_brand_product_value
from .brand_value_report import BrandValueReport, describe_brand_value
from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, canonical_hash, normalized, require
from .categories import RoutingError
from .market_size import SizingFilter, Windows, read_market_study
from .new_product import read_new_product_plan
from .new_product_report import NewProductReport, describe_new_product
from .product_value import (ProductValueMember, ValueIntersection, ValueRetail, ValueSolution, read_indexed_values,
                            read_product_value_map)
from .retail import WeeklyEdition
from .semantic import Definition, Edition
from .value_brief import describe_values
from .value_findings import Metric, ValueAnalysis, rank_values


BrandCapabilityReport = LegacyCapabilityReport | CapabilityReviewReport


class ValueMapInput(Options, SizingFilter):
    category_code: Text = Field(max_length=64)
    brand: Text | None = Field(None, max_length=100, description="查品牌产品价值时传授权主品牌登记名称")
    value_code: Text | None = Field(None, max_length=100)
    view: Literal["solutions", "members"] = "solutions"
    version: Text | None = None
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=15, strict=True)

    @model_validator(mode="after")
    def paging(self):
        require(not self.offset or self.version, "翻页须带回原版本")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.brand is None:
            data.pop("brand", None)
        return data


class ValueMapRequest(ValueMapInput):
    view: Literal["solutions", "members", "battlefield_strength", "capabilities", "new_product"] = "solutions"
    market: Text | None = None
    channel: Text | None = Field(None, max_length=128, description="战场布局或同档能力的已发布渠道")
    field: Text | None = None
    need: Text | None = Field(None, max_length=100)
    band: Text | None = Field(None, max_length=100)
    conditions: tuple[InstallationCondition, ...] = Field((), max_length=3)
    capability_insights: bool = Field(False, strict=True, description="品牌能力的同档分母、缺失差界和逐款移除")
    compare_brand: Text | None = Field(None, max_length=100, description="指定另一个授权主品牌，按共同档核对")
    configuration: Literal["refrigerator_type", "refrigeration", "tem_control", "ice_maker",
                           "energy_level", "power_consumption", "refrigerating_capacity"] | None = None
    metric: Literal["body_width", "body_depth", "drawer_removal_90"] | None = None
    rank_by: Metric | None = Field(None, description="按各渠道全图销额、销量或不同机型数核对覆盖与去重成交")
    value_title: Text | None = Field(None, max_length=100, description="全图研究可传一个目录原名，不能代替编码猜测")
    compare_codes: tuple[Text, ...] = Field((), max_length=2, description="指定两项价值编码，选定价值后为两项方案编号")

    @model_validator(mode="after")
    def view_selection(self):
        require(not self.capability_insights or self.view == "capabilities", "品牌能力研究需使用 capabilities")
        require(not (self.compare_brand or self.configuration) or self.capability_insights, "请启用品牌能力研究")
        if self.capability_insights:
            require(self.brand and (not self.compare_brand or
                    normalized(self.brand.strip()) != normalized(self.compare_brand.strip())), "请核对两个不同的主品牌")
            conditions = {c.metric for c in self.conditions}
            require(len(conditions) == len(self.conditions) and
                    (not self.metric or self.metric in (conditions or {"drawer_removal_90"})), "条件重复或指标不在所选条件中")
        require(not (self.value_title or self.compare_codes) or self.rank_by, "指定名称或交并需要选择排序口径")
        require(not self.rank_by or (not self.brand and self.view in ("solutions", "members")),
                "全图价值排序只用于品类价值和方案研究")
        require(not (self.value_code and self.value_title), "请指定价值编码或唯一目录原名")
        require(not self.compare_codes or (len(set(self.compare_codes)) == 2 and self.view == "solutions"),
                "比较需要两个不同编码和方案视图")
        if self.view == "new_product":
            require(self.market and self.channel and not (self.brand or self.value_code or self.field or self.offset)
                    and self.weeks == 1, "新品定义需指定市场、渠道和单周，可进一步指定价带及需求")
        elif self.view == "battlefield_strength":
            require(not self.brand and not self.value_code and (not self.field or self.market),
                    "战场布局请用 market 与 field 选择同一基础市场内的战场")
        elif self.view == "capabilities":
            require(self.brand and self.channel and not any((self.value_code, self.market, self.field)),
                    "同档能力须指定主品牌及渠道")
            require(self.week is None and self.weeks == 1 and self.compare_week is None,
                    "同档能力使用已发布价格带的业务期")
        else:
            require(not any((self.market, self.channel, self.field)), "战场、市场或渠道筛选需要战场布局视图")
        require(self.view == "new_product" or not (self.need or self.band), "需求和价带参数仅用于新品定义")
        require(self.view == "capabilities" or (not self.conditions and self.metric is None),
                "安装条件及指标仅适用于同档能力视图")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = super().serialize(handler)
        if not self.capability_insights:
            for key in ("capability_insights", "compare_brand", "configuration"):
                data.pop(key, None)
        if not self.rank_by:
            for key in ("rank_by", "value_title", "compare_codes"):
                data.pop(key, None)
        else:
            for key in ("market", "channel", "field"):
                data.pop(key, None)
        if self.view != "new_product":
            data.pop("need", None)
            data.pop("band", None)
        # Keep each existing view's paging and follow-up request signature.
        for key in ("market", "field") if self.view == "capabilities" else ("conditions", "metric"):
            data.pop(key, None)
        return data


class ValueSummary(Record):
    definition: Definition
    members: int
    solutions: int
    solution_unknown: int
    multiple_solutions: int
    retail: tuple[ValueRetail, ...]


class ValueMapPage(Record):
    question_id: Literal["PR-03"] = "PR-03"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    summary: Text
    editions: dict[str, Edition]
    weekly_edition: WeeklyEdition
    windows: Windows
    band_basis: Text | None
    price_period: Text | None
    authorized: int
    mapped: int
    multiple_values: int
    claim_review_missing: int
    no_confirmed_value: int
    intersects: tuple[ValueIntersection, ...]
    retail: tuple[ValueRetail, ...]
    values: tuple[ValueSummary, ...]
    selected: ValueSummary | None
    solutions: tuple[ValueSolution, ...]
    members: tuple[ProductValueMember, ...]
    matches: int
    next_offset: int | None
    analysis: ValueAnalysis | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.analysis is None:
            data.pop("analysis", None)
        return data


class ValueMapReport(ValueMapPage, Presentation):
    pass


def collect_value_pages(first: ValueMapReport, query: ValueMapRequest,
                        fetch: Callable[[ValueMapRequest], ValueMapReport], *, limit: int = 15):
    """Collect ranked directory, solution or member pages from one authorized session."""
    require(query.rank_by and not query.offset and first.analysis and first.analysis.offset == 0
            and query.version in (None, first.version) and 1 <= limit <= 15, "请从同版全图首页开始")
    a = first.analysis
    kind = "members" if a.view == "members" else "solutions" if first.selected else "values"
    expected = a.parent_skus if kind == "members" else tuple(g.key for g in a.groups)
    require(len(set(expected)) == len(expected) == first.matches, "全量成员重复或遗漏")
    result, page = [], first
    while True:
        analysis = page.analysis
        require(analysis and analysis.view == query.view and analysis.rank_by == query.rank_by
                and analysis.offset == query.offset == len(result) and analysis.limit == query.limit
                and page.version == first.version and page.scope == first.scope and page.editions == first.editions
                and page.weekly_edition == first.weekly_edition and page.windows == first.windows
                and page.band_basis == first.band_basis and page.price_period == first.price_period
                and page.selected == first.selected and page.matches == first.matches and page.retail == first.retail
                and analysis.groups == a.groups and analysis.authorized_skus == a.authorized_skus
                and analysis.overlap == a.overlap and analysis.parent_skus == a.parent_skus,
                "缺页或价值地图的版本、窗口、范围不一致")
        raw = page.model_dump(mode="json")
        signed = ["suggestions-v1", "ValueMapPage", {k: raw[k] for k in ValueMapPage.model_fields},
                  query.model_dump(mode="json", exclude={"ai", "follow_up", "version"}),
                  raw["report"], raw["follow_ups"], raw["provenance"]["evidence"]]
        require(not page.reply and canonical_hash(signed) == page.analysis_id, "页面与原查询或证据不符")
        entries = getattr(page, kind)
        keys = tuple(e.market.sku if kind == "members" else e.solution_id if kind == "solutions"
                     else e.definition.code for e in entries)
        require(keys == expected[len(result):len(result) + query.limit], "页内成员重复、乱序或遗漏")
        result.extend(entries)
        offset = len(result) if len(result) < first.matches else None
        require(page.next_offset == offset, "后续页缺失或重复")
        if offset is None:
            return tuple(result)
        query = query.model_copy(update={"version": first.version, "offset": offset, "limit": limit})
        page = fetch(query)


def _summary(group):
    return ValueSummary(definition=group.definition, members=len(group.skus), solutions=len(group.solutions),
                        solution_unknown=len(group.solution_unknown), multiple_solutions=group.multiple_solutions,
                        retail=group.retail)


def _page(data, query):
    group = next((v for v in data.values if v.definition.code == query.value_code), None)
    if query.value_code and group is None:
        raise RoutingError("未找到当前授权价值项，请先查询目录。")
    selected = _summary(group) if group else None
    values, solutions, members = (), (), ()
    stop = query.offset + query.limit
    if query.view == "members":
        eligible = tuple(m for m in data.members if group is None or group.definition.code in m.values)
        rows = eligible
        members = eligible[query.offset:stop]
        if group:
            members = tuple(m.model_copy(update={"values": {query.value_code: m.values[query.value_code]}})
                            for m in members)
    elif group:
        rows = group.solutions
        solutions = rows[query.offset:stop]
    else:
        rows = data.values
        values = tuple(_summary(value) for value in rows[query.offset:stop])
    if query.offset and query.offset >= len(rows):
        raise RoutingError("超出查询范围，请重新获取起始页。")
    summary = (f"{selected.definition.title}关联 {selected.members} 款，已有 {selected.solutions} 种本款方案表述。"
               if selected else f"授权 {len(data.members)} 款，{data.mapped} 款关联 {len(data.values)} 项已发布共同价值。")
    if not selected and data.editions["claim"].graph == "category-expert-v1":
        summary = (f"授权 {len(data.members)} 款，{data.mapped} 款关联 {len(data.values)} 项厂家卖点比较组。"
                   "仅列出有共同机型的交集。宣传覆盖不能证明购买动机。")
    return ValueMapPage(
        scope=data.scope, version=data.version, summary=summary,
        editions=data.editions, weekly_edition=data.weekly_edition,
        windows=data.windows, price_period=data.price_period, band_basis=data.band_basis, authorized=len(data.members),
        mapped=data.mapped, multiple_values=data.multiple_values, claim_review_missing=data.claim_review_missing,
        no_confirmed_value=data.no_confirmed_value, intersects=data.intersections if not group else
        tuple(x for x in data.intersections if group.definition.code in (x.left, x.right)),
        retail=group.retail if group else data.retail, selected=selected, values=values, solutions=solutions,
        members=members, matches=len(rows), next_offset=stop if stop < len(rows) else None)


def get_product_value_map(
    snapshots, query: ValueMapRequest,
) -> ValueMapReport | BrandValueReport | BrandCapabilityReport | StrengthReport | NewProductReport:
    snapshot = snapshots.get(query.category_code)
    if not snapshot:
        raise RoutingError("请指定已授权的品类。")
    if query.view == "capabilities":
        if query.capability_insights:
            source, comparison = read_comparison(snapshot, query)
            return describe_comparison(source, comparison, query)
        result = read_brand_capability(snapshot, query.brand, channel=query.channel, version=query.version,
                                       conditions=query.conditions)
        return describe_brand_capability(result, query)
    selection = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    if query.rank_by:
        source, index = read_indexed_values(snapshot, selection, version=query.version)
        target = query
        if query.value_title:
            matches = [g.definition.code for g in source.values
                       if normalized(g.definition.title).strip() == normalized(query.value_title).strip()]
            if len(matches) != 1:
                options = "、".join(matches[:10]) or "请先查看目录"
                raise RoutingError(f"未能定位唯一价值，请使用目录编码。{options}")
            target = query.model_copy(update={"value_code": matches[0]})
        page = _page(source, target)
        analysis = rank_values(source, index, target)
        return ValueMapReport(**describe_values(page.model_copy(update={"analysis": analysis}), query))
    source = read_product_value_map(snapshot, selection, version=query.version)
    if query.view == "new_product":
        plan = read_new_product_plan(snapshot, selection, market=query.market, channel=query.channel,
                                     band=query.band, need=query.need, version=query.version, value=source, limit=query.limit)
        return describe_new_product(plan, query)
    if query.view == "battlefield_strength":
        study = read_market_study(snapshot, selection, version=query.version)
        if query.channel and query.channel not in study.channels:
            raise RoutingError("周表未发布指定渠道。")
        strength = read_battlefield_strength(study, source, snapshot.catalog.grant.own,
                                            market=query.market, channel=query.channel)
        return strength_report(strength, query, field=query.field, offset=query.offset, limit=query.limit,
                               study=study, values=source)
    baseline = ValueMapInput.model_validate(query.model_dump(exclude={"market", "channel", "field"}))
    if baseline.brand:
        return describe_brand_value(project_brand_product_value(snapshot, source, baseline.brand), baseline)
    page = _page(source, baseline)
    w = Writer()
    coverage = (f"共 {page.mapped}/{page.authorized} 款有关联，其中 {page.multiple_values} 款跨价值。"
                f"缺少通用卖点审阅 {page.claim_review_missing} 款，已审阅但暂无直接价值证据 {page.no_confirmed_value} 款。")
    cover_ref = w.add("价值覆盖", coverage, "/mapped", "授权机型和直接通用卖点关系", "coverage")
    for i, item in enumerate(page.values):
        w.add(item.definition.title, f"{item.members} 款，{item.solutions} 种本款方案表述，"
              f"{item.solution_unknown} 款方案待核。", f"/values/{i}", "通用卖点和本款原文")
    for i, item in enumerate(page.solutions):
        w.add(item.name, f"{len(item.skus)} 款有同名映射方案，可逐款回看原文和适用条件。",
              f"/solutions/{i}", "与同栏厂家原句相连的 PR-05 卖点", "conditional")
    for i, member in enumerate(page.members):
        w.add(member.market.model, f"当前页面展示 {len(member.values)} 项直接关联；{member.market.market or '市场待核'}。",
              f"/members/{i}", "机型、方案和选购问题证据")
    note = "成交按单一渠道、本期窗口和机型去重观察，重叠价值或方案的量额不能相加。"
    for i, retail in enumerate(page.retail):
        totals = retail.channel.current
        units = "未知" if totals.units is None else f"{totals.units:,.2f} 台"
        revenue = "未知" if totals.revenue is None else f"{totals.revenue:,.2f} 元"
        w.add(retail.channel.channel, f"观察销量 {units}，销额 {revenue}，周记录 {totals.observed_cells}/"
              f"{totals.expected_cells}。", f"/retail/{i}", "MR-04 同范围周成交")
    w.gaps.append("登记方案和厂家标称需核对适用条件。成交归属于对应机型，购买原因和方案贡献仍需独立证据。")
    window_ref = w.cite(note, "/windows", "MR-04 窗口与授权范围")
    proof_ref = w.cite(w.gaps[0], "/editions", "通用卖点、PR-05 与 MR-04 版本")
    questions = (
        answer("为什么有的机型没有关联价值？", coverage, cover_ref),
        answer("同一机型归在多种方案里，成交怎么算？", note, window_ref),
        answer("这些方案如何回查原文？", "按价值编码查询 members 页，核对原始材料和本款卖点的引文。", proof_ref),
    )
    meta = w.finish(page, "产品价值地图", "查看同一价值的产品方案及观察成交范围。", note, questions, baseline)
    return ValueMapReport(**page.model_dump(), **meta)
