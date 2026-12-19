"""Bounded MCP presentation of the shared market measurements."""

from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .brand_performance import read_brand_performance
from .brand_performance_report import BrandPerformanceReport, brand_performance_report
from .brand_position import BrandPosition, read_brand_position
from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, require
from .categories import LABELS, RoutingError
from .competitor_profile import CompetitorProfileReport, competitor_profile_report, read_competitor_profile
from .competitor_strategy import StrategyReport, competitor_strategy_report, read_competitor_strategy
from .consumer_map import read_consumer_map
from .market_competition_report import CompetitionReport, competition_report
from .market_environment import read_environment
from .market_environment_report import EnvironmentReport, environment_report
from .market_size import (ChannelSize, Component, CoverageCounts, Dimension, MarketSlice,
                          SizingFilter, Windows, channel_sizes, composition, coverage_counts,
                          market_members, read_market_study)
from .portfolio import read_portfolio
from .portfolio_report import PortfolioReport, portfolio_report
from .pricing_ladder import read_pricing_ladder
from .pricing_ladder_report import PricingLadderReport, pricing_ladder_report
from .promotion_plan import PromotionInput, read_promotion_plan
from .promotion_report import PromotionReport, promotion_report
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


class CompetitionInput(SizingInput):
    view: Literal["size", "competition"] = "size"


class SizingRequest(CompetitionInput):
    view: Literal["size", "competition", "environment", "portfolio", "brand_performance",
                  "competitor_profile", "competitor_strategy", "pricing_ladder", "promotion_plan"] = "size"
    brand: Text | None = Field(None, description="市场地位、品牌经营、竞品研究或价格体系的主品牌原名")
    compare_channel: Text | None = Field(None, description="仅价格体系可选其他已发布成交渠道，按同款同周对照")
    promotion_brief: PromotionInput | None = None

    @model_validator(mode="after")
    def pagination(self):
        require(not self.offset or (self.version and (self.channel or self.brand)),
                "翻页需固定原版本，市场构成翻页还需指定渠道")
        require(not self.brand or (self.view in ("size", "brand_performance", "competitor_profile",
                                                 "competitor_strategy", "pricing_ladder")
                                   and not self.fields and self.coverage == "all" and self.dimension == "market"),
                "品牌地位图只接受品类、市场、渠道及期间条件")
        require(self.view != "brand_performance" or self.brand, "经营表现需要指定主品牌")
        return self

    @model_validator(mode="after")
    def competition_selection(self):
        if self.view in ("competitor_profile", "competitor_strategy"):
            require(self.brand and not self.offset, "竞争品牌研究需要主品牌名称，返回全品牌布局")
        if self.view == "competition":
            require(len(self.fields) <= 1 and self.coverage == "all" and self.dimension == "market",
                    "战场竞争格局支持全品类、基础市场或单个战场")
        if self.view == "environment":
            require(self.dimension == "market", "经营环境视图同时返回市场、战场和需求组，无需选择构成维度")
        if self.view == "portfolio":
            require(self.dimension == "market", "组合视图返回全部贡献分组，无需选择构成维度")
        if self.view == "pricing_ladder":
            require(self.channel and self.category_code == "REFRIGERATOR" and self.weeks == 1 and not self.compare_week
                    and not self.market and not self.fields and self.coverage == "all" and self.dimension == "market"
                    and not self.offset, "冰箱价格体系按整类授权范围、单周和指定渠道读取")
        else:
            require(self.compare_channel is None, "对照渠道仅适用于价格体系")
        if self.view == "promotion_plan":
            require(self.promotion_brief is not None and self.channel and not self.market and not self.fields
                    and not self.offset and not self.week and not self.compare_week and self.weeks in (1, 4)
                    and self.dimension == "market" and self.coverage == "all", "促销试算需最新四周、单一渠道及促销简报")
        else:
            require(self.promotion_brief is None, "促销简报仅用于促销方案")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.compare_channel is None:
            data.pop("compare_channel", None)
        if self.promotion_brief is None:
            data.pop("promotion_brief", None)
        return data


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


class BrandPage(BrandPosition):
    summary: Text
    row_count: int
    next_offset: int | None


class BrandReport(BrandPage, Presentation):
    pass


def _format(value):
    return f"{value:,.2f}" if value is not None else "未知"


def _brand_report(study, query: SizingRequest) -> BrandReport:
    result = read_brand_position(study, query.brand, market=query.market, channel=query.channel)
    stop = query.offset + query.limit
    if query.offset and query.offset >= len(result.rows):
        raise RoutingError("该页超出查询范围。")
    label = LABELS.get(result.scope.category_code, result.scope.category_code)
    page = BrandPage(**result.model_dump(exclude={"rows"}), rows=result.rows[query.offset:stop],
                     summary=f"{result.brand_name}在{label}授权范围的位置，当页 {len(result.rows[query.offset:stop])} 行。",
                     row_count=len(result.rows), next_offset=stop if stop < len(result.rows) else None)
    writer = Writer()
    for i, row in enumerate(page.rows):
        title = " · ".join(x for x in (row.channel, row.market or label, row.field_name, row.band) if x)
        if row.brand and (row.units_rank is not None or row.revenue_rank is not None):
            notes = []
            if row.units_rank is not None:
                notes.append(f"观察销量 {_format(row.brand.units)} 台，销量份额 {_format(row.brand.units_share_pct)}%，"
                             f"销量第 {row.units_rank}/{row.brands_with_units}。")
            if row.revenue_rank is not None:
                notes.append(f"观察销额 {_format(row.brand.revenue)} 元，销额份额 {_format(row.brand.revenue_share_pct)}%，"
                             f"销额第 {row.revenue_rank}/{row.brands_with_revenue}。")
            if row.revenue_share_gap_pp is not None:
                notes.append(f"较本品类同渠道品牌销额份额差 {_format(row.revenue_share_gap_pp)} 个百分点。")
            detail = "".join(notes)
        else:
            detail = "暂无可排位的品牌观察量额。"
        writer.add(title, detail, f"/rows/{i}", "同渠道同范围周成交", "conditional")
    ref = writer.cite("同品类、同渠道观察分母", "/rows", "冻结授权周成交")
    questions = (
        answer("份额的分母是什么？", "选定冰箱范围内，同周同渠道所有授权机型的对应指标观察合计。", ref),
        answer("为什么价带名次会不同？", "每个机型按当周该渠道的成交均价进入固定价带。各档按本档的观察量额比较。", ref),
        answer("如何判断优势市场或薄弱市场？", "先看该范围相对同渠道品类基线的销额份额差，再结合销量、销额、排名和覆盖。", ref),
    )
    if not page.rows:
        writer.gaps.append("当前选择没有可用的周成交渠道。")
    context = ("本期 " + "、".join(page.windows.current) + "。按事实主品牌汇总，有效量额分别排位，"
               "并列后跳位。价带按观察到的成交均价分组。相对位置是当前授权观察内的条件判断。")
    meta = writer.finish(page, result.brand_name + "市场地位图", context,
                         "结合份额差、同范围排名和成交覆盖核查强弱位置。", questions, query)
    return BrandReport(**page.model_dump(), **meta)


def get_market_size(
    snapshots: dict[str, Snapshot], query: SizingRequest,
) -> (SizingReport | CompetitionReport | BrandReport | EnvironmentReport | PortfolioReport
      | BrandPerformanceReport | CompetitorProfileReport | StrategyReport | PricingLadderReport | PromotionReport):
    snapshot = snapshots.get(query.category_code)
    if not snapshot or snapshot.scope.category_code != query.category_code:
        raise RoutingError("请指定已授权的品类。")
    window = SizingFilter(week=query.week, weeks=4 if query.view == "promotion_plan" else query.weeks,
                          compare_week=query.compare_week)
    study = read_market_study(snapshot, window, version=query.version)
    if query.channel and query.channel not in study.channels:
        raise RoutingError("周表未发布指定渠道。")
    if query.view == "competition":
        return competition_report(study, CompetitionInput.model_validate(query.model_dump(exclude={"brand"})))
    if query.view == "pricing_ladder":
        return pricing_ladder_report(read_pricing_ladder(snapshot, study, channel=query.channel, brand=query.brand,
                                                         compare_channel=query.compare_channel), query)
    if query.view == "promotion_plan":
        return promotion_report(read_promotion_plan(snapshot, study, query.channel, query.promotion_brief), query)
    if query.view in ("competitor_profile", "competitor_strategy"):
        data = read_competitor_profile(snapshot, study, window, brand=query.brand,
                                       market=query.market, channel=query.channel)
        if query.view == "competitor_strategy":
            return competitor_strategy_report(read_competitor_strategy(snapshot, study, data), query)
        return competitor_profile_report(data, query)
    if query.view == "brand_performance":
        result = read_brand_performance(snapshot, study, query.brand, market=query.market, channel=query.channel)
        return brand_performance_report(result, query)
    if query.brand:
        return _brand_report(study, query)
    selection = MarketSlice(market=query.market, fields=query.fields, operation=query.operation,
                            coverage=query.coverage)
    if query.view == "environment":
        consumer = read_consumer_map(snapshot, window, version=study.market_map.version)
        return environment_report(read_environment(snapshot, study, consumer, selection, channel=query.channel), query)
    if query.view == "portfolio":
        return portfolio_report(read_portfolio(snapshot, study, selection, channel=query.channel), query)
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
    # Keep the original MR-04 request signature for saved follow-ups.
    size_query = SizingInput.model_validate(query.model_dump(exclude={"view", "brand"}))
    meta = writer.finish(data, name + "市场容量与份额",
                         f"本期 {current}，对比期 {previous}。实际周成交按成员归集，未执行模型分摊。"
                         "观测渠道单列。池内观察量额与份额只适用于本次授权范围。",
                         "按市场和战场核对成交覆盖，再比较品牌或机型份额。", questions, size_query)
    return SizingReport(**data.model_dump(), **meta)
