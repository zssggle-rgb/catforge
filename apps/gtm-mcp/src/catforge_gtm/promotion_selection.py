"""PS-02 screening from the complete BA-04 own-brand grant, before any offer."""

from collections import defaultdict
from decimal import Decimal
from fractions import Fraction
from typing import Literal

from .catalog import ProductScope, Record, Text, Weekly, require
from .market_size import MarketStudy, SizingFilter, Windows, observed_totals, week_windows
from .portfolio import SKUContribution, read_portfolio
from .release import Snapshot
from .retail import WeeklyEdition, mean

Objective = Literal["traffic", "inventory", "volume"]


class SelectionInput(Record):
    brand: Text
    objective: Objective


class SelectionMember(Record):
    sku: Text
    role: Literal["own"] = "own"
    brand: Text
    model: Text
    contribution: SKUContribution
    observations: tuple[Weekly, ...]
    current_price_cny: Decimal | None
    previous_price_cny: Decimal | None
    reason: Literal["current_incomplete", "zero_units", "zero_revenue", "previous_incomplete", "zero_base",
                    "volume_test", "price_already_lower", "gain", "flat", "inventory_check", "traffic_check"]


class PromotionSelection(SelectionInput):
    question_id: Literal["PS-02"] = "PS-02"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    weekly_edition: WeeklyEdition
    channel: Text
    portfolio_windows: Windows
    members: tuple[SelectionMember, ...]
    candidate_skus: tuple[Text, ...]
    excluded_skus: tuple[Text, ...]
    limitations: tuple[Text, ...]


def _complete(totals):
    return totals.units_cells == totals.revenue_cells == totals.expected_cells == 4


def _reason(item, objective):
    now, prior = item.current, item.previous
    if not _complete(now):
        return "current_incomplete"
    if not now.units:
        return "zero_units"
    if not now.revenue:
        return "zero_revenue"
    if not _complete(prior):
        return "previous_incomplete"
    if not prior.units or not prior.revenue:
        return "zero_base"
    if objective != "volume":
        return objective + "_check"
    if now.units < prior.units:
        cheaper = Fraction(now.revenue) * Fraction(prior.units) < Fraction(prior.revenue) * Fraction(now.units)
        return "price_already_lower" if cheaper else "volume_test"
    return "gain" if now.units > prior.units else "flat"


def _rank(row):
    item = row.contribution
    # Within each class prioritize absolute lost units, then sales, never a rate on zero.
    delta = item.matched_change.units_delta if item.matched_change else None
    priority = {"volume_test": 0, "price_already_lower": 1, "gain": 2, "inventory_check": 3, "traffic_check": 3}
    return (priority.get(row.reason, 4), -abs(delta or 0), -(item.current.revenue or 0), row.sku)


def select_candidates(snapshot: Snapshot, study: MarketStudy, channel: str, selection: SelectionInput):
    portfolio = read_portfolio(snapshot, study, brand=selection.brand, channel=channel)
    require(portfolio.windows == week_windows(snapshot.weekly_edition, SizingFilter(weeks=4))
            and len(portfolio.channels) == 1 and portfolio.channels[0].channel == channel, "促销选款需最新同渠道四周")
    products = portfolio.channels[0].products
    roster = {m.sku: m for m in portfolio.members}
    expected = {m.sku for m in study.market_map.members
                if m.sku in snapshot.catalog.grant.own and m.brand == selection.brand}
    require(expected and set(roster) == expected == {p.sku for p in products}
            and len(expected) == len(products) == len(portfolio.members), "授权主品牌选款名册不完整")
    ledger = defaultdict(list)
    for row in study.observations:
        if row.channel == channel and row.sku in roster:
            ledger[row.sku].append(row)
    members = []
    for p in products:
        m, rows = roster[p.sku], ledger[p.sku]
        require(m.brand == selection.brand and len({r.week for r in rows}) == len(rows)
                and tuple(r.evidence_id for r in rows) == p.evidence_ids, "选款证据与同渠道组合不符")
        for weeks, totals in ((portfolio.windows.current, p.current), (portfolio.windows.previous, p.previous)):
            require(observed_totals([r for r in rows if r.week in weeks], len(weeks)) == totals, "选款量额与组合不符")
        members.append(SelectionMember(
            sku=m.sku, model=m.model, brand=m.brand, contribution=p, observations=rows,
            current_price_cny=mean(p.current.units, p.current.revenue) if _complete(p.current) else None,
            previous_price_cny=mean(p.previous.units, p.previous.revenue) if _complete(p.previous) else None,
            reason=_reason(p, selection.objective)))
    members.sort(key=_rank)
    limits = ["候选仅供核查，尚未批准参加活动。店铺券或平台券的名称不能证明出资方，先核对逐券分摊表。",
              "两期成交只作同渠道观察。缺报不作零，首见成交不等于上市，不推断替代或促销净增。"]
    if selection.objective == "inventory":
        limits.append("缺可售库存、账龄和清理目标，仅列库存核查款，不按销量推算积压。")
    if selection.objective == "traffic":
        limits.append("缺新客标识和流量归属，仅列可观察对照款，不判定获客能力。")
    return PromotionSelection(
        brand=selection.brand, objective=selection.objective, version=portfolio.version, scope=portfolio.scope,
        weekly_edition=portfolio.weekly_edition, channel=channel, portfolio_windows=portfolio.windows,
        members=members, candidate_skus=[r.sku for r in members if r.reason == "volume_test"],
        excluded_skus=[r.sku for r in members if r.reason != "volume_test"], limitations=limits)
