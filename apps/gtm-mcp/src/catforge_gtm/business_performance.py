"""BA-05 measures reported transactions and monitored offers on their own clocks."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from itertools import pairwise
from typing import Literal

from .brief import Options, Presentation, Writer, answer
from .catalog import OfferDetail, Product, ProductScope, Record, Selector, Text, require
from .release import Snapshot
from .retail import Point, Series, WeeklyEdition, mean, monday, series


class Period(Record):
    first_week: Text
    last_week: Text
    expected_weeks: int
    reported_volume_weeks: int
    reported_revenue_weeks: int
    units: Decimal | None
    revenue: Decimal | None
    average_cny: Decimal | None
    evidence_ids: tuple[Text, ...]


class WindowChange(Record):
    previous: Period
    current: Period
    units_growth_pct: Decimal | None
    revenue_growth_pct: Decimal | None
    average_change_cny: Decimal | None


class ChannelTrend(Record):
    recent: WindowChange
    long_term: WindowChange
    latest: WindowChange
    latest_units_weight_pct: Decimal | None
    lowest_week: Point | None


class OfferRun(Record):
    start: date
    end: date
    observed_days: int


class ListingPrices(Record):
    platform: Text
    shop: str | None
    goods_id: str | None
    platform_sku: Text
    feed: Literal["market_order", "checker"]
    shop_role: Literal["channel", "unknown"]
    observations: tuple[OfferDetail, ...]
    observed_days: int
    unobserved_days_in_span: int
    conflicting_days: tuple[date, ...]
    low_cny: Decimal | None
    low_runs: tuple[OfferRun, ...]


class BusinessPerformance(Record):
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None
    identity: Product
    role: Literal["own", "competitor"]
    in_pool: bool | None
    channels: tuple[Text, ...]
    retail: Series
    total_basis: Literal["single_channel", "unverified_channel_additivity", "no_channel"]
    total_trend: ChannelTrend | None
    channel_trends: dict[Text, ChannelTrend]
    offers: tuple[ListingPrices, ...]
    excluded_quote_count: int
    share: None = None
    share_gap: Literal["requires_mr05_denominator"] = "requires_mr05_denominator"


class BusinessData(Record):
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition | None
    source: Literal["sample", "published"]
    status: Literal["partial", "unavailable"]
    summary: Text
    business_performance: BusinessPerformance


class BusinessReport(BusinessData, Presentation):
    pass


def _week(day):
    year, week, _ = day.isocalendar()
    return f"{year % 100:02d}W{week:02d}"


def summarize_period(points: tuple[Point, ...], end: date, weeks: int) -> Period:
    start = end - timedelta(weeks=weeks - 1)
    rows = [p for p in points if start <= monday(p.week) <= end]
    quantity = [p.units for p in rows if p.units is not None]
    amount = [p.revenue for p in rows if p.revenue is not None]
    units = sum(quantity) if len(quantity) == weeks else None
    revenue = sum(amount) if len(amount) == weeks else None
    return Period(first_week=_week(start), last_week=_week(end), expected_weeks=weeks,
                  reported_volume_weeks=len(quantity), reported_revenue_weeks=len(amount),
                  units=units, revenue=revenue, average_cny=mean(units, revenue),
                  evidence_ids=tuple(ref for p in rows for ref in p.evidence_ids))


def _growth(previous, current):
    if previous is None or previous <= 0 or current is None:
        return None
    return ((current - previous) * 100 / previous).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _change(points, end, weeks):
    current = summarize_period(points, end, weeks)
    previous = summarize_period(points, end - timedelta(weeks=weeks), weeks)
    price_change = None
    if previous.average_cny is not None and current.average_cny is not None:
        price_change = current.average_cny - previous.average_cny
    return WindowChange(previous=previous, current=current,
                        units_growth_pct=_growth(previous.units, current.units),
                        revenue_growth_pct=_growth(previous.revenue, current.revenue), average_change_cny=price_change)


def _trend(points, end):
    priced = [p for p in points if p.average_cny is not None]
    recent, latest = _change(points, end, 4), _change(points, end, 1)
    weight = (latest.current.units * 100 / recent.current.units
              if recent.current.units and latest.current.units is not None else None)
    return ChannelTrend(recent=recent, long_term=_change(points, end, 13), latest=latest,
                        latest_units_weight_pct=weight,
                        lowest_week=min(priced, key=lambda p: p.average_cny, default=None))


def _runs(days):
    if not days:
        return ()
    start = days[0]
    runs = []
    for current, following in pairwise(days):
        if following - current > timedelta(days=1):
            runs.append(OfferRun(start=start, end=current, observed_days=(current - start).days + 1))
            start = following
    return (*runs, OfferRun(start=start, end=days[-1], observed_days=(days[-1] - start).days + 1))


def _listing(feed, rows):
    first = rows[0]
    prices = defaultdict(set)
    for r in rows:
        prices[r.day, r.hour or r.collected_at.isoformat()].add(r.low_hand_price_cny)
    conflicts = {day for (day, _), values in prices.items() if len(values) > 1}
    daily = {}
    for (day, _), values in prices.items():
        if day not in conflicts:
            price = min(values)
            daily[day] = min(price, daily.get(day, price))
    low = min(daily.values(), default=None)
    days = {r.day for r in rows}
    # The frozen facts do not include the operator registry needed to call a JD flagship official.
    shop_role = "unknown"
    if feed == "market_order" and first.shop:
        if first.platform != "京东商城" or "自营" in first.shop or "旗舰店" not in first.shop:
            shop_role = "channel"
    return ListingPrices(platform=first.platform, shop=first.shop, goods_id=first.goods_id,
                         platform_sku=first.platform_sku, feed=feed, shop_role=shop_role,
                         observations=rows, observed_days=len(days),
                         unobserved_days_in_span=(max(days) - min(days)).days + 1 - len(days),
                         conflicting_days=sorted(conflicts), low_cny=low,
                         low_runs=_runs(sorted(d for d, p in daily.items() if p == low)))


def _offers(catalog, sku):
    groups = defaultdict(list)
    excluded = 0
    for feed, source in (("market_order", catalog.market_order_offers), ("checker", catalog.offers)):
        for raw in source.get(sku, ()):
            row = OfferDetail.model_validate(raw.model_dump())
            if row.low_hand_price_cny == 99999:
                excluded += 1
                continue
            # Separate listings and recorded benefit/availability conditions. An unidentified
            # shop cannot link observations across rows.
            identity = (row.platform, row.shop or row.evidence_id, row.platform_sku, row.goods_id or "",
                        row.goods_promotion, row.shop_discounts, row.plat_discounts, row.is_in_stock, row.link_on_off)
            groups[feed, identity].append(row)
    result = [_listing(feed, sorted(rows, key=lambda r: (r.day, r.collected_at.isoformat(), r.evidence_id)))
              for (feed, _), rows in groups.items()]
    result.sort(key=lambda g: (g.low_cny is None, g.low_cny or 0, g.feed, g.platform, g.shop or "",
                               g.platform_sku, g.observations[0].evidence_id))
    return tuple(result), excluded


def read_business_performance(snapshot: Snapshot, selector: Selector, *, channel: str | None = None,
                              version: str | None = None) -> BusinessPerformance:
    snapshot.check_current()
    catalog = snapshot.catalog
    require(catalog.grant.evidence, "未授权成交和报价资料")
    require(version is None or version == snapshot.version, "发布版本已切换")
    sku = catalog.resolve_sku(selector)
    identity = catalog.view(sku).model_copy(update={"facts": ()})
    channels = (channel,) if channel else tuple(sorted({r.channel for rows in catalog.retail.values() for r in rows}))
    # MR-04 provides separate channel observation ledgers. The release does not
    # establish whether channels overlap, so calculate only within one channel.
    single_channel = len(channels) == 1
    retail = series(snapshot, sku, channel, include_totals=single_channel)
    edition = snapshot.weekly_edition
    end = monday(edition.weeks[-1]) if edition else max(
        (monday(r.week) for rows in catalog.retail.values() for r in rows), default=None)
    offers, excluded = _offers(catalog, sku)
    result = BusinessPerformance(
        version=snapshot.version, scope=snapshot.scope, weekly_edition=edition, identity=identity,
        role=selector.role, in_pool=catalog.in_pool.get(sku), channels=channels, retail=retail,
        total_basis="single_channel" if single_channel else "unverified_channel_additivity" if channels else "no_channel",
        total_trend=_trend(retail.totals, end) if end and single_channel else None,
        channel_trends={c: _trend(retail.channels.get(c, ()), end) for c in channels} if end else {},
        offers=offers, excluded_quote_count=excluded)
    snapshot.check_current()
    return result


def _period_text(label, change):
    current, previous = change.current, change.previous
    detail = (f"{label} {current.first_week} 至 {current.last_week}，对比 {previous.first_week} 至 "
              f"{previous.last_week}。")
    for name, unit, field, comparison in (
        ("销量", "台", "units", change.units_growth_pct),
        ("销额", "元", "revenue", change.revenue_growth_pct),
        ("成交均价", "元/台", "average_cny", change.average_change_cny),
    ):
        value = getattr(current, field)
        detail += f"{name}缺完整记录。" if value is None else f"{name} {value:,.2f} {unit}。"
        if comparison is not None:
            delta_unit = "%" if field != "average_cny" else " 元/台"
            detail += f"较前段 {comparison:+,.2f}{delta_unit}。"
    return detail


def business_report(snapshot: Snapshot, selector: Selector, query: Options, *, channel: str | None,
                    version: str | None) -> BusinessReport:
    result = read_business_performance(snapshot, selector, channel=channel, version=version)
    w = Writer()
    channels = "、".join(result.channels) or "未提供"
    share_gap = "市场份额待 MR-05 提供同周、同渠道和同细分范围的分母。"
    w.gaps.append(share_gap)
    if result.total_basis == "unverified_channel_additivity":
        w.gaps.append("成交渠道的可加性未核，量额、成交均价及变化均按各渠道分别报告。")
    if result.retail.observations:
        for channel, t in result.channel_trends.items():
            detail = _period_text(f"{channel}近四周", t.recent) + _period_text("近十三周", t.long_term)
            detail += _period_text("最新周", t.latest)
            if t.latest_units_weight_pct is not None:
                detail += f"最新周占近四周销量 {t.latest_units_weight_pct:.2f}%。"
            if t.lowest_week:
                low = t.lowest_week
                detail += f"发布窗内最低周成交均价见 {low.week}，{low.average_cny:,.2f} 元/台。"
            pointer = channel.replace("~", "~0").replace("/", "~1")
            w.add(channel, detail, f"/business_performance/channel_trends/{pointer}", "已发布渠道周表")
        if any(t.recent.current.units is None or t.recent.previous.units is None
               for t in result.channel_trends.values()):
            w.gaps.append("近期对照有渠道或周次缺报。覆盖周数随各窗口返回，缺报保留未知。")
    else:
        w.gaps.append("所选范围没有本款周成交，销量未知。")
    best = next((g for g in result.offers if g.low_cny is not None), None)
    if best:
        longest = max(best.low_runs, key=lambda r: r.observed_days)
        first_quote = min(r.day for g in result.offers for r in g.observations)
        last_quote = max(r.day for g in result.offers for r in g.observations)
        detail = (f"在授权采价中，最低监测到手报价见 {best.platform}「{best.shop or '店铺未知'}」，"
                  f"{best.low_cny:,.2f} 元。该链接与记录条件下最长连续 {longest.observed_days} 个采样日命中，"
                  f"从 {longest.start} 至 {longest.end}。全程价格、可购状态与实际成交需另核。")
        w.add("店铺报价", detail, "/business_performance/offers/0", "匹配的日价记录", "conditional")
        w.gaps.append(f"本款有效报价观测最早为 {first_quote}，最晚为 {last_quote}，其间可能缺采。")
        w.gaps.append("官方店铺须用经营方凭证核实。报价明细保留已记录权益、库存及上下架字段，空值为未知。")
    else:
        w.gaps.append("所选机型没有可判定的店铺到手价观测。")
    conflicts = sum(len(g.conflicting_days) for g in result.offers)
    if conflicts:
        w.gaps.append(f"有 {conflicts} 个链接条件日出现同一采样时点多价。已保留证据，冲突日不参与低价计算。")
    summary = w.findings[0].detail if w.findings else "当前授权范围内没有可用的成交或报价观测。"
    data = BusinessData(version=result.version, scope=result.scope, weekly_edition=result.weekly_edition,
                        summary=summary, source="sample" if snapshot.sample else "published",
                        status="partial" if w.findings else "unavailable", business_performance=result)
    questions = []
    if w.findings:
        ref = w.findings[0].evidence_refs[0]
        quote_ref = w.findings[-1].evidence_refs[0] if best else ref
        questions = [
            answer("缺报周怎么处理？", "同一观察窗内需每周、每个所选渠道都有记录才能计算总量。"
                   "基期为零或缺报时不算增幅。", ref),
            answer("哪家店观察到低价？", w.findings[-1].detail if best else "没有可判定的店铺到手价观测。", quote_ref),
            answer("市场份额需要什么依据？", share_gap, ref),
        ]
    return BusinessReport(**data.model_dump(), **w.finish(
        data, result.identity.model + " 单品经营表现", f"{result.scope.category_code} · 成交渠道 {channels}",
        "先查可比周和渠道，再回查低价链接的采样时点、权益和可购条件。", questions, query))
