"""Page BA-01 product contributions and retain the full comparison and group totals."""

from decimal import Decimal, localcontext

from .brand_performance import BrandPerformance, BrandPerformanceChannel
from .brief import Presentation, Writer, answer
from .catalog import Text
from .categories import RoutingError


class BrandPerformanceChannelPage(BrandPerformanceChannel):
    product_count: int
    next_offset: int | None


class BrandPerformancePage(BrandPerformance):
    channels: tuple[BrandPerformanceChannelPage, ...]
    offset: int
    limit: int
    limitations: tuple[Text, ...]
    summary: Text


class BrandPerformanceReport(BrandPerformancePage, Presentation):
    pass


def _text(value, suffix="", *, signed=False):
    if value is None:
        return "待核"
    if abs(value) < Decimal("0.005") and value:
        return ("+" if value > 0 else "−") + "不足0.01" + suffix
    return (f"{value:+,.2f}" if signed and value else f"{value or 0:,.2f}") + suffix


def _delta(value, unit="元"):
    return _text(value, unit, signed=True)


def _rounds(total, *terms):
    with localcontext() as context:
        context.prec = 64
        return abs(round(total, 2) - sum(round(x, 2) for x in terms)) <= Decimal(".01")


def _priority(c):
    if not c.matched.brand_skus:
        return "缺齐报品牌款，先查报送，不判增长。"
    if any(d.opposite_share or d.opposite_amount for d in c.drivers):
        return "观察和同款反向，先核报送名单。"
    d = c.drivers[1]
    if not d.reconciled:
        return "销售额市场分母不足，先核覆盖。"
    if d.net < 0 and d.share_effect < 0:
        return "额与份额同降，先核主要降额款。"
    if d.net < 0 and d.share_effect > 0:
        return "缩额但份额回升，先核市场与对冲款。"
    if not d.net and d.offsetting:
        return "销额持平，大盘与份额抵消。"
    return "再核同款组合和市场覆盖。"


def _driver(d, full=True):
    title, unit = ("销量", "台") if d.metric == "units" else ("销额", "元")
    text = title + _delta(d.net, unit)
    if not d.reconciled:
        return text + "，同款或市场正分母不足，未分解。"
    if not _rounds(d.net, d.market_effect, d.share_effect):
        return text + "，显示精度不足，分项留待核对。"
    if full:
        text += (f"，大盘{_text(d.market_before, unit)}→{_text(d.market_after, unit)}，"
                 f"按前期份额本期应为{_text(d.expected_at_old_share, unit)}")
    text += f"，大盘项{_delta(d.market_effect, unit)}、份额项{_delta(d.share_effect, unit)}"
    if d.market_effect or d.share_effect:
        text += "，" + {"market": "大盘项较大", "share": "份额项较大", "tie": "两项等大"}[d.larger]
        if d.offsetting:
            text += "，方向相反" if d.net else "，完全对冲"
    return text + "。"


def _summary(data):
    selection = data.market_name or data.scope.category_code
    now, past = data.windows.current, data.windows.previous
    label = f"{data.brand_name} · {selection}，本期{now[0]}至{now[-1]}，"
    label += f"对比{past[0]}至{past[-1]}。" if past else "缺前期完整周窗。"
    for c in data.channels:
        label += f"{c.channel}同款{c.matched.brand_skus}/{data.brand_members}款。"
        if c.matched.brand_skus:
            label += _driver(c.drivers[1], False)
            if c.drivers[0].net * c.drivers[1].net < 0:
                label += "量额反向。"
            if c.mix.status == "complete":
                label += f"另看均价，结构项{_delta(c.mix.mix_effect, '元/台')}。"
            else:
                label += "缺有效单款价格，结构项待核。"
        label += _priority(c)
    return label


def _observation(c):
    def point(row, metric):
        if row is None or row.brand is None or getattr(row.brand, metric) is None:
            return "缺报"
        amount, pct = getattr(row.brand, metric), getattr(row.brand, metric + "_share_pct")
        rank, count = getattr(row, metric + "_rank"), getattr(row, "brands_with_" + metric)
        return f"{_text(amount, '台' if metric == 'units' else '元')}（{_text(pct, '%')}，第{rank}/{count}）"

    a, b = c.previous_position, c.current_position
    observed = c.observed
    text = (f"品牌有行{observed.previous.observed_skus}→{observed.current.observed_skus}款，"
            f"市场有行{c.market.previous.observed_skus}→{c.market.current.observed_skus}款。"
            f"销额{point(a, 'revenue')}→{point(b, 'revenue')}，销量{point(a, 'units')}→{point(b, 'units')}。"
            "名次限各期有值的具名品牌。")
    if a:
        _, now, past, incomplete, absent = c.reporting
        text += (f"仅本期有行{len(now.skus)}款、仅前期{len(past.skus)}款，"
                 f"两期不全{len(incomplete.skus)}款、均无行{len(absent.skus)}款。")
    for driver in c.drivers:
        metric = "销量" if driver.metric == "units" else "销额"
        if driver.opposite_amount:
            text += metric + "观察与同款反向。"
        if driver.opposite_share:
            text += metric + "份额观察与同款反向。"
    return text


def _matched(c):
    m = c.matched
    text = f"同渠道两期逐周量额齐报，品牌{m.brand_skus}款，市场{m.market_skus}款。"
    if not m.brand_skus:
        return text + "仅列观察，增长和份额变化待核。"
    a, b = m.previous, m.current
    for d, metric, unit, key, gap in (
        (c.drivers[1], "销额", "元", "revenue_share_pct", m.revenue_share_delta_pp),
        (c.drivers[0], "销量", "台", "volume_share_pct", m.volume_share_delta_pp),
    ):
        growth = getattr(m, d.metric + "_growth_pct")
        rate = "零基期，增速未知" if not d.brand_before else "增速" + _delta(growth, "%")
        text += (f"{metric}{_text(d.brand_before, unit)}→{_text(d.brand_after, unit)}，{rate}，"
                 f"份额{_text(getattr(a, key), '%')}→{_text(getattr(b, key), '%')}，{_delta(gap, '个百分点')}。")
    return text + (f"加权成交均价{_text(a.average_cny)}→{_text(b.average_cny)}元/台，"
                   f"变动{_delta(m.average_delta_cny, '元/台')}。")


def _direction(d):
    unit = "元" if d.metric == "revenue" else "台"
    name = ("增" if d.direction == "up" else "减") + ("额" if d.metric == "revenue" else "量")
    if not d.participants:
        return f"无{name}款。"
    first = d.leaders[0]
    tied = f"并列首位共{first.tie_count}款，" if first.tie_count > 1 else ""
    return (f"{name}合计{_text(d.gross, unit)}，{tied}首位{first.model} {_delta(first.delta, unit)}，"
            f"占同向{_text(first.direction_share_pct, '%')}。")


def _groups(name, groups):
    known = [(key, delta) for key, delta in groups if delta is not None]
    text = []
    for sign, label in ((1, "增额最多"), (-1, "降额最多")):
        cases = [(key, change.revenue_delta) for key, change in known if change.revenue_delta * sign > 0]
        if cases:
            peak = max(cases, key=lambda item: item[1] * sign)[1]
            keys = [key for key, amount in cases if amount == peak]
            tie = f"等{len(keys)}组并列" if len(keys) > 1 else ""
            text.append(label + keys[0] + tie + _delta(peak))
    if not text:
        return name + "净额持平。"
    return name + "、".join(text) + "。"


def _products(c):
    if not c.matched.brand_skus:
        return "缺可比款，不能排增减名次。"
    down, up, loss, gain = c.contributions
    return ("".join(_direction(d) for d in (gain, loss, up, down))
            + _groups("基础市场", [(g.market or "未归市场", g.change) for g in c.base_markets])
            + _groups("系列", [(g.label, g.matched_change) for g in c.series]))


def _mix(c):
    m = c.mix
    if m.status == "no_matched":
        return "没有可比品牌款，结构和同款价格贡献未知。"
    weights = [p for p in m.products if p.previous_weight is not None and p.current_weight is not None]
    detail = ""
    if weights:
        p = max(weights, key=lambda r: abs(r.current_weight - r.previous_weight))
        if p.previous_weight != p.current_weight:
            detail = (f"{p.model}销量占比{_text(p.previous_weight * 100, '%')}→"
                      f"{_text(p.current_weight * 100, '%')}。")
    if m.status == "missing_price":
        return f"{len(m.unavailable_skus)}款至少一期销量或销额非正，保留销量权重，不推算完整组合的均价结构。" + detail
    if not (_rounds(m.average_delta, m.mix_effect, m.price_effect) and
            _rounds(m.revenue_delta, m.volume_revenue, m.mix_revenue, m.price_revenue)):
        return "分项尾差超过显示精度，请核对未舍入的结构明细。"
    text = (f"均价变动{_delta(m.average_delta, '元/台')}，销量结构项{_delta(m.mix_effect, '元/台')}、"
            f"同款成交价项{_delta(m.price_effect, '元/台')}。")
    if m.mix_effect * m.price_effect < 0:
        text += "两项相互抵消。"
    return text + detail + (f"另一种销额拆分为销量项{_delta(m.volume_revenue)}、结构项{_delta(m.mix_revenue)}、"
                   f"成交价项{_delta(m.price_revenue)}。成交价用本期销量权重。")


def _findings(writer, c, i):
    base = f"/channels/{i}/"
    refs = []

    def add(title, detail, *paths):
        ref = writer.add(c.channel + title, detail, base + paths[0], "同渠道同周品牌与市场", "conditional")
        ids = (ref,) + tuple(writer.cite(c.channel + title + "依据", base + p, "同期原始对照") for p in paths[1:])
        writer.findings[-1] = writer.findings[-1].model_copy(update={"evidence_refs": ids})
        refs.append(ids)

    add("同款表现", _matched(c), "matched", "observed/growth", "market/growth")
    add("大盘与份额", _driver(c.drivers[1]) + _driver(c.drivers[0]), "drivers/1", "drivers/0")
    add("结构与成交价", _mix(c), "mix")
    add("增减贡献", _products(c), "contributions", "mix/products", "series", "base_markets")
    previous = ("previous_position",) if c.previous_position else ()
    add("观察与覆盖", _observation(c), "current_position", *previous, "observed", "market", "reporting")
    return refs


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
            **{**dict(c), "products": products}, product_count=len(c.products),
            next_offset=stop if stop < len(c.products) else None))
    writer = Writer()
    writer.gaps.extend(("按当版授权事实主品牌全名单核算。仅当本品名单一致时才与本品组合直接对账。"
                       "各渠道分开，缺跨品类与跨渠道可加证据。", "两种分解、市场、系列和单款各自解释同一净变化，不能相加。"
                       "四舍五入可能差0.01。成交均价不能证明官方调价或变动原因。"))
    if any("系列未知" == group.label for c in channels for group in c.series):
        writer.gaps.append("缺明确系列登记的机型保留在系列未知组。")
    if not data.brand_members:
        writer.gaps.append("该品牌在所选市场无授权成员，不能视作成交为零。")
    page = BrandPerformancePage(**{**dict(data), "channels": channels,
                                    "members": tuple(m for m in data.members if m.sku in shown)},
                                summary=_summary(data), limitations=writer.gaps, offset=query.offset, limit=query.limit)
    refs = [_findings(writer, c, i) for i, c in enumerate(channels)]
    coverage = (f"{data.brand_name}在授权市场{data.market_members}款中有{data.brand_members}款，"
                f"其中{data.brand_own_members}款属于本品。")
    main = writer.add("品牌范围", coverage, "/brand_members", "事实品牌与授权身份", "coverage")
    extra = tuple(writer.cite(coverage, "/" + name, "事实品牌与授权身份")
                  for name in ("brand_name", "market_members", "brand_own_members"))
    writer.findings[-1] = writer.findings[-1].model_copy(update={"evidence_refs": (main,) + extra})
    questions = []
    for j, title in ((1, "按前期份额，本期应有多少？"), (3, "哪款拖累、哪款对冲？"), (2, "均价变化来自结构吗？")):
        i = next((k for k, c in enumerate(channels) if c.matched.brand_skus), 0)
        c = channels[i]
        questions.append(answer(c.channel + title, writer.findings[i * 5 + j].detail, *refs[i][j]))
    now = "、".join(page.windows.current)
    prev = "、".join(page.windows.previous) or "未覆盖"
    context = (f"{coverage}本期 {now}，对比期 {prev}。各渠道贡献先按完整名单核对，"
               f"本页从第{query.offset + 1}款起，最多{query.limit}款。")
    return BrandPerformanceReport(**dict(page), **writer.finish(
        page, f"{data.brand_name}品牌经营表现与增长来源", context,
        "先核报送与份额方向，再看主力与对冲款，下一完整等长窗口复核。", tuple(questions), query))
