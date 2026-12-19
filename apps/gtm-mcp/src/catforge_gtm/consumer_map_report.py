"""MCP pages for the demand map and its brand-manager view."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .brief import Options, Presentation, Writer, answer
from .catalog import Record, Text, require
from .categories import LABELS, RoutingError
from .consumer_map import ConsumerMap, read_consumer_map
from .market_size import SizingFilter
from .product_layout import read_product_layout
from .product_layout_report import LayoutReport, LayoutSection, describe_layout
from .release import Snapshot


class ConsumerMapRequest(Options, SizingFilter):
    category_code: Text = Field(max_length=64)
    view: Literal["demand", "layout"] = "demand"
    channel: Text | None = Field(None, max_length=128)
    section: LayoutSection = "coverage"
    version: Text | None = None
    group: Text | None = Field(None, max_length=256)
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=150, strict=True)

    @model_validator(mode="after")
    def paging(self):
        require(not self.offset or self.version, "翻页须传原版本")
        if self.view == "layout":
            require(self.channel and not self.group and self.weeks == 1 and self.compare_week is None,
                    "布局需要已发布渠道与单一业务周，并使用 section 分页")
        else:
            require(self.channel is None and self.section == "coverage" and self.limit <= 20,
                    "消费者地图每页最多 20 款，渠道与专题分页只用于产品布局")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.view == "demand":
            for field in ("view", "channel", "section"):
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

    @property
    def scope(self):
        return self.consumer_map.scope

    @property
    def weekly_edition(self):
        return self.consumer_map.weekly_edition


class ConsumerMapReport(ConsumerMapData, Presentation):
    pass


def _coverage(group):
    parts = []
    for channel in group.channels:
        units = f"{channel.current.units:,.0f} 台" if channel.current.units is not None else "销量未知"
        share = (f"占该渠道品类观察量 {channel.volume_share_pct:,.2f}%"
                 if channel.volume_share_pct is not None else "同口径份额未知")
        parts.append(f"{channel.channel}观察{units}，{share}，有记录 {channel.current.observed_skus} 款")
    return "。".join(parts) + "。" if parts else "暂无已发布观察渠道。"


def consumer_map_handler(snapshots: dict[str, Snapshot]):
    # Bind the cache to this server's immutable scoped snapshots and authorization.
    @lru_cache(maxsize=4)
    def layout_reader(category, channel, week, version):
        return read_product_layout(snapshots[category], channel, week=week, version=version)

    return lambda query: get_consumer_map(snapshots, query, layout_reader=layout_reader)


def get_consumer_map(snapshots: dict[str, Snapshot], query: ConsumerMapRequest, *,
                     layout_reader=None) -> ConsumerMapReport | LayoutReport:
    snapshot = snapshots.get(query.category_code)
    if not snapshot or snapshot.scope.category_code != query.category_code:
        raise RoutingError("请指定已授权品类。")
    if query.view == "layout":
        snapshot.check_current()
        if query.version not in (None, snapshot.version):
            raise RoutingError("布局版本已切换，请重新查询。")
        result = (layout_reader(query.category_code, query.channel, query.week, snapshot.version)
                  if layout_reader else read_product_layout(snapshot, query.channel, week=query.week, version=query.version))
        snapshot.check_current()
        return describe_layout(result, query)
    result = read_consumer_map(snapshot, SizingFilter(week=query.week, weeks=query.weeks,
                                                      compare_week=query.compare_week), version=query.version)
    groups, overlaps = result.groups, result.intersections
    selected = tuple(result.members)
    if query.group:
        groups = tuple(g for g in groups if g.key == query.group)
        if not groups:
            raise RoutingError("未找到这个需求分组，请先查品类总览。")
        selected = groups[0].skus
        overlaps = tuple(x for x in overlaps if query.group in (x.left, x.right))
    start, stop = query.offset, query.offset + query.limit
    if start and start >= len(selected):
        raise RoutingError("该页超出查询范围。")
    skus = selected[start:stop]
    page_keys = set(skus)
    page_groups = tuple(g.model_copy(update={"links": tuple(link for link in g.links if link.sku in page_keys)})
                        for g in groups)
    page = ConsumerMapPage(**result.model_dump(exclude={"members", "groups", "intersections"}),
                           members={sku: result.members[sku] for sku in skus}, groups=page_groups,
                           intersections=overlaps, selected_group=query.group, total=len(result.members),
                           matched=len(selected), offset=start, next_offset=stop if stop < len(selected) else None)
    writer = Writer()
    hits = page.total - len(page.ungrouped)
    summary = f"品类授权 {page.total} 款，{hits} 款可归入需求分组，{len(page.ungrouped)} 款待归类。"
    if query.group:
        summary += f"「{groups[0].label}」关联 {page.matched} 款。"
    covered = writer.add("授权范围", summary, "/consumer_map", "同版授权成员与选购问题", "coverage")
    order = sorted(enumerate(page.groups), key=lambda row: (-len(row[1].skus), row[1].key))
    for i, group in order[:5]:
        names = "、".join(c.name for c in group.concerns[:4])
        detail = f"同题关联 {len(group.skus)} 款。" + (f"资料涉及的核对项包括{names}。" if names else "")
        writer.add(group.label, detail + _coverage(group), f"/consumer_map/groups/{i}",
                   "同一选购问题和同渠道周成交", "conditional")
    overlap = writer.cite(f"{len(page.multiple_groups)} 款涉及多组。", "/consumer_map/multiple_groups",
                          "需求分组去重与交集")
    questions = (
        answer("待归类的机型还能回看吗？", summary + "用总览明细检查本款缺少的同题关系。", covered),
        answer("各组观察销量可以相加吗？", "不同需求分组会覆盖同一款。合计须先取 SKU 并集，再按同渠道和业务周去重汇总。", overlap),
        answer("这些成交说明多少人因为该需求购买？", "成交只描述关联机型的表现。真实购买理由、客群规模及偏好需单独获取消费者证据。", covered),
    )
    writer.gaps.append("关联机型可跨组重叠。价量按每个渠道分别观察，实际购买理由和人群规模需独立证据。")
    data = ConsumerMapData(version=result.version, summary=summary, consumer_map=page)
    title = LABELS.get(query.category_code, query.category_code) + "消费者洞察地图"
    context = "本期 " + "、".join(page.windows.current) + "。型号、场景和任务沿同题证据回查。"
    meta = writer.finish(data, title, context, "从分组覆盖定位有证据的选购问题，再核对成交。", questions, query)
    return ConsumerMapReport(**data.model_dump(), **meta)
