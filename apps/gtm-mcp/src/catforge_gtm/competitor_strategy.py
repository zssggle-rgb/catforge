"""CR-02: keep observed brand movements distinct from evidence of brand actions."""

from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from .brief import Options, Presentation
from .business_performance import read_business_performance
from .catalog import Material, ProductScope, Record, Selector, Text, canonical_hash, require
from .competitor_dynamics import CopyChange, QuoteObservation, read_observed_actions
from .competitor_profile import CompetitorProfile
from .market_size import MarketSlice, MarketStudy, SizingFilter, market_members, share, week_windows
from .portfolio import registered_online
from .release import Snapshot
from .retail import WeeklyEdition, mean, monday
from .strategy_brief import conclusion, describe_strategy
from .strategy_checks import StrategyChecks, direction, strategy_checks
from .value_brief import _literals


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
    strategy_checks: StrategyChecks
    number_literals: dict[Text, Text] = {}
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
        groups.append(MarketMovement(market=market, skus=skus, periods=observed,
                                     revenue_mix_shift=direction(market, ratios).shift))
    return ChannelMovement(channel=channel, cohort_skus=sorted(matched),
                           cohort_exclusions=len(profile.members) - len(matched), groups=groups)


def _observations(snapshot, profile, periods):
    included = {monday(w) for p in periods for w in p}

    def inside(day):
        return day - timedelta(days=day.weekday()) in included

    actions = []
    for m in profile.members:
        if m.role != "competitor":
            continue
        sku = m.market.sku
        label, day, evidence = registered_online(snapshot.catalog.materials.get(sku, ()))
        registered = Registration(label=label, week_start=day, evidence=evidence) if day and inside(day) else None
        business = read_business_performance(snapshot, Selector(role="competitor", value=sku), version=profile.version)
        result = read_observed_actions(snapshot, business)
        quotes = tuple(q for q in result.quotes if inside(q.current.day))
        # CR-07 shows the latest pair. A brand observation may end earlier and span multiple revisions.
        by_source = {}
        for r in snapshot.observations.revisions if snapshot.observations else ():
            if r.sku == sku:
                by_source.setdefault(r.source, []).append(r)
        copy = tuple(CopyChange(previous=a, current=b) for source in sorted(by_source)
                     for a, b in pairwise(sorted(by_source[source], key=lambda x: x.period))
                     if a.titles != b.titles and inside(b.period))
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
    actions = _observations(snapshot, profile, periods)
    checks = strategy_checks(snapshot, study, profile, periods, channels, actions)
    snapshot.check_current()
    data = StrategyData(scope=profile.scope, version=profile.version, brand=profile.brand, weekly_edition=profile.weekly_edition,
                        periods=periods, summary=conclusion(profile, periods, checks), profile=profile,
                        observed_actions=actions, channels=channels, strategy_checks=checks)
    return data.model_copy(update={"number_literals": dict(_literals(data.model_dump(mode="json")))})


def competitor_strategy_report(data: StrategyData, query: Options) -> StrategyReport:
    return StrategyReport(**data.model_dump(), **describe_strategy(data, query))
