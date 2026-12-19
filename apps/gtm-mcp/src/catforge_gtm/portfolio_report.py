"""MCP presentation of BA-04, with bounded SKU detail and complete group totals."""

from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .categories import RoutingError
from .market_size import CoverageCounts, MarketSlice, Windows
from .portfolio import Portfolio, PortfolioChannel, PortfolioMember
from .retail import WeeklyEdition


class PortfolioPage(PortfolioChannel):
    product_count: int
    next_offset: int | None


class PortfolioData(Record):
    scope: ProductScope
    version: Text
    method_version: Text
    weekly_edition: WeeklyEdition
    market_edition: Text
    band_basis: Text | None
    price_period: Text | None
    selection: MarketSlice
    windows: Windows
    summary: Text
    category_coverage: CoverageCounts
    market_coverage: CoverageCounts
    portfolio_coverage: CoverageCounts
    members: tuple[PortfolioMember, ...]
    channels: tuple[PortfolioPage, ...]


class PortfolioReport(PortfolioData, Presentation):
    pass


def _format(value):
    return "未知" if value is None else f"{value:,.2f}"


def portfolio_report(portfolio: Portfolio, query) -> PortfolioReport:
    channels = []
    shown = set()
    stop = query.offset + query.limit
    for channel in portfolio.channels:
        if query.offset and query.offset >= len(channel.products):
            raise RoutingError("该页超出产品组合范围。")
        products = channel.products[query.offset:stop]
        shown.update(row.sku for row in products)
        channels.append(PortfolioPage(
            **channel.model_dump(exclude={"products"}), products=products,
            product_count=len(channel.products), next_offset=stop if stop < len(channel.products) else None))
    scope = portfolio.portfolio_coverage.members
    summary = f"所选范围有 {scope} 款授权本品。单款及分组贡献按各渠道的两期可比机型核算。"
    data = PortfolioData(scope=portfolio.scope, version=portfolio.version, method_version=portfolio.method_version,
                         market_edition=portfolio.market_edition, band_basis=portfolio.band_basis,
                         price_period=portfolio.price_period, weekly_edition=portfolio.weekly_edition,
                         selection=portfolio.selection,
                         windows=portfolio.windows, summary=summary, category_coverage=portfolio.category_coverage,
                         market_coverage=portfolio.market_coverage, portfolio_coverage=portfolio.portfolio_coverage,
                         members=tuple(m for m in portfolio.members if m.sku in shown), channels=channels)
    writer = Writer()
    ref = writer.add("组合范围",
                     f"{scope} 款本品来自同一授权名单。所选市场共 {portfolio.market_coverage.members} 款，"
                     f"系列登记 {sum(bool(m.series) for m in portfolio.members)} 款，"
                     f"有可读登记上线周 {sum(bool(m.registered_online_week) for m in portfolio.members)} 款。",
                     "/portfolio_coverage", "MR-04 市场成员与授权身份", "coverage")
    for i, channel in enumerate(channels):
        path = f"/channels/{i}"
        current, previous = channel.own.current, channel.own.previous
        text = (f"本期观察销量 {_format(current.units)} 台、销额 {_format(current.revenue)} 元，"
                f"对比期 {_format(previous.units)} 台、{_format(previous.revenue)} 元。"
                f"两期周记录分别为 {current.observed_cells}/{current.expected_cells}、"
                f"{previous.observed_cells}/{previous.expected_cells}。")
        writer.add(f"{channel.channel}观察量额", text, path + "/own", "MR-04 同渠道授权本品的观察周表")
        if channel.matched_change:
            d = channel.matched_change
            first = next((row for row in channel.products if row.matched_change), None)
            writer.add(f"{channel.channel}可比变化",
                       f"两期均完整的 {channel.own.growth.matched_skus} 款合计变化 "
                       f"{d.units_delta:+,.2f} 台、{d.revenue_delta:+,.2f} 元。"
                       "分组与单款均按这组机型核对净变化。",
                       path + "/matched_change", "同渠道、同成员、等长窗口")
            if first:
                model = next(m.model for m in data.members if m.sku == first.sku)
                writer.add(f"{channel.channel}当页首款",
                           f"{model} 可比销量变化 {first.matched_change.units_delta:+,.2f} 台，"
                           f"销额变化 {first.matched_change.revenue_delta:+,.2f} 元。",
                           f"{path}/products/{channel.products.index(first)}", "同渠道单款周成交")
        else:
            writer.gaps.append(f"{channel.channel}缺少两期均完整的本品，贡献留空。")
    if not scope:
        writer.gaps.append("所选市场范围无本品，贡献留空。")
    writer.gaps.append("首次有量指已发布周表内首次观测到正销量。实际上市、退市、入池时间分别核证。")
    writer.gaps.append("同期变化需对照市场、渠道覆盖、库存及权益，暂不能判定款间替代。")
    questions = (
        answer("组合净变化怎样对账？", "同一渠道两期都报齐的机型组成可比子集。单款和各分组的净变化分别对账，"
               "不同分组维度用于解释同一组变化。", ref),
        answer("怎样区别新老款？", "分别看已登记上线周、发布窗内首次有量及两期都有量。"
               "缺少退市或入池历史时保留未知。", ref),
        answer("老款下滑能说明被新品替代吗？", "先找同一渠道中两种变化同时或反向出现的样例，"
               "再核对大盘、覆盖、权益和库存。同步变化只能提示后续核查。", ref),
    )
    now, prior = "、".join(data.windows.current), "、".join(data.windows.previous) or "未覆盖"
    return PortfolioReport(**data.model_dump(), **writer.finish(
        data, f"{portfolio.scope.category_code} 产品组合增减贡献", f"本期 {now}，对比期 {prior}，成交渠道分别统计。",
        "从可比净变化定位主要增减款，再对照分组、市场及数据覆盖。", questions, query))
