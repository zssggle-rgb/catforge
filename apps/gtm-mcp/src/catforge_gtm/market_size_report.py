"""Bounded MCP presentation of the shared market measurements."""

from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .brand_landscape import BrandLandscape, Breakdown, select_brand_positions
from .brand_opportunity import BrandOpportunity, OpportunityRules, read_brand_opportunity
from .brand_performance import read_brand_performance
from .brand_performance_report import BrandPerformanceReport, brand_performance_report
from .brand_position import BrandPosition, read_brand_position
from .brand_position_brief import landscape_findings
from .brand_risk import read_brand_risk
from .brand_risk_report import BrandRiskReport, brand_risk_report
from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, require
from .categories import LABELS, RoutingError
from .competitor_profile import CompetitorProfileReport, competitor_profile_report, read_competitor_profile
from .competitor_strategy import StrategyReport, competitor_strategy_report, read_competitor_strategy
from .consumer_map import read_consumer_map
from .market_competition_report import CompetitionReport, competition_report
from .market_environment import read_environment
from .market_environment_report import EnvironmentReport, environment_report
from .market_period_report import ComparisonPage, comparison_page, comparison_report, comparison_title
from .need_choice import LineReport
from .market_size import (ChannelSize, Component, CoverageCounts, Dimension, MarketSlice,
                          SizingFilter, Windows, channel_sizes, composition, coverage_counts,
                          market_members, read_market_study)
from .operating_review import Goal, operating_review
from .opportunity_brief import opportunity_findings
from .opportunity_review import OpportunityReview, prioritize_opportunities
from .portfolio import read_portfolio
from .portfolio_contributions import PortfolioFocus
from .portfolio_coverage_review import PortfolioTrial, review_coverage
from .portfolio_plan import read_plan_sources
from .portfolio_plan_report import PortfolioPlanReport, describe_portfolio_plan
from .portfolio_report import ContributionReport, PortfolioReport, contribution_report, portfolio_report
from .pricing_ladder import read_pricing_ladder
from .pricing_ladder_report import PricingLadderReport, pricing_ladder_report
from .pricing_trial import PricingTrial, authorize_trial
from .promotion_plan import PromotionInput, read_promotion_plan
from .promotion_report import PromotionReport, promotion_report, selection_report
from .promotion_selection import SelectionInput, select_candidates
from .release import Snapshot
from .retail import WeeklyEdition
from .semantic import Edition


class SizingInput(Options, SizingFilter, MarketSlice):
    category_code: Text = Field(max_length=64)
    version: Text | None = None
    channel: Text | None = None
    dimension: Dimension = "market"
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=30, strict=True)


class PeriodInput(SizingInput):
    period_comparison: Literal[True] = True
    comparison_metric: Literal["units", "revenue"] = "revenue"


class CompetitionInput(SizingInput):
    view: Literal["size", "competition"] = "size"


class BrandInput(CompetitionInput):
    brand: Text | None = Field(None, description="市场地位、品牌经营、竞品研究或价格体系的主品牌原名")


class OperatingInput(BrandInput):
    view: Literal[
        "size", "competition", "environment", "portfolio", "portfolio_plan", "brand_performance",
        "brand_risk", "competitor_profile", "competitor_strategy",
    ] = "size"


class ReviewInput(OperatingInput):
    operating_goal: Goal


class ContributionInput(OperatingInput):
    portfolio_focus: PortfolioFocus = "overview"


class PricingInput(OperatingInput):
    view: Literal[
        "size", "competition", "environment", "portfolio", "portfolio_plan", "brand_performance",
        "brand_risk", "competitor_profile", "competitor_strategy", "pricing_ladder",
    ] = "size"
    compare_channel: Text | None = Field(None, description="仅价格体系可选其他已发布成交渠道，按同款同周对照")
    pricing_trial: PricingTrial | None = Field(None, description="仅冰箱价格体系，需固定授权版本与已确认的试价假设")

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.compare_channel is None:
            data.pop("compare_channel", None)
        if self.pricing_trial is None:
            data.pop("pricing_trial", None)
        return data


class LandscapeOptions(Record):
    brand_landscape: bool = Field(False, strict=True, description="先按完整授权成员算各渠道品牌地位与品类基线，再分页")
    brand_comparison: bool = Field(False, strict=True, description="显式比较两期固定成员品牌份额和名次")
    brand_breakdown: Breakdown = Field("market", description="品牌地位按基础市场、各战场或各价带展开")
    brand_field: Text | None = Field(None, description="优先核对的已发布直接战场编码或全名")
    brand_band: Text | None = Field(None, description="指定基础市场内的已发布价带全名")


class LandscapeInput(BrandInput, LandscapeOptions):
    pass


class SizingRequest(PricingInput, LandscapeOptions):
    view: Literal[
        "size", "competition", "environment", "portfolio", "portfolio_plan", "brand_performance",
        "brand_risk", "competitor_profile", "competitor_strategy", "pricing_ladder", "opportunity", "promotion_plan",
    ] = "size"
    rules: OpportunityRules | None = Field(None, description="品牌增长机会比较阈值，用于 opportunity")
    opportunity_review: bool = Field(False, strict=True, description="按同款分解品牌变化，给出增长候选、覆盖敏感性及反例")
    promotion_brief: PromotionInput | None = None
    portfolio_trial: PortfolioTrial | None = Field(None, description="仅产品线布局中已确认的多款联合移除假设")
    line_need: Text | None = Field(None, pattern=r"^(task|concern):[a-zA-Z0-9_./-]+$",
                                   description="按本版需求键联合核查同品牌现款与新品补位")
    line_band: Text | None = None
    promotion_selection: SelectionInput | None = Field(None, description="促销选款按事实品牌和目标核查，与已选款简报互斥")
    portfolio_focus: PortfolioFocus | None = Field(None, description="仅 portfolio 的组合增减贡献、系列、新老款或换档")
    operating_goal: Goal | None = Field(None, description="仅品牌风险复盘，按销量或销额核查全品牌与风险组的首要贡献款")
    period_comparison: bool = Field(False, strict=True, description="按完整成员对照两期观察与同款构成")
    comparison_metric: Literal["units", "revenue"] = Field("revenue", description="两期构成重点按销量或销额份额选择")

    @model_validator(mode="after")
    def pagination(self):
        require(not self.brand_landscape or (self.brand and self.view == "size"), "全图地位需指定主品牌及规模视图")
        require(self.brand_landscape or not (self.brand_comparison or self.brand_field or self.brand_band),
                "战场、价带和品牌比较须开启品牌地位全图")
        require(self.brand_breakdown == "market" or (self.brand_landscape and not self.brand_band and not self.brand_field),
                "展开全部战场或全部价带时不接受额外目标")
        require(not self.brand_band or (self.market and not self.brand_field), "价带应指定基础市场，不能与战场混查")
        require(not self.brand_landscape or not self.compare_week or self.brand_comparison,
                "指定对照期时需开启品牌两期比较")
        require(not self.period_comparison or (self.view == "size" and not self.brand),
                "两期构成仅适用市场容量查询，不接受单一品牌")
        require(self.period_comparison or self.comparison_metric == "revenue", "优先指标需开启两期构成")
        require(not self.offset or (self.version and (self.channel or self.brand)),
                "翻页需固定原版本，市场构成翻页还需指定渠道")
        require(not self.brand or (self.view in ("size", "opportunity", "portfolio", "portfolio_plan", "brand_performance", "brand_risk",
                                                 "competitor_profile", "competitor_strategy", "pricing_ladder")
                                   and not self.fields and self.coverage == "all"
                                   and self.dimension == "market"),
                "品牌地位图只接受品类、市场、渠道及期间条件")
        require(self.view != "opportunity" or self.brand, "增长机会筛选须指定主品牌")
        require(not self.opportunity_review or self.view == "opportunity", "增长机会复核仅适用于 opportunity")
        require(self.rules is None or self.view == "opportunity", "机会筛选阈值仅适用于 opportunity")
        require(self.view != "brand_performance" or self.brand, "经营表现需要指定主品牌")
        require(self.view != "brand_risk" or self.brand, "品牌经营分析需要指定主品牌")
        return self

    @model_validator(mode="after")
    def competition_selection(self):
        require(not self.line_band or self.line_need, "联合档名须与通用需求键一起传入")
        require(not self.line_need or self.view == "portfolio_plan" and self.brand and self.market
                and not self.portfolio_trial, "联合需求核查须指定品牌和基础市场，不支持移除试算")
        if self.view in ("competitor_profile", "competitor_strategy"):
            require(self.brand and not self.offset, "竞争品牌研究需要主品牌名称，返回全品牌布局")
        if self.view == "competition":
            require(len(self.fields) <= 1 and self.coverage == "all" and self.dimension == "market",
                    "战场竞争格局支持全品类、基础市场或单个战场")
        if self.view == "environment":
            require(self.dimension == "market", "经营环境视图同时返回市场、战场和需求组，无需选择构成维度")
        require(self.portfolio_focus is None or self.view == "portfolio", "组合重点仅适用于本品组合")
        require(self.operating_goal is None or self.view == "brand_risk", "经营复盘目标仅适用于品牌风险")
        if self.view == "portfolio":
            require(self.dimension == "market", "组合视图返回全部贡献分组，无需选择构成维度")
            require(not self.offset or self.channel, "组合明细翻页需固定原渠道")
        if self.view == "portfolio_plan":
            require(self.channel and not self.offset and not self.fields and self.coverage == "all"
                    and self.dimension == "market", "布局方案按品类或基础市场和单渠道返回完整本品分工")
            require(not self.portfolio_trial or self.version and self.weeks == 4 and not self.week
                    and not self.compare_week, "联合移除须固定授权版本与最新四周")
        else:
            require(self.portfolio_trial is None, "移除假设仅用于产品线布局")
        if self.view == "pricing_ladder":
            require(not self.pricing_trial or self.version, "试算需固定已授权版本")
            require(self.channel and self.category_code == "REFRIGERATOR" and self.weeks == 1 and not self.compare_week
                    and not self.market and not self.fields and self.coverage == "all" and self.dimension == "market"
                    and not self.offset, "冰箱价格体系按整类授权范围、单周和指定渠道读取")
        else:
            require(self.compare_channel is None, "对照渠道仅适用于价格体系")
            require(self.pricing_trial is None, "试价条件仅适用于价格体系")
        if self.view == "promotion_plan":
            require((self.promotion_brief is not None) != (self.promotion_selection is not None),
                    "促销选款与已定款试算必须二选一")
            require(not self.promotion_selection or self.version and self.weeks == 4, "选款须固定授权版本与四周口径")
            require(self.channel and not self.market and not self.fields
                    and not self.offset and not self.week and not self.compare_week and self.weeks in (1, 4)
                    and self.dimension == "market" and self.coverage == "all", "促销试算需最新四周、单一渠道")
        else:
            require(self.promotion_brief is None and self.promotion_selection is None, "促销选款或简报仅用于促销方案")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = super().serialize(handler)
        if not self.brand_landscape:
            for key in LandscapeOptions.model_fields:
                data.pop(key, None)
        if self.portfolio_focus is None:
            data.pop("portfolio_focus", None)
        if self.operating_goal is None:
            data.pop("operating_goal", None)
        if self.portfolio_trial is None:
            data.pop("portfolio_trial", None)
        for field in ("line_need", "line_band"):
            if getattr(self, field) is None:
                data.pop(field, None)
        if not self.opportunity_review:
            data.pop("opportunity_review", None)
        if not self.period_comparison:
            data.pop("period_comparison", None)
            data.pop("comparison_metric", None)
        if self.promotion_brief is None:
            data.pop("promotion_brief", None)
        if self.promotion_selection is None:
            data.pop("promotion_selection", None)
        if self.view in ("promotion_plan", "portfolio_plan"):
            data.pop("rules", None)
        return data

class ChannelPage(ChannelSize):
    components: tuple[Component, ...]
    component_count: int
    next_offset: int | None
    comparison: ComparisonPage | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.comparison is None:
            data.pop("comparison", None)
        return data


class SizingData(Record):
    scope: ProductScope
    version: Text
    method_version: Text
    summary: Text
    edition: Edition
    weekly_edition: WeeklyEdition
    band_basis: Text | None
    price_period: Text | None
    windows: Windows
    selection: MarketSlice
    coverage: CoverageCounts
    dimension: Dimension
    channels: tuple[ChannelPage, ...]


class SizingReport(SizingData, Presentation):
    pass


class BrandPage(BrandPosition):
    landscape: BrandLandscape | None = None
    summary: Text
    row_count: int
    next_offset: int | None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.landscape is None:
            data.pop("landscape", None)
        return data


class BrandReport(BrandPage, Presentation):
    pass


class OpportunityPage(BrandOpportunity):
    review: OpportunityReview | None = None
    summary: Text
    version: Text
    row_count: int
    next_offset: int | None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.review is None:
            data.pop("review", None)
        return data

    @property
    def scope(self):
        return self.brand_position.scope

    @property
    def weekly_edition(self):
        return self.brand_position.weekly_edition


class OpportunityReport(OpportunityPage, Presentation):
    pass


def _format(value):
    return f"{value:,.2f}" if value is not None else "未知"


def _brand_report(study, query: SizingRequest) -> BrandReport:
    if query.brand_landscape:
        result, landscape = select_brand_positions(study, query.brand, market=query.market, channel=query.channel,
                                                   field=query.brand_field, band=query.brand_band,
                                                   compare=query.brand_comparison, breakdown=query.brand_breakdown)
        if query.offset and query.offset >= len(result.rows):
            raise RoutingError("该页超出查询范围。")
        stop = query.offset + query.limit
        w, summary, context, questions = landscape_findings(result, landscape)
        page = BrandPage(**result.model_dump(exclude={"rows"}), rows=result.rows[query.offset:stop],
                         summary=summary, landscape=landscape, row_count=len(result.rows),
                         next_offset=stop if stop < len(result.rows) else None)
        identity = LandscapeInput.model_validate(query.model_dump(include=set(LandscapeInput.model_fields)))
        meta = w.finish(page, result.brand_name + "市场地位图", context,
                        "建议核对主力市场的相对弱项、品牌归属和缺报，再决定是否调查增长空间。", questions, identity)
        return BrandReport(**page.model_dump(), **meta)
    result = read_brand_position(study, query.brand, market=query.market, channel=query.channel)
    stop = query.offset + query.limit
    if query.offset and query.offset >= len(result.rows):
        raise RoutingError("该页超出查询范围。")
    label = LABELS.get(result.scope.category_code, result.scope.category_code)
    page = BrandPage(**result.model_dump(exclude={"rows"}), rows=result.rows[query.offset:stop],
                     summary=f"{result.brand_name}在{label}授权范围的位置，当页 {len(result.rows[query.offset:stop])} 行。",
                     row_count=len(result.rows), next_offset=stop if stop < len(result.rows) else None)
    writer = Writer()
    for i, row in enumerate(page.rows):
        title = " · ".join(x for x in (row.channel, row.market or label, row.field_name, row.band) if x)
        if row.brand and (row.units_rank is not None or row.revenue_rank is not None):
            notes = []
            if row.units_rank is not None:
                notes.append(f"观察销量 {_format(row.brand.units)} 台，销量份额 {_format(row.brand.units_share_pct)}%，"
                             f"销量第 {row.units_rank}/{row.brands_with_units}。")
            if row.revenue_rank is not None:
                notes.append(f"观察销额 {_format(row.brand.revenue)} 元，销额份额 {_format(row.brand.revenue_share_pct)}%，"
                             f"销额第 {row.revenue_rank}/{row.brands_with_revenue}。")
            if row.revenue_share_gap_pp is not None:
                notes.append(f"较本品类同渠道品牌销额份额差 {_format(row.revenue_share_gap_pp)} 个百分点。")
            detail = "".join(notes)
        else:
            detail = "暂无可排位的品牌观察量额。"
        writer.add(title, detail, f"/rows/{i}", "同渠道同范围周成交", "conditional")
    ref = writer.cite("同品类、同渠道观察分母", "/rows", "冻结授权周成交")
    questions = (
        answer("份额的分母是什么？", "选定冰箱范围内，同周同渠道所有授权机型的对应指标观察合计。", ref),
        answer("为什么价带名次会不同？", "每个机型按当周该渠道的成交均价进入固定价带。各档按本档的观察量额比较。", ref),
        answer("如何判断优势市场或薄弱市场？", "先看该范围相对同渠道品类基线的销额份额差，再结合销量、销额、排名和覆盖。", ref),
    )
    if not page.rows:
        writer.gaps.append("当前选择没有可用的周成交渠道。")
    context = ("本期 " + "、".join(page.windows.current) + "。按事实主品牌汇总，有效量额分别排位，"
               "并列后跳位。价带按观察到的成交均价分组。相对位置是当前授权观察内的条件判断。")
    meta = writer.finish(page, result.brand_name + "市场地位图", context,
                         "结合份额差、同范围排名和成交覆盖核查强弱位置。", questions,
                         BrandInput.model_validate(query.model_dump(exclude={"rules"})))
    return BrandReport(**page.model_dump(), **meta)


def _opportunity_report(study, query: SizingRequest) -> OpportunityReport:
    rules = query.rules or OpportunityRules()
    review = None
    if query.opportunity_review:
        result, review = prioritize_opportunities(study, query.brand, rules, market=query.market, channel=query.channel)
    else:
        result = read_brand_opportunity(study, query.brand, rules, market=query.market, channel=query.channel)
    stop = query.offset + query.limit
    if query.offset and query.offset >= len(result.rows):
        raise RoutingError("该页超出查询范围。")
    if review:
        writer, summary, context, questions = opportunity_findings(result, review)
        page = OpportunityPage(**result.model_dump(exclude={"rows"}), rows=result.rows[query.offset:stop],
                               version=study.market_map.version, row_count=len(result.rows), summary=summary,
                               next_offset=stop if stop < len(result.rows) else None, review=review)
        meta = writer.finish(page, query.brand + "增长空间分布", context,
                             "建议先核准入清单、在售与供货，再排查失份额和覆盖不足的市场。", questions, query)
        return OpportunityReport(**page.model_dump(), **meta)
    counts = {key: sum(row.status == key for row in result.rows)
              for key in ("growth_candidate", "strong_low_growth", "unknown")}
    page = OpportunityPage(**result.model_dump(exclude={"rows"}), rows=result.rows[query.offset:stop],
                           version=study.market_map.version, row_count=len(result.rows),
                           next_offset=stop if stop < len(result.rows) else None,
                           summary=f"{query.brand}观察到 {counts['growth_candidate']} 项增长候选，"
                                   f"{counts['strong_low_growth']} 项优势低增长，{counts['unknown']} 项待补证。")
    labels = {"growth_candidate": "增长候选", "strong_low_growth": "优势低增长",
              "unknown": "证据待补", "other": "其他观察位置"}
    writer = Writer()
    for i, row in enumerate(page.rows):
        p = row.position
        shares = p.brand.revenue_share_pct if p.brand else None
        detail = (f"{labels[row.status]}。市场销额 {_format(p.denominator.revenue)} 元，"
                  f"同成员增速 {_format(p.market_growth.revenue_pct)}%，品牌额份额 {_format(shares)}%，"
                  f"较同渠道品类基线相差 {_format(p.revenue_share_gap_pp)} 个百分点，"
                  f"可比机型覆盖 {_format(row.comparable_members_pct)}%。")
        if row.missing:
            detail += "。".join(row.missing) + "。"
        writer.add(f"{p.channel} · {p.field_name or p.market}", detail, f"/rows/{i}",
                   "同版市场和品牌观察", "conditional")
    ref = writer.cite("市场增长筛选条件", "/rules", "显式阈值与同渠道基础市场规模")
    questions = (
        answer("如何筛出增长机会？", "观察销额达到规模基准、市场可比增速较快、品牌份额低于同渠道品类基线，"
               "并且两期样本覆盖通过阈值。", ref),
        answer("能否把候选市场容量直接相加？", "汇总仅使用同一渠道的机型并集，容量是历史观察规模。", ref),
        answer("优势市场低增长说明什么？", "当前份额高于同渠道品类基线，当期可比增长低。判断趋势还需要后续窗口。", ref),
    )
    context = ("容量与份额来自同渠道授权观察。按基础市场和战场分别筛查。"
               "候选用于后续核验，覆盖和成交无法证明渠道准入、供给能力或未来增长。")
    meta = writer.finish(page, query.brand + "增长空间分布", context,
                         "优先核查增长候选的覆盖、渠道准入与供给条件。", questions, query)
    return OpportunityReport(**page.model_dump(), **meta)


def get_market_size(
    snapshots: dict[str, Snapshot], query: SizingRequest,
) -> (SizingReport | CompetitionReport | BrandReport | EnvironmentReport | PortfolioReport | ContributionReport | PortfolioPlanReport
      | BrandPerformanceReport | CompetitorProfileReport | BrandRiskReport | StrategyReport
      | PricingLadderReport | OpportunityReport | PromotionReport | LineReport):
    snapshot = snapshots.get(query.category_code)
    if not snapshot or snapshot.scope.category_code != query.category_code:
        raise RoutingError("请指定已授权的品类。")
    window = SizingFilter(week=query.week, weeks=4 if query.view == "promotion_plan" else query.weeks,
                          compare_week=query.compare_week)
    study = read_market_study(snapshot, window, version=query.version)
    if query.channel and query.channel not in study.channels:
        raise RoutingError("周表未发布指定渠道。")
    if query.view == "competition":
        return competition_report(study, CompetitionInput.model_validate(query.model_dump(exclude={"brand", "rules"})))
    if query.view == "opportunity":
        return _opportunity_report(study, query)
    if query.view == "pricing_ladder":
        authorize_trial(snapshot, study, query)
        data = read_pricing_ladder(snapshot, study, channel=query.channel, brand=query.brand,
                                  compare_channel=query.compare_channel)
        return pricing_ladder_report(data, PricingInput.model_validate(query.model_dump(exclude={"rules"})))
    if query.view == "promotion_plan":
        if query.promotion_selection:
            return selection_report(select_candidates(snapshot, study, query.channel, query.promotion_selection), query)
        return promotion_report(read_promotion_plan(snapshot, study, query.channel, query.promotion_brief), query)
    if query.view in ("competitor_profile", "competitor_strategy"):
        data = read_competitor_profile(snapshot, study, window, brand=query.brand,
                                       market=query.market, channel=query.channel)
        prior_query = OperatingInput.model_validate(query.model_dump(exclude={"rules"}))
        if query.view == "competitor_strategy":
            return competitor_strategy_report(read_competitor_strategy(snapshot, study, data), prior_query)
        return competitor_profile_report(data, prior_query, study)
    if query.view == "brand_performance":
        result = read_brand_performance(snapshot, study, query.brand, market=query.market, channel=query.channel)
        return brand_performance_report(result, OperatingInput.model_validate(query.model_dump(exclude={"rules"})))
    if query.view == "brand_risk":
        brand = read_brand_performance(snapshot, study, query.brand, market=query.market, channel=query.channel)
        consumer = read_consumer_map(snapshot, window, version=study.market_map.version)
        environment = read_environment(snapshot, study, consumer, MarketSlice(market=query.market), channel=query.channel)
        risk = read_brand_risk(snapshot, study, brand, environment)
        args = query.model_dump(exclude={"rules"})
        if query.operating_goal:
            review = operating_review(brand, environment, risk, query.operating_goal)
            snapshot.check_current()
            return brand_risk_report(risk, ReviewInput.model_validate(args), review)
        return brand_risk_report(risk, OperatingInput.model_validate(args))
    selection = MarketSlice(market=query.market, fields=query.fields, operation=query.operation,
                            coverage=query.coverage)
    if query.view == "portfolio":
        portfolio = read_portfolio(snapshot, study, selection, brand=query.brand, channel=query.channel,
                                   brand_universe=False)
        if query.brand or query.portfolio_focus:
            detail = ContributionInput.model_validate(query.model_dump(exclude={"rules"}))
            return contribution_report(snapshot, study, portfolio, detail)
        return portfolio_report(portfolio, OperatingInput.model_validate(query.model_dump(exclude={"rules"})))
    if query.view == "portfolio_plan":
        sources = read_plan_sources(snapshot, study, market=query.market, channel=query.channel, brand=query.brand)
        # Build the independent BA-04 overview from the same frozen source. It
        # remains traceable even if no price partition can support a trial.
        detail = ContributionInput.model_validate({**query.model_dump(exclude={"portfolio_trial", "rules",
                                                                               "line_need", "line_band"}),
                                                   "view": "portfolio", "portfolio_focus": "overview"})
        basis = contribution_report(snapshot, study, sources.plan.business, detail)
        review = review_coverage(study, sources, basis.analysis_id, query.portfolio_trial)
        if query.line_need:
            from .need_supply import consider_line
            return consider_line(snapshot, query, study, sources, review)
        return describe_portfolio_plan(sources.plan, query, review)
    if query.brand:
        return _brand_report(study, query)
    if query.view == "environment":
        consumer = read_consumer_map(snapshot, window, version=study.market_map.version)
        environment_query = OperatingInput.model_validate(query.model_dump(exclude={"rules"}))
        return environment_report(read_environment(snapshot, study, consumer, selection, channel=query.channel),
                                  environment_query)
    members = market_members(study, selection)
    channels = []
    for result in channel_sizes(study, members):
        if query.channel and query.channel != result.channel:
            continue
        if query.period_comparison:
            comparison = comparison_page(study, members, result, query)
            channels.append(ChannelPage(**result.model_dump(), comparison=comparison,
                                        components=[row.current.observed for row in comparison.rows if row.current],
                                        component_count=comparison.component_count, next_offset=comparison.next_offset))
            continue
        rows = composition(study, members, result, query.dimension)
        stop = query.offset + query.limit
        if query.offset and query.offset >= len(rows):
            raise RoutingError("该页超出查询范围。")
        channels.append(ChannelPage(**result.model_dump(), components=rows[query.offset:stop],
                                    component_count=len(rows), next_offset=stop if stop < len(rows) else None))

    name = query.market or LABELS.get(query.category_code, query.category_code)
    summary = f"{name}所选范围含 {len(members)} 款，成交按观测渠道分别统计。"
    if query.period_comparison:
        summary = comparison_title(name, query, len(members), study.windows, channels)
    coverage = coverage_counts(members)
    data = SizingData(scope=snapshot.scope, version=snapshot.version, method_version=study.method_version,
                      summary=summary, edition=study.market_map.edition, band_basis=study.market_map.band_basis,
                      price_period=study.market_map.price_period, weekly_edition=study.weekly_edition,
                      windows=study.windows, selection=selection, coverage=coverage,
                      dimension=query.dimension, channels=channels)
    if query.period_comparison:
        identity = PeriodInput.model_validate(query.model_dump(include=set(PeriodInput.model_fields)))
        return SizingReport(**data.model_dump(), **comparison_report(data, identity))
    writer = Writer()
    for i, channel in enumerate(data.channels):
        current, growth = channel.current, channel.growth
        path = f"/channels/{i}"
        writer.add(channel.channel,
                   f"已观察销量 {_format(current.units)} 台，销额 {_format(current.revenue)} 元。"
                   f"有成交记录的机型 {current.observed_skus}/{coverage.members} 款，"
                   f"周记录 {current.observed_cells}/{current.expected_cells}。", path + "/current", "同渠道周成交",
                   "observed" if current.observed_cells else "coverage")
        if growth.matched_skus:
            writer.add(channel.channel + "两期对照",
                       f"使用两期每周量额均可用的 {growth.matched_skus} 款，"
                       f"销量增速 {_format(growth.units_pct)}%，销额增速 {_format(growth.revenue_pct)}%。",
                       path + "/growth", "同成员、同渠道等长窗口", "conditional")
        if channel.components:
            first = channel.components[0]
            writer.add(channel.channel + "当页首项",
                       f"{first.label}，已观察销额 {_format(first.revenue)} 元，"
                       f"占所选范围已观察销额 {_format(first.revenue_share_pct)}%。",
                       path + "/components/0", "同范围观察销额分母")
    if not data.channels:
        writer.gaps.append("正式周表内暂无授权渠道观察。")
    if data.channels and not any(channel.growth.matched_skus for channel in data.channels):
        writer.gaps.append("缺少两期连续可比成交，增速未知。")
    if query.dimension == "price_band" and data.price_period:
        writer.gaps.append(f"采用 {data.price_period} 发布的固定分界，按每个机型每周每渠道的成交均价分档。")
    ref = writer.add("地图覆盖", f"直接关联战场 {coverage.with_fields} 款，仅基础市场 {coverage.base_only} 款，"
                     f"未归属 {coverage.unassigned} 款，归属冲突 {coverage.conflicts} 款。",
                     "/coverage", "MR-03 授权成员", "coverage")
    current = "、".join(data.windows.current)
    previous = "、".join(data.windows.previous) or "未覆盖"
    windows_ref = writer.cite(f"本期 {current}，对比期 {previous}。", "/windows", "冻结业务周")
    questions = (
        answer("两个战场合起来怎么算？", "指定同市场两场并用 union，联集内同款每周每渠道仅计一次。", ref),
        answer("市场增速怎样保持可比？", "两期等长，每个渠道只用两期每周都具有销量与销额的同一组机型。", windows_ref),
        answer("这里的份额面向哪个范围？", "同渠道、同本期、同选择条件的授权机型观察量额为分母，缺记录留空。", ref),
    )
    # Keep the original MR-04 request signature for saved follow-ups.
    size_query = SizingInput.model_validate(query.model_dump(exclude={"view", "brand", "rules"}))
    meta = writer.finish(data, name + "市场容量与份额",
                         f"本期 {current}，对比期 {previous}。实际周成交按成员归集，未执行模型分摊。"
                         "观测渠道单列。池内观察量额与份额只适用于本次授权范围。",
                         "按市场和战场核对成交覆盖，再比较品牌或机型份额。", questions, size_query)
    return SizingReport(**data.model_dump(), **meta)
