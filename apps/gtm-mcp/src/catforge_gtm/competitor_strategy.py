"""CR-02: keep observed brand movements distinct from evidence of brand actions."""

from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from .brief import Options, Presentation, Writer, answer
from .business_performance import read_business_performance
from .catalog import Material, ProductScope, Record, Selector, Text, canonical_hash, require
from .competitor_dynamics import CopyChange, QuoteObservation, read_observed_actions
from .competitor_profile import CompetitorProfile
from .market_size import MarketSlice, MarketStudy, SizingFilter, market_members, share, week_windows
from .portfolio import registered_online
from .release import Snapshot
from .retail import WeeklyEdition, mean, monday


class Registration(Record):
    label: Text
    week_start: date
    evidence: tuple[Material, ...]


class ObservedProduct(Record):
    sku: Text
    model: Text
    market: Text | None
    registration_in_window: Registration | None
    quote_changes: tuple[QuoteObservation, ...]
    wording_changes: tuple[CopyChange, ...]


class PeriodMovement(Record):
    weeks: tuple[Text, ...]
    units: Decimal
    revenue: Decimal
    average_cny: Decimal | None
    within_brand_revenue_pct: Decimal | None
    evidence_sha256: Text


class MarketMovement(Record):
    market: Text | None
    skus: tuple[Text, ...]
    periods: tuple[PeriodMovement, ...]
    revenue_mix_shift: Literal["toward", "away", "no_sustained_shift", "unavailable"]


class ChannelMovement(Record):
    channel: Text
    cohort_skus: tuple[Text, ...]
    cohort_exclusions: int
    groups: tuple[MarketMovement, ...]


class StrategyData(Record):
    question_id: Literal["CR-02"] = "CR-02"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    brand: Text
    weekly_edition: WeeklyEdition
    periods: tuple[tuple[Text, ...], ...]
    summary: Text
    profile: CompetitorProfile
    observed_actions: tuple[ObservedProduct, ...]
    channels: tuple[ChannelMovement, ...]
    configuration_history: Literal["unavailable"] = "unavailable"
    strategy_shift: Literal["unverified"] = "unverified"


class StrategyReport(StrategyData, Presentation):
    pass


def _earlier_period(study: MarketStudy):
    previous = study.windows.previous
    if not previous or monday(study.windows.current[0]) - monday(previous[-1]) != timedelta(weeks=1):
        return ()
    return week_windows(study.weekly_edition, SizingFilter(week=previous[-1], weeks=len(previous))).previous


def _move(snapshot, profile, channel, periods):
    cells = {(m.market.sku, row.week): row for m in profile.members
             for row in snapshot.catalog.retail.get(m.market.sku, ()) if row.channel == channel}
    weeks = {week for period in periods for week in period}
    require(weeks, "缺少品牌观察周次")
    matched = {m.market.sku for m in profile.members if all(
        (row := cells.get((m.market.sku, w))) is not None and row.quantity is not None and row.amount is not None
        for w in weeks)}
    totals = tuple(sum(cells[sku, w].amount for sku in matched for w in p) for p in periods)
    groups = []
    markets = {m.market.market for m in profile.members if m.market.sku in matched}
    for market in sorted(markets, key=lambda name: name or ""):
        skus = tuple(sorted(m.market.sku for m in profile.members if m.market.market == market and m.market.sku in matched))
        observed = []
        for p, brand_total in zip(periods, totals, strict=True):
            rows = tuple(cells[sku, w] for sku in skus for w in p)
            units, revenue = sum(r.quantity for r in rows), sum(r.amount for r in rows)
            observed.append(PeriodMovement(weeks=p, units=units, revenue=revenue, average_cny=mean(units, revenue),
                                           within_brand_revenue_pct=share(revenue, brand_total),
                                           evidence_sha256=canonical_hash(sorted(r.evidence_id for r in rows))))
        ratios = [p.within_brand_revenue_pct for p in observed]
        direction = "unavailable"
        if len(ratios) == 3 and all(x is not None for x in ratios):
            direction = "no_sustained_shift"
            if market and all(b > a for a, b in pairwise(ratios)) and ratios[-1] - ratios[0] >= 5:
                direction = "toward"
            if market and all(b < a for a, b in pairwise(ratios)) and ratios[0] - ratios[-1] >= 5:
                direction = "away"
        groups.append(MarketMovement(market=market, skus=skus, periods=observed, revenue_mix_shift=direction))
    return ChannelMovement(channel=channel, cohort_skus=sorted(matched),
                           cohort_exclusions=len(profile.members) - len(matched), groups=groups)


def _observations(snapshot, profile, first, last):
    actions = []
    for m in profile.members:
        if m.role != "competitor":
            continue
        sku = m.market.sku
        label, day, evidence = registered_online(snapshot.catalog.materials.get(sku, ()))
        registered = Registration(label=label, week_start=day, evidence=evidence) if day and first <= day <= last else None
        business = read_business_performance(snapshot, Selector(role="competitor", value=sku), version=profile.version)
        result = read_observed_actions(snapshot, business)
        quotes = tuple(q for q in result.quotes if first <= q.current.day <= last)
        copy = tuple(c for c in result.wording if first <= c.current.period <= last)
        if registered or quotes or copy:
            actions.append(ObservedProduct(sku=sku, model=m.market.model, market=m.market.market,
                                           registration_in_window=registered, quote_changes=quotes, wording_changes=copy))
    return tuple(actions)


def read_competitor_strategy(snapshot: Snapshot, study: MarketStudy, profile: CompetitorProfile) -> StrategyData:
    scope_fields = set(ProductScope.model_fields)
    require(profile.version == study.market_map.version == snapshot.version and profile.windows == study.windows
            and profile.scope.model_dump(include=scope_fields) == study.market_map.scope.model_dump(include=scope_fields)
            and profile.weekly_edition == study.weekly_edition, "品牌画像与周成交的版本、范围或期间不一致")
    eligible = {m.sku: m for m in market_members(study, MarketSlice(market=profile.market)) if m.brand == profile.brand}
    require(eligible == {m.market.sku: m.market for m in profile.members}, "品牌画像与周成交机型不一致")
    earlier = _earlier_period(study)
    periods = tuple(p for p in (earlier, study.windows.previous, study.windows.current) if p)
    channel_names = [row.totals.channel for row in profile.layouts]
    channels = tuple(_move(snapshot, profile, channel, periods) for channel in channel_names)
    actions = _observations(snapshot, profile, monday(periods[0][0]), monday(periods[-1][-1]) + timedelta(days=6))
    changed = sum(m.revenue_mix_shift in ("toward", "away") for c in channels for m in c.groups)
    summary = (f"{profile.brand}的授权画像包含 {len(profile.members)} 款。"
               f"{len(actions)} 款竞品有登记或行情资料变化，{changed} 个市场与渠道组合出现持续观察构成变化。"
               "品牌策略意图待独立证据。")
    snapshot.check_current()
    return StrategyData(scope=profile.scope, version=profile.version, brand=profile.brand, weekly_edition=profile.weekly_edition,
                        periods=periods, summary=summary, profile=profile, observed_actions=actions, channels=channels)


def competitor_strategy_report(data: StrategyData, query: Options) -> StrategyReport:
    w = Writer()
    ref = w.add("品牌观察范围", data.summary, "/summary", "CR-01 品牌画像与 CR-07 动作观察", "coverage")
    for i, channel in enumerate(data.channels):
        for j, market in enumerate(channel.groups):
            if market.revenue_mix_shift in ("toward", "away"):
                start, end = market.periods[0], market.periods[-1]
                w.add(f"{channel.channel} · {market.market}",
                      f"同一组品牌机型内观察销额构成由 {start.within_brand_revenue_pct:.2f}% 变为 "
                      f"{end.within_brand_revenue_pct:.2f}%，可比机型 {len(market.skus)} 款。",
                      f"/channels/{i}/groups/{j}", "同渠道同成员三个等长窗口", "conditional")
    registration = sum(row.registration_in_window is not None for row in data.observed_actions)
    quotes = sum(len(row.quote_changes) for row in data.observed_actions)
    copy = sum(len(row.wording_changes) for row in data.observed_actions)
    if registration or quotes or copy:
        w.add("登记与采样动作", f"登记上线周 {registration} 款，同条件报价变化 {quotes} 条，同源文案变化 {copy} 条。",
              "/observed_actions", "源登记、同链接相邻采样和同源文案")
    w.gaps.append("登记上线周待核实际首销。配置历史和品牌策略意图缺少直接证据。")
    questions = (
        answer("哪些变化值得核对经营重点？", "先看同成员的渠道销额构成、量价及登记，"
               "再核产品投入、在售与促销节奏。三个等长连续窗口可以排除单周波动的一部分影响。", ref),
        answer("报价变化等同实际调价吗？", "可核的是同一链接相邻采样中的报价差异。查实际成交与权益，"
               "确认谁做了什么改变及生效时间。", ref),
        answer("还有哪些可能解释？", "库存或渠道可购范围、间歇性促销和同一阶段的成交结构都可能带来变化。"
               "要评估战略转移仍需可核产品和渠道动作的历史资料。", ref),
    )
    context = "同渠道观察窗 " + " / ".join("、".join(p) for p in data.periods)
    fields = w.finish(data, data.brand + "竞争动作与策略研判", context,
                      "优先核对有连续份额构成变化且有明确动作证据的位置。", questions, query)
    return StrategyReport(**data.model_dump(), **fields)
