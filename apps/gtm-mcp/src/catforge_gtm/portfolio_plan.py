"""PI-03 combine frozen positioning and like-for-like commercial contribution."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from .battlefield_strength import StrengthMap, read_battlefield_strength
from .catalog import ProductScope, Record, Text, require
from .consumer_map import read_consumer_map
from .market_size import MarketSlice, MarketStudy, SizingFilter, coverage_counts, market_members, read_market_study
from .portfolio import Portfolio, PortfolioMember, SKUContribution, read_portfolio
from .product_layout import CoverageCell, LayoutMember, PositionOverlap, ProductLayout, project_product_layout
from .product_value import read_product_value_map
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
    core = {market: max(skus, key=lambda sku: (contributions[sku].current.units, sku))
            for market, skus in by_market.items()}
    results = []
    for member in portfolio.members:
        sku = member.sku
        position, contribution = layout.members[sku], contributions[sku]
        anchor = core.get(position.market)
        role, reason = "verify", "先补齐同题覆盖、有效价档或两期可比成交，再核定本款分工。"
        if sku in complete:
            main = layout.members[anchor]
            higher = bands[position.market].index(position.band) > bands[position.market].index(main.band)
            shared = set(position.needs).intersection(main.needs)
            if sku == anchor:
                role, reason = "core_sales_candidate", "同市场内，两期成交完整且有确认定位的本品中，本窗观察销量最高。"
            elif higher and shared:
                role, reason = "upgrade_candidate", "与主销候选共享需求且观察价位更高。需验证其新增价值和顾客升级理由。"
            else:
                role, reason = "coverage_candidate", "有可回查的同题价值和需求覆盖，作为对应价带和任务的保留或补位候选。"
        results.append(ProductRole(identity=member, market_position=position, contribution=contribution,
                                   role=role, reasoning=reason,
                                   anchor_sku=anchor if role == "upgrade_candidate" else None))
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
        key = row.market, row.band, row.need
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


def _require_strength_coverage(study: MarketStudy, strength: StrengthMap, selection: MarketSlice, channel: str) -> None:
    expected = {(segment.name, field.code): segment.labels or () for segment in study.market_map.markets
                if not selection.market or segment.name == selection.market for field in segment.fields}
    actual = {(field.market, field.code): field for field in strength.battlefields}
    require(strength.coverage == coverage_counts(market_members(study, selection))
            and len(actual) == len(strength.battlefields) and actual.keys() == expected.keys(),
            "战场强弱结果与所选基础市场或品类的授权战场范围不一致")
    for (market, code), bands in expected.items():
        field = actual[market, code]
        members = market_members(study, MarketSlice(market=market, fields=(code,)))
        require(set(field.member_skus) == {member.sku for member in members},
                "战场强弱结果的授权成员不一致")
        selected = [row for row in field.channels if row.channel == channel]
        require(len(selected) == 1 and tuple(cell.band for cell in selected[0].price_cells) == bands,
                "战场强弱结果未完整覆盖所选渠道及发布价带")


def build_portfolio_plan(study: MarketStudy, layout: ProductLayout, portfolio: Portfolio, strength: StrengthMap, *,
                         channel: str, market: str | None = None) -> PortfolioPlan:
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
            and portfolio.selection == selection,
            "布局、贡献与战场强弱的范围、价带、周窗或发布版本不一致")
    _require_strength_coverage(study, strength, selection, channel)
    require(layout.members.keys() == {m.sku for m in source.members}, "布局成员和授权名录不一致")
    ledger = next((row for row in portfolio.channels if row.channel == channel), None)
    require(ledger is not None, "组合贡献中缺少所选渠道")
    current = {row.sku: row for row in ledger.products}
    require(current.keys() == {m.sku for m in portfolio.members} ==
            {m.sku for m in layout.members.values() if m.role == "own" and (not market or m.market == market)},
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
        if candidates:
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


def read_portfolio_plan(snapshot: Snapshot, study: MarketStudy, *, market: str | None, channel: str) -> PortfolioPlan:
    layout_window = SizingFilter(week=study.windows.current[-1])
    short_study = read_market_study(snapshot, layout_window, version=study.market_map.version)
    values = read_product_value_map(snapshot, layout_window, version=study.market_map.version)
    demand = read_consumer_map(snapshot, layout_window, version=study.market_map.version)
    layout = project_product_layout(snapshot, short_study, values, demand, channel)
    strength = read_battlefield_strength(short_study, values, snapshot.catalog.grant.own, market=market, channel=channel)
    portfolio = read_portfolio(snapshot, study, MarketSlice(market=market), channel=channel)
    return build_portfolio_plan(study, layout, portfolio, strength, market=market, channel=channel)
