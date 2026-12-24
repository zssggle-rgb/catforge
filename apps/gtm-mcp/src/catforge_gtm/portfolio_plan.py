"""PI-03 combine frozen positioning and like-for-like commercial contribution."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from .battlefield_strength import StrengthMap, read_battlefield_strength, require_strength_coverage
from .catalog import ProductScope, Record, Text, require
from .consumer_map import project_consumer_map
from .market_size import MarketSlice, MarketStudy, SizingFilter
from .portfolio import Portfolio, PortfolioMember, SKUContribution, read_portfolio
from .product_layout import CoverageCell, LayoutMember, LayoutProof, PositionOverlap, ProductLayout, project_product_layout
from .product_value import read_indexed_values
from .release import Snapshot


Role = Literal["core_sales_candidate", "upgrade_candidate", "coverage_candidate", "verify"]


class ProductRole(Record):
    identity: PortfolioMember
    market_position: LayoutMember
    contribution: SKUContribution
    role: Role
    reasoning: Text
    anchor_sku: Text | None = None


class PortfolioGap(Record):
    cell: CoverageCell
    value: Text
    need: Text
    references: tuple[Text, ...]
    weak_fields: tuple[Text, ...]
    evidence_unknown: bool


class ReplacementReview(Record):
    overlap: PositionOverlap
    weak_skus: tuple[Text, ...]
    tests: tuple[Text, ...]


class PortfolioPlan(Record):
    question_id: Literal["PI-03"] = "PI-03"
    method_version: Literal["1.0"] = "1.0"
    confidence: Literal["conditional"] = "conditional"
    scope: ProductScope
    version: Text
    source_methods: dict[Text, Text]
    channel: Text
    layout_week: Text
    price_period: Text | None
    business: Portfolio
    roles: tuple[ProductRole, ...]
    gaps_to_investigate: tuple[PortfolioGap, ...]
    replacement_reviews: tuple[ReplacementReview, ...]
    unknown_series: tuple[Text, ...]
    gates: tuple[Text, ...]

    @property
    def weekly_edition(self):
        return self.business.weekly_edition


def _roles(layout, portfolio, contributions, bands):
    complete = {sku for sku, row in contributions.items() if row.matched_change and row.current.units
                and layout.members[sku].pairs and layout.members[sku].band}
    by_market = defaultdict(list)
    for sku in sorted(complete):
        by_market[layout.members[sku].market].append(sku)
    core = {}
    for market, skus in by_market.items():
        peak = max(contributions[s].current.units for s in skus)
        core[market] = tuple(s for s in skus if contributions[s].current.units == peak)
    results = []
    for member in portfolio.members:
        sku = member.sku
        position, contribution = layout.members[sku], contributions[sku]
        anchor = None
        role, reason = "verify", "先补齐同题覆盖、有效价档或两期可比成交，再核定本款分工。"
        if sku in complete:
            leads = core[position.market]
            order = bands[position.market]
            needs = {p.need for p in position.pairs}
            if sku in leads:
                role, reason = "core_sales_candidate", "同市场内，两期成交完整且有确认定位的本品中，本窗观察销量最高。"
                if len(leads) > 1:
                    reason += f"共 {len(leads)} 款并列。"
            else:
                anchors = [layout.members[s] for s in leads
                           if order.index(position.band) > order.index(layout.members[s].band)
                           and any(p.need in needs for p in layout.members[s].pairs)]
                if anchors:
                    anchor = anchors[0].sku
                    shared = needs & {p.need for p in anchors[0].pairs}
                    before = {(p.need, p.value) for p in anchors[0].pairs}
                    added = {layout.values[p.value] for p in position.pairs
                             if p.need in shared and (p.need, p.value) not in before}
                    reason = f"与主销候选 {anchors[0].model} 共享已证任务，期末价档更高。"
                    reason += ("增列价值线索「" + sorted(added)[0] + "」，需核实升级条件。" if added else
                               "尚未见同任务新增价值，先核顾客加价理由。")
                    role = "upgrade_candidate"
                else:
                    role, reason = "coverage_candidate", "有可回查的同题价值和需求覆盖，作为对应价带和任务的保留或补位候选。"
        results.append(ProductRole(identity=member, market_position=position, contribution=contribution,
                                   role=role, reasoning=reason,
                                   anchor_sku=anchor))
    return tuple(results)


def _gaps(layout, strength, field_questions, market, channel):
    competitive = defaultdict(list)
    for field in strength.battlefields:
        for row in field.channels:
            if row.channel != channel:
                continue
            for cell in row.price_cells:
                if cell.position in {"competitor_overrepresented", "own_not_observed"}:
                    competitive[field.market, cell.band].append((field, cell))
    rows = sorted((c for c in layout.coverage
                   if (not market or c.market == market) and not c.own and c.market_reference),
                  key=lambda c: (c.status == "data_unknown", -(c.observed_revenue or Decimal(0)), c.market, c.band, c.need))
    seen = set()
    for row in rows:
        key = row.market, row.band, row.value, row.need
        if key in seen:
            continue
        fields = set()
        for field, cell in competitive[row.market, row.band]:
            for sku in set(cell.competitor_skus).intersection(row.market_reference):
                nodes = {n for pair in layout.members[sku].pairs if (pair.value, pair.need) == (row.value, row.need)
                         for n in pair.question_nodes}
                if nodes & field_questions.get((sku, field.code), set()):
                    fields.add(field.code)
                    break
        if not fields:
            continue
        seen.add(key)
        yield PortfolioGap(cell=row, value=layout.values[row.value], need=layout.needs[row.need],
                           references=[layout.members[s].model for s in row.market_reference[:3]],
                           weak_fields=sorted(fields), evidence_unknown=row.status == "data_unknown")


def build_portfolio_plan(study: MarketStudy, layout: ProductLayout, portfolio: Portfolio, strength: StrengthMap, *,
                         channel: str, market: str | None = None, brand: str | None = None) -> PortfolioPlan:
    source = study.market_map
    fields = set(ProductScope.model_fields)
    scope = source.scope.model_dump(include=fields)
    selection = MarketSlice(market=market)
    require(all(row.version == source.version and row.scope.model_dump(include=fields) == scope
                for row in (layout, portfolio, strength))
            and layout.channel == channel and layout.week == portfolio.windows.current[-1]
            and portfolio.windows == study.windows
            and strength.windows.current == (layout.week,)
            and layout.weekly_version == portfolio.weekly_edition.version == strength.weekly_edition.version
            and layout.price_period == portfolio.price_period == strength.price_period == source.price_period
            and layout.band_basis == source.band_basis == portfolio.band_basis
            and portfolio.selection == selection and portfolio.brand == brand
            and portfolio.weekly_edition == strength.weekly_edition == study.weekly_edition,
            "布局、贡献与战场强弱的范围、价带、周窗或发布版本不一致")
    # CR-04 returns no price cells for a channel outside the publication.
    # Still require the exact markets, battlefields, members and channel.
    expected = study
    if channel not in source.channels:
        segments = tuple(s.model_copy(update={"cuts_cny": None, "labels": None}) for s in source.markets)
        expected = study.model_copy(update={"market_map": source.model_copy(update={"markets": segments})})
        require(not any(m.band for m in layout.members.values()), "该渠道未发布价格带")
    require_strength_coverage(expected, strength, market=market, channel=channel)
    roster = {m.sku: m for m in source.members}
    require(layout.members.keys() == roster.keys() and len(roster) == len(source.members)
            and all((s, m.model, m.market) == (m.sku, roster[s].model, roster[s].market)
                    for s, m in layout.members.items()), "布局成员和授权名录不一致")
    ledger = next((row for row in portfolio.channels if row.channel == channel), None)
    require(ledger is not None and len(portfolio.channels) == 1 and ledger.own.channel == ledger.market.channel == channel,
            "组合贡献中缺少所选渠道")
    current = {row.sku: row for row in ledger.products}
    require(current.keys() == {m.sku for m in portfolio.members} ==
            {m.sku for m in layout.members.values() if m.role == "own" and (not market or m.market == market)
             and (not brand or roster[m.sku].brand == brand)}
            and len(current) == len(ledger.products) == len(portfolio.members) == portfolio.portfolio_coverage.members
            and all((m.brand, m.model, m.market) == (roster[m.sku].brand, roster[m.sku].model, roster[m.sku].market)
                    for m in portfolio.members),
            "组合与布局的本品授权范围不一致")
    roles = _roles(layout, portfolio, current, {s.name: s.labels or () for s in source.markets})
    field_questions = {(m.sku, field.code): {q.node for q in field.questions}
                       for m in source.members for field in m.fields}
    reviews = []
    for overlap in layout.overlaps:
        if not set(overlap.own_skus) <= current.keys():
            continue
        candidates = tuple(sku for sku in overlap.own_skus if current[sku].matched_change
                           and current[sku].matched_change.revenue_delta < 0)
        if candidates and len(portfolio.windows.current) > 1:
            reviews.append(ReplacementReview(
                overlap=overlap, weak_skus=candidates,
                tests=("核对两款的真实系列、价格权益、库存、销售周期及新增覆盖。",
                       "试小范围替换，用同渠道同窗跟踪该品类总量额、可比款变化及门店缺货。"
                       "确认无有害替代后再评估是否合并或退出。")))
    reviews.sort(key=lambda row: (min(current[s].matched_change.revenue_delta for s in row.weak_skus),
                                  -len(row.overlap.combinations), row.overlap.own_skus))
    return PortfolioPlan(scope=ProductScope(**scope), version=source.version,
                         source_methods={layout.question_id: layout.method_version, portfolio.question_id: portfolio.method_version,
                                         strength.question_id: strength.method_version},
                         channel=channel, layout_week=layout.week, price_period=layout.price_period,
                         business=portfolio, roles=roles,
                         gaps_to_investigate=tuple(_gaps(layout, strength, field_questions, market, channel))[:3],
                         replacement_reviews=reviews, unknown_series=sorted(r.identity.sku for r in roles if not r.market_position.series),
                         gates=("先复核重点需求、价位覆盖与主销候选的供货稳定性。",
                                "核对新增款的用量、渠道可购性、制造资源及库存，决定小批试销。",
                                "换代前用同渠道组合指标和库存验证影响，再决定上新、保留、合并或退出。"))


@dataclass(frozen=True)
class PlanSources:
    plan: PortfolioPlan
    layout: ProductLayout
    strength: StrengthMap
    proofs: dict[tuple[str, str, str], list[LayoutProof]]


def read_plan_sources(snapshot: Snapshot, study: MarketStudy, *, market: str | None, channel: str,
                      brand: str | None = None) -> PlanSources:
    layout_window = SizingFilter(week=study.windows.current[-1])
    values, index = read_indexed_values(snapshot, layout_window, version=study.market_map.version)
    short_study = index.study
    demand = project_consumer_map(snapshot, short_study)
    proofs = {}
    layout = project_product_layout(snapshot, short_study, values, demand, channel, index=index, proofs=proofs)
    strength = read_battlefield_strength(short_study, values, snapshot.catalog.grant.own, market=market, channel=channel)
    portfolio = read_portfolio(snapshot, study, MarketSlice(market=market), brand=brand, channel=channel)
    require({s for s, m in layout.members.items() if m.role == "own"} == snapshot.catalog.grant.own,
            "布局与完整本品授权名单不一致")
    plan = build_portfolio_plan(study, layout, portfolio, strength, market=market, channel=channel, brand=brand)
    return PlanSources(plan, layout, strength, proofs)


def read_portfolio_plan(snapshot: Snapshot, study: MarketStudy, *, market: str | None, channel: str,
                        brand: str | None = None) -> PortfolioPlan:
    return read_plan_sources(snapshot, study, market=market, channel=channel, brand=brand).plan
