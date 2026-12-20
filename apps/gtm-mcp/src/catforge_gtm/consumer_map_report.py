"""MCP pages for the demand map and its brand-manager view."""

from collections import defaultdict
from collections.abc import Iterable
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .brief import Options, Presentation, Writer, answer
from .catalog import Record, Text, canonical_hash, require
from .categories import LABELS, RoutingError
from .consumer_insights import DemandInsights, Metric, PathFilter, RankDimension, analyze_demand, dimension_members
from .consumer_map import ConsumerMap, _basis, project_consumer_map
from .demand_coverage import read_coverage
from .demand_coverage_report import CoverageReport, describe_coverage
from .layout_findings import read_layout_study
from .market_size import SizingFilter, read_market_study
from .product_layout import read_product_layout
from .product_layout_report import LayoutReport, LayoutSection, describe_layout
from .release import Snapshot


class ConsumerMapRequest(Options, SizingFilter):
    category_code: Text = Field(max_length=64)
    view: Literal["demand", "layout", "demand_coverage"] = "demand"
    channel: Text | None = Field(None, max_length=128)
    section: LayoutSection = "coverage"
    layout_insights: bool = Field(False, strict=True, description="布局视图按同一问题和直接原文核对供给、角色成交及待核项")
    version: Text | None = None
    group: Text | None = Field(None, max_length=256)
    group_name: Text | None = Field(None, max_length=128)
    compare_group: Text | None = Field(None, max_length=256)
    path_filter: PathFilter | None = None
    metric: Metric = "both"
    rank_dimension: RankDimension | None = None
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=150, strict=True)

    @model_validator(mode="after")
    def paging(self):
        require(not self.offset or self.version, "翻页须传原版本")
        require(not self.rank_dimension or self.view == "demand" and not (
            self.group or self.group_name or self.compare_group or self.path_filter), "单维排序须使用完整品类")
        if self.view == "demand_coverage":
            require(self.section == "coverage" and not self.layout_insights and self.metric == "both"
                    and not (self.group or self.group_name or self.compare_group or self.path_filter or self.compare_week),
                    "同题回应按完整品类、单一期间和已发布渠道核查")
        elif self.view == "layout":
            require(self.channel and not self.group and self.weeks == 1 and self.compare_week is None
                    and not (self.group_name or self.compare_group or self.path_filter) and self.metric == "both",
                    "布局需要已发布渠道与单一业务周，并使用 section 分页")
        else:
            require(not self.layout_insights, "产品供给分析须使用布局视图")
            require(not (self.group and self.group_name) and (not self.compare_group or self.group or self.group_name),
                    "请选择一个需求分组，比较时再指定另一组")
            require(not self.path_filter or any(self.path_filter.model_dump().values()), "请指定要核查的同题条件")
            require(self.channel is None and self.section == "coverage" and self.limit <= 20,
                    "消费者地图每页最多 20 款，渠道与专题分页只用于产品布局")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if not self.layout_insights:
            data.pop("layout_insights", None)
        if self.view == "demand":
            for field in ("view", "channel", "section"):
                data.pop(field, None)
        else:
            for field in ("group_name", "compare_group", "path_filter", "metric", "rank_dimension"):
                data.pop(field, None)
        return data


class ConsumerMapPage(ConsumerMap):
    selected_group: str | None
    total: int
    matched: int
    offset: int
    next_offset: int | None


class ConsumerMapData(Record):
    version: Text
    summary: Text
    consumer_map: ConsumerMapPage
    insights: DemandInsights

    @property
    def scope(self):
        return self.consumer_map.scope

    @property
    def weekly_edition(self):
        return self.consumer_map.weekly_edition


class ConsumerMapReport(ConsumerMapData, Presentation):
    pass


def collect_consumer_members(pages: Iterable[ConsumerMapReport]) -> ConsumerMap:
    """Reassemble an unfiltered map only after checking every page and its question links."""
    members, links = {}, defaultdict(list)
    first = header = None
    for report in pages:
        page = report.consumer_map
        require(page.selected_group is None and page.matched == page.total and not report.insights.clarification
                and not report.insights.path_filter, "只可从未筛选总览重组全图")
        facts = page.model_dump(exclude={"members": True, "offset": True, "next_offset": True,
                                         "groups": {"__all__": {"links"}}})
        if first is None:
            first, header = report, facts
        require(first.insights == report.insights and facts == header and report.version == page.version
                and report.provenance.weekly_version == page.weekly_edition.version
                and report.provenance.snapshot_id == page.scope.snapshot, "地图、周版或条件不一致")
        roster = report.insights.roster
        stop = page.offset + len(page.members)
        require(page.total == len(roster) == len(set(roster)) and page.offset == len(members)
                and set(page.members) == set(roster[page.offset:stop]) and page.members
                and page.next_offset == (stop if stop < page.total else None), "地图缺页、重页或成员不一致")
        for sku, profile in page.members.items():
            require(profile.product.sku == sku and profile.version == page.version and profile.scope == page.scope
                    and profile.editions == page.editions, "成员或画像版本不一致")
            members[sku] = profile
        for group in page.groups:
            expected = {(sku, n.node) for sku, p in page.members.items() for n in p.needs
                        if (basis := _basis(n))[0] == group.basis and group.key.partition(":")[2] in basis[1]}
            require(len(expected) == len(group.links) and expected == {(x.sku, x.node) for x in group.links}
                    and {s for s, _ in expected} == set(group.skus).intersection(page.members),
                    "分组成员或同题路径不一致")
            links[group.key].extend(group.links)
    require(first and len(members) == first.consumer_map.total, "地图缺页或没有首页")
    original = first.consumer_map
    dimensions = dimension_members({(s, n.node): n for s, p in members.items() for n in p.needs})
    for row in first.insights.dimensions:
        refs = dimensions.pop((row.dimension, row.code, row.name), set())
        require(refs and len(refs) == row.questions and canonical_hash(sorted(refs)) == row.links_sha256
                and 0 <= row.market_index < len(first.insights.dimension_markets)
                and {s for s, _ in refs} == set(first.insights.dimension_markets[row.market_index].skus),
                "维度、同题关系或成交成员不一致")
    require(not dimensions, "维度目录缺失")
    groups = [g.model_copy(update={"links": tuple(links[g.key])}) for g in original.groups]
    return ConsumerMap(**original.model_dump(include=set(ConsumerMap.model_fields) - {"members", "groups"}),
                       members=members, groups=groups)


def _selection(groups, query):
    if not (query.group or query.group_name):
        return groups, None
    selected = []
    for term in (query.group or query.group_name, query.compare_group):
        if not term:
            continue
        matches = [g for g in groups if g.key == term]
        if not matches and term == query.group:
            raise RoutingError("未找到这个需求分组，请先查品类总览。")
        if not matches:
            matches = [g for g in groups if g.label == term]
        if not matches and len(term) >= 2:
            matches = [g for g in groups if term in g.label]
        if len(matches) != 1:
            names = "、".join(f"{i}. {g.label}（{'任务' if g.basis == 'task' else '关注点'} {g.key}）"
                             for i, g in enumerate(matches[:6], 1))
            return (), ("请在原问题中注明完整需求组编码。" + names if names else
                        "未找到指定的需求组，请按地图登记的组名或编码查询。")
        if matches[0] in selected:
            return (), "两个名称对应同一需求组，请提供不同的组名或编码。"
        selected.append(matches[0])
    return tuple(selected), None


def consumer_map_handler(snapshots: dict[str, Snapshot]):
    # Bind the cache to this server's immutable scoped snapshots and authorization.
    @lru_cache(maxsize=4)
    def layout_reader(category, channel, week, version, detailed):
        read = read_layout_study if detailed else read_product_layout
        return read(snapshots[category], channel, week=week, version=version)

    @lru_cache(maxsize=2)
    def coverage_reader(scope, grant, channel, week, weeks, version):
        snapshot = snapshots[scope.category_code]
        require(snapshot.scope == scope and snapshot.catalog.grant == grant, "授权范围已切换")
        return read_coverage(snapshot, SizingFilter(week=week, weeks=weeks), channel, version)

    return lambda query: get_consumer_map(snapshots, query, layout_reader=layout_reader, coverage_reader=coverage_reader)


def get_consumer_map(snapshots: dict[str, Snapshot], query: ConsumerMapRequest, *,
                     layout_reader=None, coverage_reader=None) -> ConsumerMapReport | LayoutReport | CoverageReport:
    snapshot = snapshots.get(query.category_code)
    if not snapshot or snapshot.scope.category_code != query.category_code:
        raise RoutingError("请指定已授权品类。")
    if query.view == "demand_coverage":
        snapshot.check_current()
        if query.version not in (None, snapshot.version):
            raise RoutingError("需求回应版本已切换，请重新查询。")
        result = (coverage_reader(snapshot.scope, snapshot.catalog.grant, query.channel, query.week, query.weeks,
                                  snapshot.version)
                  if coverage_reader else read_coverage(snapshot, SizingFilter(week=query.week, weeks=query.weeks),
                                                       query.channel, snapshot.version))
        snapshot.check_current()
        return describe_coverage(result, query)
    if query.view == "layout":
        snapshot.check_current()
        if query.version not in (None, snapshot.version):
            raise RoutingError("布局版本已切换，请重新查询。")
        read = read_layout_study if query.layout_insights else read_product_layout
        result = (layout_reader(query.category_code, query.channel, query.week, snapshot.version, query.layout_insights)
                  if layout_reader else read(snapshot, query.channel, week=query.week, version=query.version))
        snapshot.check_current()
        if query.layout_insights:
            return describe_layout(result.layout, query, result.analysis)
        return describe_layout(result, query)
    window = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    study = read_market_study(snapshot, window, version=query.version)
    result = project_consumer_map(snapshot, study)
    groups, clarification = _selection(result.groups, query)
    named = bool(query.group or query.group_name)
    insights = analyze_demand(result, study, groups, metric=query.metric, path_filter=query.path_filter,
                              rank_dimension=query.rank_dimension,
                              explicit=bool(query.compare_group and not clarification), clarification=clarification)
    keys = {g.key for g in groups}
    selected = tuple(sorted({s for g in groups for s in g.skus})) if named else insights.roster
    overlaps = tuple(x for x in result.intersections if not named or
                     (x.left in keys and x.right in keys if query.compare_group else keys & {x.left, x.right}))
    start, stop = query.offset, query.offset + query.limit
    if start and start >= len(selected):
        raise RoutingError("该页超出查询范围。")
    skus = selected[start:stop]
    page_keys = set(skus)
    page_groups = tuple(g.model_copy(update={"links": tuple(link for link in g.links if link.sku in page_keys)})
                        for g in groups)
    page = ConsumerMapPage(**result.model_dump(exclude={"members", "groups", "intersections"}),
                           members={sku: result.members[sku] for sku in skus}, groups=page_groups,
                           intersections=overlaps, selected_group=groups[0].key if named and groups else None,
                           total=len(result.members), matched=len(selected), offset=start,
                           next_offset=stop if stop < len(selected) else None)
    snapshot.check_current()
    return _describe(page, insights, query)


def _amount(value, suffix):
    if value is None:
        return "未知"
    number = format(value, ",f")
    return (number.rstrip("0").rstrip(".") if "." in number else number) + suffix


def _totals(row):
    if not row.expected_cells:
        return "无关联款"
    if not row.observed_cells:
        return "暂无成交记录"
    units = _amount(row.units, "台") if row.units is not None else "销量缺报"
    revenue = _amount(row.revenue, "元") if row.revenue is not None else "销额缺报"
    return units + "、" + revenue


def _rates(row):
    return "、".join(f"{value:.2f}%" if value is not None else "份额未知"
                    for value in (row.volume_share_pct, row.revenue_share_pct))


def _market(page, insights, labels, reach):
    lines, reverse = [], []
    metrics = ("units", "revenue") if insights.metric != "revenue" else ("revenue", "units")
    for i, base in enumerate(page.category_channels):
        best, results = {}, []
        for metric in metrics:
            title, unit = ("销量", "台") if metric == "units" else ("销额", "元")
            order = next(row.order for row in insights.market_examples
                         if row.channel == base.channel and row.metric == metric)
            best[metric] = [r.key for r in order if r.rank == 1]
            if not order:
                results.append(title + ("分母为零或未知，暂不排序" if not getattr(base.current, metric)
                                       else "缺组内记录，暂不排序"))
                continue
            keys = best[metric]
            row = reach[keys[0]].channels[i]
            pct = row.volume_share_pct if metric == "units" else row.revenue_share_pct
            leader = ("并列" if len(keys) > 1 else "") + ("最高" if len(labels) > 1 else "")
            names = "、".join(labels[k] for k in keys[:2]) + (f"等{len(keys)}组" if len(keys) > 2 else "")
            size = _amount(getattr(row.current, metric), unit)
            cells = getattr(row.current, metric + "_cells")
            label = "首组" if len(keys) > 1 else ""
            results.append(f"{title}{leader}「{names}」{size}，占{pct:.2f}%（{label}有效{cells}/{row.current.expected_cells}格）")
        if best["units"] and best["revenue"] and set(best["units"]) != set(best["revenue"]):
            reverse.append(base.channel)
        lines.append(f"{base.channel}品类观察{_totals(base.current)}，" + "，".join(results) + "。")
    return "".join(lines) or "暂无已发布的观察渠道。", reverse


def _path(trace, label, filters):
    row = trace.example
    if not row:
        return f"「{label}」没有符合条件的同题记录。"
    parts = [f"「{label}」共{trace.questions}题，五项同题有据{trace.complete}题、"
             f"{len(trace.complete_market.skus)}款。{row.model}的“{row.factor}”"]
    for name, item, term in (("客群", row.audience, filters.audience), ("场景", row.scene, filters.scene),
                              ("任务", row.task, None)):
        if not item:
            parts.append(name + "待补")
        else:
            tag = next((t for t in item.tags if term in (t.name, t.code)), None)
            parts.append(name + (tag.name if tag else item.name))
    parts.append("关注" + row.concern.name if row.concern else "适用标准的关注点待补")
    parts.append("对应产品利益" + row.value.name if row.value else "同标准的产品利益待补")
    if row.criterion:
        response = row.criterion.responses[row.response_index]
        if response.point and response.quotes:
            quote = response.quotes[0].excerpt
            parts.append("直接回应“" + quote + "”" if len(quote) <= 80 else "直接回应原文见同题证据")
    return "，".join(parts) + "。不能把整组成交归到这个例子。"


def _brands(trace, label, reach):
    brands = sorted(trace.brands.items(), key=lambda item: (-item[1], item[0]))
    known = "、".join(f"{name} {n}款" for name, n in brands[:2])
    if len(brands) > 2:
        known += f"等{len(brands)}个品牌"
    return (f"「{label}」关联{len(reach.skus)}款，" + (known or "无登记品牌") +
            (f"，另有{trace.unregistered}款未登记" if trace.unregistered else "") + "。")


def _comparison(insights, labels):
    pair = insights.comparison
    if not pair:
        if len(labels) == 1:
            return "本次只看一组，不能据此排除其他组也覆盖同一款。可再点名另一组核对并集。"
        return "当前范围内没有可列的两组非空交集。跨组汇总仍须按同一款、周和渠道去重。"
    a, b = labels[pair.left], labels[pair.right]
    parts = [f"「{a}」「{b}」重叠{len(pair.shared.skus)}款，其中同题{len(pair.same_question_skus)}款，"
             f"各自独有{len(pair.left_only.skus)}、{len(pair.right_only.skus)}款，并集{len(pair.union.skus)}款。"]
    if len(insights.largest_pairs) > 1:
        parts.append(f"共{len(insights.largest_pairs)}对并列最大交集。")
    for i, union in enumerate(pair.union.channels):
        parts.append(f"{union.channel}并集观察{_totals(union.current)}。")
        if pair.shared.skus:
            parts.append(f"其中重叠款{_totals(pair.shared.channels[i].current)}。")
        if pair.right_only.skus:
            parts.append(f"加上后组多覆盖的机型观察到{_totals(pair.right_only.channels[i].current)}。")
    return "".join(parts)


def _describe(page, insights, query):
    writer = Writer()
    title = LABELS.get(query.category_code, query.category_code) + "消费者洞察地图"
    context = "本期 " + "、".join(page.windows.current) + "。"
    context += ("对照期 " + "、".join(page.windows.previous) + "。" if page.windows.previous else "缺等长对照周。")
    context += "格按机型、渠道和周计算，量额分开核对。"
    focus = "建议从代表机型回看同一选购问题的客群、场景、选择标准和直接回应。"
    questions = ()
    summary = insights.clarification
    if not summary:
        summary, questions = _findings(writer, insights, page, query)
    data = ConsumerMapData(version=page.version, summary=summary, consumer_map=page, insights=insights)
    meta = writer.finish(data, title, context, focus, questions, query)
    return ConsumerMapReport(**data.model_dump(), **meta)


def _findings(writer, insights, page, query):
    labels = {g.key: g.label + ("（关注点回退）" if g.basis == "concern" else "") for g in page.groups}
    traces = {r.key: r for r in insights.path_coverage}
    reach = {g.key: traces[g.key].filtered_market or g for g in page.groups}
    candidates = [r.order[0].key for r in insights.market_examples if r.order
                  and (insights.metric == "both" or insights.metric == r.metric)]
    first = next((k for k in labels if reach[k].skus), None)
    key = first if page.selected_group else next(iter(candidates), first)
    fields = {"scene": "场景", "audience": "客群", "concern": "关注点", "value": "产品利益"}
    dimension = query.rank_dimension
    if dimension:
        entries = {d.code: d for d in insights.dimensions if d.dimension == dimension}
        labels = {code: entry.name for code, entry in entries.items()}
        reach = {code: insights.dimension_markets[e.market_index] for code, e in entries.items()}
        key = insights.dimension_focus.code if insights.dimension_focus else None
    scope = ("、".join(fields[f] + v for f, v in query.path_filter.model_dump().items() if v)
             if query.path_filter else "")
    if page.selected_group:
        scope = "、".join(x for x in (scope, *labels.values()) if x)
    summary, reverse = _market(page, insights, labels, reach)
    if dimension:
        summary = f"按{fields[dimension]}分组，共{len(labels)}组，组内同款去重。" + summary
    elif insights.filtered_union:
        filtered = insights.filtered_union
        lines = "，".join(c.channel + _totals(c.current) for c in filtered.channels)
        summary = f"「{scope}」在所查组内同题匹配{len(filtered.skus)}款，去重观察{lines or '未知'}。" + summary
    elif scope:
        summary = f"核对「{scope}」的同题记录。" + summary
    if reverse:
        summary += "、".join(reverse) + "的量额首位不同，先区分看销量还是销额。"
    decision = writer.add("分渠道规模", summary, "/insights/market_examples", "MR-04 观察量额与同渠道品类分母",
                          "conditional")
    coverage = (f"品类{page.total}款，{len(page.ungrouped)}款未归组。{insights.questions}题中"
                f"{insights.grouped_questions}题可分组，{page.missing_common_by_dimension['scene']}题缺通用场景。"
                f"所列组{'筛选前' if query.path_filter else ''}五项同题有据{insights.complete_questions}题、"
                f"{insights.complete_skus}款。")
    if dimension:
        skus = {s for row in reach.values() for s in row.skus}
        coverage = (f"品类{page.total}款，{len(skus)}款有通用{fields[dimension]}。{insights.questions}题中"
                    f"{page.missing_common_by_dimension[dimension]}题缺通用{fields[dimension]}。"
                    f"按需求未归组的{len(page.ungrouped)}款仍保留可核的单维关联。")
    brands = "暂无可核对品牌的关联机型。"
    refs = [decision]
    if dimension and key:
        sample = insights.dimension_focus
        brands = _brands(sample, labels[key], reach[key])
        path = (f"可回查{entries[key].questions}题，例如{sample.model}的“{sample.factor}”。"
                f"同题有{fields[dimension]}依据，不能据此推断完整场景和购买偏好。")
        refs.append(writer.add("谁在覆盖", brands + path, "/insights/dimension_focus",
                               "CI-04 单维标签与同题实例，登记品牌按款去重", "conditional"))
    elif key:
        i = list(labels).index(key)
        trace = traces[key]
        brands = _brands(trace, labels[key], reach[key])
        path = _path(trace, labels[key], query.path_filter or PathFilter())
        refs.append(writer.add("谁在覆盖", brands + path, f"/insights/path_coverage/{i}",
                               "CI-04 同题客群与适用标准，登记品牌按款去重", "conditional"))
    comparison = _comparison(insights, labels)
    shared = writer.add("去重看两组", comparison, "/insights/comparison" if insights.comparison else
                        "/insights/largest_pairs", "两组同版名单和各渠道并集重算", "conditional")
    missing = writer.add("还缺哪些关系", coverage, "/insights", "全品类问题、已分组及同题完整题", "coverage")
    extras = () if dimension else reach.items()
    for i, (code, group) in enumerate(extras):
        if code != key and not page.selected_group:
            continue
        lines = [f"{c.channel}观察{_totals(c.current)}，量额占比依次为{_rates(c)}。" +
                 (f"对照期{_totals(c.previous)}。" if page.windows.previous else "") for c in group.channels]
        pointer = f"/insights/path_coverage/{i}/filtered_market" if query.path_filter else f"/consumer_map/groups/{i}"
        writer.add(labels[code], _brands(traces[code], labels[code], group) + "".join(lines),
                   pointer, "需求关联范围和同渠道周表", "conditional")
    market_refs = [decision, writer.cite("分渠道的全量授权分母。", "/consumer_map/category_channels", "MR-04 品类观察")]
    pointer = "/insights/path_coverage" if query.path_filter else "/consumer_map/groups"
    if dimension:
        pointer = "/insights/dimension_markets"
        market_refs.append(writer.cite("单维目录与对应机型集合。", "/insights/dimensions", "CI-04 单维归类"))
    market_refs.append(writer.cite("参与排序的各组机型和观察量额。", pointer, "同周同渠道的分组覆盖"))
    if query.path_filter:
        market_refs.append(writer.cite("指定条件下有同题证据的机型并集。", "/insights/filtered_union", "逐题核对后去重"))
    writer.findings[0] = writer.findings[0].model_copy(update={"evidence_refs": tuple(market_refs)})
    if dimension and key:
        writer.findings[1] = writer.findings[1].model_copy(update={"evidence_refs": (refs[1], *market_refs[2:])})
        refs.extend(market_refs[2:])
    elif key:
        pointer = f"/insights/path_coverage/{list(labels).index(key)}/example"
        witness = writer.cite(path, pointer, "同款选购问题与本款标准")
        writer.findings[1] = writer.findings[1].model_copy(update={"evidence_refs": (refs[1], witness)})
        refs.append(witness)
    writer.gaps.append("关联款可跨组，渠道分列。缺报保留未知。成交不证明真实偏好、购买原因或人数。")
    return summary, (
        answer("哪些品牌在覆盖，能说需求已经满足吗？", brands + "关联产品需再核同题回应，真实满足情况待验证。", *refs),
        answer("两组去重后有多大？", comparison + "独有部分只说明新增覆盖，不能预测新增销售。", shared),
        answer("还缺哪些同题依据？", coverage + "先回看原场景与本款客群，不能跨题补证。", missing),
    )
