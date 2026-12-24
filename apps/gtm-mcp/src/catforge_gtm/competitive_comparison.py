"""CR-06 product and transaction comparisons for an explicitly selected pair."""

from decimal import Decimal
from typing import Literal

from .brief import Options, Presentation, Writer, answer
from .business_performance import WindowChange, read_business_performance
from .catalog import ProductScope, Record, Selector, Text
from .comparison import ComparisonData
from .definition import ProductDefinition, read_product_definitions
from .demand import ConsumerDemand, read_consumer_demands
from .market_size import (ChannelSize, MarketSlice, SizingFilter, channel_sizes, composition, market_members,
                          read_market_study, sizing_available)
from .release import Snapshot
from .retail import WeeklyEdition


class WindowComparison(Record):
    own: WindowChange
    competitor: WindowChange
    units_difference: Decimal | None
    revenue_difference: Decimal | None
    price_difference_cny: Decimal | None
    units_growth_difference_pp: Decimal | None
    revenue_growth_difference_pp: Decimal | None


class MarketShares(Record):
    market: Text
    members: int
    size: ChannelSize
    own_units_share_pct: Decimal | None
    competitor_units_share_pct: Decimal | None
    own_revenue_share_pct: Decimal | None
    competitor_revenue_share_pct: Decimal | None


class ChannelComparison(Record):
    recent: WindowComparison
    long_term: WindowComparison
    recent_shares: MarketShares | None = None


class PairProduct(Record):
    definition: ProductDefinition
    demand: ConsumerDemand


class CompetitiveComparison(Record):
    question_id: Literal["CR-06"] = "CR-06"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    weekly_edition: WeeklyEdition | None
    summary: Text
    comparison: ComparisonData
    own: PairProduct
    competitor: PairProduct
    channels: dict[str, ChannelComparison]


class CompetitiveReport(CompetitiveComparison, Presentation):
    pass


def _diff(own, other):
    return own - other if own is not None and other is not None else None


def _window(own: WindowChange, peer: WindowChange) -> WindowComparison:
    return WindowComparison(own=own, competitor=peer, units_difference=_diff(own.current.units, peer.current.units),
                            revenue_difference=_diff(own.current.revenue, peer.current.revenue),
                            price_difference_cny=_diff(own.current.average_cny, peer.current.average_cny),
                            units_growth_difference_pp=_diff(own.units_growth_pct, peer.units_growth_pct),
                            revenue_growth_difference_pp=_diff(own.revenue_growth_pct, peer.revenue_growth_pct))


def _shares(snapshot, own, peer):
    if not sizing_available(snapshot):
        return {}
    try:
        study = read_market_study(snapshot, SizingFilter(weeks=4))
    except ValueError as exc:
        if str(exc) != "周表未覆盖指定完整窗口":
            raise
        return {}
    market_by_sku = {m.sku: m.market for m in study.market_map.members}
    market = market_by_sku.get(own)
    if not market or market != market_by_sku.get(peer):
        return {}
    members = market_members(study, MarketSlice(market=market))
    result = {}
    for size in channel_sizes(study, members):
        rows = {r.key: r for r in composition(study, members, size, "sku") if r.key in (own, peer)}
        channels = (rows[own], rows[peer])
        both_units = all(r.units_share_pct is not None for r in channels)
        both_revenue = all(r.revenue_share_pct is not None for r in channels)
        result[size.channel] = MarketShares(
            market=market, members=len(members), size=size,
            own_units_share_pct=rows[own].units_share_pct if both_units else None,
            competitor_units_share_pct=rows[peer].units_share_pct if both_units else None,
            own_revenue_share_pct=rows[own].revenue_share_pct if both_revenue else None,
            competitor_revenue_share_pct=rows[peer].revenue_share_pct if both_revenue else None)
    return result


def read_competitive_comparison(snapshot: Snapshot, pair: ComparisonData, *, channel: str | None = None
                                ) -> CompetitiveComparison:
    own_sku, other_sku = pair.left.identity.sku, pair.right.identity.sku
    own = Selector(role="own", value=own_sku)
    other = Selector(role="competitor", value=other_sku)
    definitions = read_product_definitions(snapshot, [own, other], version=pair.version)
    demands = read_consumer_demands(snapshot, [own, other], version=pair.version)
    a = read_business_performance(snapshot, own, channel=channel, version=pair.version)
    b = read_business_performance(snapshot, other, channel=channel, version=pair.version)
    shares = _shares(snapshot, own_sku, other_sku)
    channels = {}
    for label, first in a.channel_trends.items():
        second = b.channel_trends[label]
        recent = _window(first.recent, second.recent)
        share = shares.get(label)
        if share:
            if recent.units_difference is None:
                share = share.model_copy(update={"own_units_share_pct": None, "competitor_units_share_pct": None})
            if recent.revenue_difference is None:
                share = share.model_copy(update={"own_revenue_share_pct": None, "competitor_revenue_share_pct": None})
        channels[label] = ChannelComparison(recent=recent, long_term=_window(first.long_term, second.long_term),
                                            recent_shares=share)
    shared = sum(r.basis == "shared_axis" for r in pair.rows)
    summary = (f"两款有 {shared} 组可按共同关注点逐题核对，"
               f"{sum(c.recent.revenue_difference is not None for c in channels.values())} 个渠道有近四周可比销额。")
    snapshot.check_current()
    return CompetitiveComparison(scope=pair.scope, version=pair.version, weekly_edition=snapshot.weekly_edition,
                                 summary=summary, comparison=pair,
                                 own=PairProduct(definition=definitions[own_sku], demand=demands[own_sku]),
                                 competitor=PairProduct(definition=definitions[other_sku], demand=demands[other_sku]),
                                 channels=channels)


def competitive_report(data: CompetitiveComparison, query: Options) -> CompetitiveReport:
    w = Writer()
    for index, row in enumerate(data.comparison.rows):
        if row.basis == "shared_axis":
            w.add("共同关注点", "、".join(row.axes) + "。逐款核对购买问题、必要条件和实际可回查的厂家回应。",
                  f"/comparison/rows/{index}", "T8 关注点与两侧原题", "conditional")
    for label, side in (("我品", "own"), ("竞品", "competitor")):
        product = getattr(data, side)
        found = [group.benefit for group in product.definition.groups if group.section == "core"]
        if found:
            w.add(label + "产品价值", "、".join(found[:3]) + "。", f"/{side}/definition/groups", "PR-05 产品定义")
    for label, channel in data.channels.items():
        r = channel.recent
        pointer = label.replace("~", "~0").replace("/", "~1")
        delta = lambda value, unit: f"{value:+,.2f}{unit}" if value is not None else "未知"
        detail = (f"近四周我品减竞品，销量差 {delta(r.units_difference, ' 台')}，"
                  f"销额差 {delta(r.revenue_difference, ' 元')}，成交均价差 {delta(r.price_difference_cny, ' 元')}，"
                  f"销额增速差 {delta(r.revenue_growth_difference_pp, ' 个百分点')}。")
        w.add(label, detail, f"/channels/{pointer}/recent", "BA-05 同渠道同期成交", "conditional")
        shares = channel.recent_shares
        if shares and shares.own_revenue_share_pct is not None:
            w.add(label + "观察份额", f"同属{shares.market}，所选范围观察销额份额为我品 "
                  f"{shares.own_revenue_share_pct:.2f}%、竞品 {shares.competitor_revenue_share_pct:.2f}%。",
                  f"/channels/{pointer}/recent_shares", "MR-04 同市场、同渠道观察分母", "conditional")
    ref = w.add("比较范围", data.summary, "/summary", "授权双品和正式周记录", "coverage")
    w.gaps.append("未见对侧题目或回应时保留缺失状态。厂家证据可用于初筛，真实体验需顾客证据。")
    questions = (
        answer("怎样看两款是否回答同一个需求？", "对照双方原题、使用条件、选择标准和各自直接回应。"
               "共享关注点只用来找可比较的问题。", ref),
        answer("怎样读价差和量额差？", "按同渠道和同周窗使用已报量额和加权成交均价，差均为我品减竞品。"
               "缺报和零销量的必要字段保留为空。", ref),
        answer("什么情况下可以比较份额？", "两款进入同一已发布基础市场，且同渠道窗口分子和观察分母均可用时，"
               "才能按该范围比较。", ref),
    )
    title = f"{data.comparison.left.identity.model} 与 {data.comparison.right.identity.model} 的双品对照"
    fields = w.finish(data, title, "市场份额限授权范围，近期为四周、长期为十三周，同渠道对照。",
                      "先逐题核对条件及价值回应，再看渠道内可比表现。", questions, query)
    return CompetitiveReport(**data.model_dump(), **fields)
