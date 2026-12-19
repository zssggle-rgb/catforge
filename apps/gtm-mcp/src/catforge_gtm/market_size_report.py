"""Bounded MCP presentation of the shared market measurements."""

from typing import Literal

from pydantic import Field, model_validator

from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, require
from .categories import LABELS, RoutingError
from .consumer_map import read_consumer_map
from .market_competition_report import CompetitionReport, competition_report
from .market_environment import read_environment
from .market_environment_report import EnvironmentReport, environment_report
from .market_size import (ChannelSize, Component, CoverageCounts, Dimension, MarketSlice,
                          SizingFilter, Windows, channel_sizes, composition, coverage_counts,
                          market_members, read_market_study)
from .release import Snapshot
from .retail import WeeklyEdition
from .semantic import Edition


class SizingInput(Options, SizingFilter, MarketSlice):
    category_code: Text = Field(max_length=64)
    version: Text | None = None
    channel: Text | None = None
    dimension: Dimension = "market"
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=30, strict=True)

    @model_validator(mode="after")
    def pagination(self):
        require(not self.offset or (self.version and self.channel), "翻页需固定原版本和渠道")
        return self


class SizingRequest(SizingInput):
    view: Literal["size", "competition", "environment"] = "size"

    @model_validator(mode="after")
    def competition_selection(self):
        if self.view == "competition":
            require(len(self.fields) <= 1 and self.coverage == "all" and self.dimension == "market",
                    "战场竞争格局支持全品类、基础市场或单个战场")
        if self.view == "environment":
            require(self.dimension == "market", "经营环境视图同时返回市场、战场和需求组，无需选择构成维度")
        return self


class ChannelPage(ChannelSize):
    components: tuple[Component, ...]
    component_count: int
    next_offset: int | None


class SizingData(Record):
    scope: ProductScope
    version: Text
    method_version: Text
    summary: Text
    edition: Edition
    weekly_edition: WeeklyEdition
    band_basis: Text | None
    price_period: Text | None
    windows: Windows
    selection: MarketSlice
    coverage: CoverageCounts
    dimension: Dimension
    channels: tuple[ChannelPage, ...]


class SizingReport(SizingData, Presentation):
    pass


def _format(value):
    return f"{value:,.2f}" if value is not None else "未知"


def get_market_size(snapshots: dict[str, Snapshot], query: SizingRequest) -> SizingReport | CompetitionReport | EnvironmentReport:
    snapshot = snapshots.get(query.category_code)
    if not snapshot or snapshot.scope.category_code != query.category_code:
        raise RoutingError("请指定已授权的品类。")
    period = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    study = read_market_study(snapshot, period, version=query.version)
    if query.channel and query.channel not in study.channels:
        raise RoutingError("周表未发布指定渠道。")
    if query.view == "competition":
        return competition_report(study, query)
    selection = MarketSlice(market=query.market, fields=query.fields, operation=query.operation,
                            coverage=query.coverage)
    if query.view == "environment":
        consumer = read_consumer_map(snapshot, period, version=study.market_map.version)
        return environment_report(read_environment(snapshot, study, consumer, selection, channel=query.channel), query)
    members = market_members(study, selection)
    channels = []
    for result in channel_sizes(study, members):
        if query.channel and query.channel != result.channel:
            continue
        rows = composition(study, members, result, query.dimension)
        stop = query.offset + query.limit
        if query.offset and query.offset >= len(rows):
            raise RoutingError("该页超出查询范围。")
        channels.append(ChannelPage(**result.model_dump(), components=rows[query.offset:stop],
                                    component_count=len(rows), next_offset=stop if stop < len(rows) else None))

    name = query.market or LABELS.get(query.category_code, query.category_code)
    summary = f"{name}所选范围含 {len(members)} 款，成交按观测渠道分别统计。"
    coverage = coverage_counts(members)
    data = SizingData(scope=snapshot.scope, version=snapshot.version, method_version=study.method_version,
                      summary=summary, edition=study.market_map.edition, band_basis=study.market_map.band_basis,
                      price_period=study.market_map.price_period, weekly_edition=study.weekly_edition,
                      windows=study.windows, selection=selection, coverage=coverage,
                      dimension=query.dimension, channels=channels)
    writer = Writer()
    for i, channel in enumerate(data.channels):
        current, growth = channel.current, channel.growth
        path = f"/channels/{i}"
        writer.add(channel.channel,
                   f"已观察销量 {_format(current.units)} 台，销额 {_format(current.revenue)} 元。"
                   f"有成交记录的机型 {current.observed_skus}/{coverage.members} 款，"
                   f"周记录 {current.observed_cells}/{current.expected_cells}。", path + "/current", "同渠道周成交",
                   "observed" if current.observed_cells else "coverage")
        if growth.matched_skus:
            writer.add(channel.channel + "两期对照",
                       f"使用两期每周量额均可用的 {growth.matched_skus} 款，"
                       f"销量增速 {_format(growth.units_pct)}%，销额增速 {_format(growth.revenue_pct)}%。",
                       path + "/growth", "同成员、同渠道等长窗口", "conditional")
        if channel.components:
            first = channel.components[0]
            writer.add(channel.channel + "当页首项",
                       f"{first.label}，已观察销额 {_format(first.revenue)} 元，"
                       f"占所选范围已观察销额 {_format(first.revenue_share_pct)}%。",
                       path + "/components/0", "同范围观察销额分母")
    if not data.channels:
        writer.gaps.append("正式周表内暂无授权渠道观察。")
    if data.channels and not any(channel.growth.matched_skus for channel in data.channels):
        writer.gaps.append("缺少两期连续可比成交，增速未知。")
    if query.dimension == "price_band" and data.price_period:
        writer.gaps.append(f"采用 {data.price_period} 发布的固定分界，按每个机型每周每渠道的成交均价分档。")
    ref = writer.add("地图覆盖", f"直接关联战场 {coverage.with_fields} 款，仅基础市场 {coverage.base_only} 款，"
                     f"未归属 {coverage.unassigned} 款，归属冲突 {coverage.conflicts} 款。",
                     "/coverage", "MR-03 授权成员", "coverage")
    current = "、".join(data.windows.current)
    previous = "、".join(data.windows.previous) or "未覆盖"
    windows_ref = writer.cite(f"本期 {current}，对比期 {previous}。", "/windows", "冻结业务周")
    questions = (
        answer("两个战场合起来怎么算？", "指定同市场两场并用 union，联集内同款每周每渠道仅计一次。", ref),
        answer("市场增速怎样保持可比？", "两期等长，每个渠道只用两期每周都具有销量与销额的同一组机型。", windows_ref),
        answer("这里的份额面向哪个范围？", "同渠道、同本期、同选择条件的授权机型观察量额为分母，缺记录留空。", ref),
    )
    # Keep the pre-CR-03 identity usable for saved MR-04 follow-ups.
    size_query = SizingInput.model_validate(query.model_dump(exclude={"view"}))
    meta = writer.finish(data, name + "市场容量与份额",
                         f"本期 {current}，对比期 {previous}。实际周成交按成员归集，未执行模型分摊。"
                         "观测渠道单列。池内观察量额与份额只适用于本次授权范围。",
                         "按市场和战场核对成交覆盖，再比较品牌或机型份额。", questions, size_query)
    return SizingReport(**data.model_dump(), **meta)
