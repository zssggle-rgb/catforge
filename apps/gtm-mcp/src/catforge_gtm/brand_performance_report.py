"""Page BA-01 product contributions and retain the full comparison and group totals."""

from .brand_performance import BrandPerformance, BrandPerformanceChannel
from .brief import Presentation, Writer, answer
from .catalog import Text
from .categories import RoutingError


class BrandPerformanceChannelPage(BrandPerformanceChannel):
    product_count: int
    next_offset: int | None


class BrandPerformancePage(BrandPerformance):
    channels: tuple[BrandPerformanceChannelPage, ...]
    summary: Text


class BrandPerformanceReport(BrandPerformancePage, Presentation):
    pass


def _text(value, suffix=""):
    return f"{value:,.2f}{suffix}" if value is not None else "未知"


def brand_performance_report(data: BrandPerformance, query) -> BrandPerformanceReport:
    stop = query.offset + query.limit
    channels = []
    shown = set()
    for c in data.channels:
        if query.offset and query.offset >= len(c.products):
            raise RoutingError("该页超出品牌机型范围。")
        products = c.products[query.offset:stop]
        shown.update(r.sku for r in products)
        channels.append(BrandPerformanceChannelPage(
            **c.model_dump(exclude={"products"}), products=products, product_count=len(c.products),
            next_offset=stop if stop < len(c.products) else None))
    where = data.market_name or data.scope.category_code
    summary = (f"{data.brand_name}在{where}的授权观察范围内有 {data.brand_members} 款，"
               f"其中 {data.brand_own_members} 款属授权本品。")
    page = BrandPerformancePage(**data.model_dump(exclude={"channels", "members"}), summary=summary, channels=channels,
                                members=tuple(m for m in data.members if m.sku in shown))
    writer = Writer()
    ref = writer.add("品牌范围", f"{summary}所选市场共 {page.market_members} 款。", "/brand_members",
                     "事实主品牌及授权范围", "coverage")
    models = {r.sku: r.model for r in page.members}
    for i, c in enumerate(page.channels):
        base = f"/channels/{i}"
        pos = c.current_position
        if pos.brand and (pos.brand.revenue is not None or pos.brand.units is not None):
            rank = f"有观察销额的品牌中位列第 {pos.revenue_rank}。" if pos.revenue_rank is not None else ""
            writer.add(f"{c.channel}本期观察",
                       f"观察销额 {_text(pos.brand.revenue, ' 元')}，"
                       f"观察销额份额 {_text(pos.brand.revenue_share_pct, '%')}。{rank}"
                       f"观察销量 {_text(pos.brand.units, ' 台')}，"
                       f"观察销量份额 {_text(pos.brand.units_share_pct, '%')}。",
                       base + "/current_position", "MR-01 分渠道观察份额")
        m = c.matched
        if not m.brand_skus:
            writer.gaps.append(f"{c.channel}缺少两期量额齐备的该品牌机型，可比增长留空。")
            continue
        writer.add(f"{c.channel}同成员变化",
                   f"品牌 {m.brand_skus} 款、市场 {m.market_skus} 款可比。"
                   f"销量增长 {_text(m.units_growth_pct, '%')}，销额增长 {_text(m.revenue_growth_pct, '%')}，"
                   f"成交均价变化 {_text(m.average_delta_cny, ' 元/台')}，"
                   f"销额份额变化 {_text(m.revenue_share_delta_pp, ' 个百分点')}。",
                   base + "/matched", "BA-04 与 MR-04 同成员分渠道对照", "conditional")
        if c.products and c.products[0].matched_change:
            first = c.products[0]
            writer.add(f"{c.channel}当页首款",
                       f"{models[first.sku]} 销额增减 {first.matched_change.revenue_delta:+,.2f} 元。"
                       "更多单款和系列、基础市场见贡献表。",
                       base + "/products/0", "BA-04 单款贡献")
    writer.gaps.extend(("各渠道分别报告。缺少可加性证据时整体渠道贡献留空。",
                        "品类贡献限于当前品类范围，事实品牌与授权本品身份分别留档。"))
    questions = (
        answer("品牌份额如何保持可比？", "按同品类、同窗口、同渠道的市场分母对齐两期齐报机型，"
               "同时单列各期观察份额及排名。", ref),
        answer("哪些因素贡献了增长或下滑？", "先核同渠道增长，再按基础市场、系列、型号分别对账。"
               "这些维度解释同一笔变化。缺期或基期为零时保留增长率未知。", ref),
        answer("品牌是否与授权本品名单一致？", "报告按事实主品牌核算。另列其中属授权本品的机型数，保留各自范围。", ref),
    )
    now = "、".join(page.windows.current)
    prev = "、".join(page.windows.previous) or "未覆盖"
    return BrandPerformanceReport(**page.model_dump(), **writer.finish(
        page, f"{data.brand_name}品牌经营表现与增长来源", f"本期 {now}，对比期 {prev}。",
        "按渠道比较可比量额和份额，再定位增减贡献的产品与市场。", questions, query))
