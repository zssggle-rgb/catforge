"""Local-only service entry point. Authentication and data selection are server-owned."""

import argparse
import os
from pathlib import Path

import uvicorn
from mcp import types
from pydantic import TypeAdapter

from .battlefield_strength_report import StrengthReport
from .brand_performance_report import BrandPerformanceReport
from .brand_report import BrandReport as BrandAudienceReport
from .brand_report import BrandRequest, brand_profiles_available, get_brand_profile
from .brand_risk_report import BrandRiskReport
from .business_performance import BusinessReport
from .manager_decision import ManagerDecision
from .categories import MONITOR, ExpertMonitorRequest, MonitorResult, SubjectMatches, expert_monitor
from .competitive_comparison import CompetitiveReport
from .competitor_dynamics import DynamicsReport
from .competitor_profile import CompetitorProfileReport
from .competitor_strategy import StrategyReport
from .consumer_map_report import ConsumerMapReport, ConsumerMapRequest, CoverageReport, LayoutReport, consumer_map_handler
from .expert_dispatch import CategoryImpact, CategoryPair, CategoryPerformance, CategoryProfile, endpoint
from .identity import Selection
from .impact_report import ChoiceReport, OwnCompetitorReport, RankingReport
from .manager_brief import ManagerBrief
from .research import ResearchBrief
from .iteration_plan import IterationReport
from .market import available as market_available
from .market_competition_report import CompetitionReport
from .market_environment_report import EnvironmentReport
from .market_report import MarketReport, MarketRequest, PositionReport, SpaceReport, get_market_map
from .market_size import sizing_available
from .market_size_report import BrandReport, OpportunityReport, SizingReport, SizingRequest, get_market_size
from .need_choice import ChoiceReport as NeedChoiceReport
from .need_choice import LineReport
from .new_product_report import NewProductReport
from .portfolio_plan_report import PortfolioPlanReport
from .portfolio_report import ContributionReport, PortfolioReport
from .price_adjustment_report import PriceReport
from .pricing_ladder_report import PricingLadderReport
from .product_diagnosis import DiagnosisBrief, DiagnosisReport
from .product_value import value_map_available
from .product_value_report import BrandCapabilityReport, BrandValueReport, ValueMapReport, ValueMapRequest, get_product_value_map
from .promotion_report import PromotionReport
from .products import ProductReport
from .profile import (
    BenchmarkReport, CampaignReport, ContentScriptReport, DemandReport, MessageReport, ProfileReport,
    PurchaseDecisionReport,
)
from .release import Snapshot, load_collection
from .sample import sample
from .transport import create_app

TOOL = types.Tool(
    name="analyze_new_competitor_impact",
    description="传 own 查询一款我品的竞品，或传 competitor 反查一款竞品涉及哪些我品。"
                "问谁争顾客、选购关系或榜单时传 view=both,compact=true,plan=true,prompt=本轮完整原问，收到选项仅回复 PICK 三个序号。"
                "竞品冲击、是否抢量或跟价用 view=dynamics, compact=true, focus=impact（价差用prices）, plan=true。被问到的我品完整型号放在 own_skus 数组，不能填own。收到内部选项只回复PICK方案。",
    inputSchema=CategoryImpact.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(
        ChoiceReport | RankingReport | OwnCompetitorReport | DynamicsReport | ManagerDecision | ManagerBrief | ResearchBrief | Selection).json_schema(mode="serialization")},
    annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False),
)


PERFORMANCE = types.Tool(
    name="analyze_key_product_performance",
    description="复盘我品近期成交、渠道变化、卖点与同门差异。使用 own 指定我品，不接受 keyword。"
                "指定 view=business_performance 及 compact=true 查单款近四周和近十三周量价、渠道及店铺报价。"
                "经营、反弹、掉量、少卖多少、经验能否复制、价格位置用 view=business_performance,compact=true,focus 选 review/recovery/units/revenue/learning/prices，plan=true。收到内部选项只回复PICK方案。多款合看用other_own，指定竞品用reference_model。深度原因诊断用view=diagnosis。"
                "冰箱可传 own=品牌加容量简称、lookup=model。多款时由用户选择。"
                "view=price_adjustment 按指定渠道试算上调、维持、下调和恢复门槛。",
    inputSchema=CategoryPerformance.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(
        ProductReport | BusinessReport | DiagnosisReport | DiagnosisBrief | PriceReport | ManagerDecision | ManagerBrief | Selection).json_schema(mode="serialization")},
    annotations=TOOL.annotations,
)
PAIR = types.Tool(
    name="compare_products",
    description="指定我品和竞品，对照产品配置、卖点和同周同渠道的成交量价。"
                "选购、条件与双品经营合问传 view=competitive_comparison,compact=true,plan=true,prompt=本轮完整原问。收到选项仅回复 PICK 三个序号。"
                "view=iteration_plan 指定渠道，查看冰箱迭代候选及样机验收条件。",
    inputSchema=CategoryPair.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(
        ProductReport | CompetitiveReport | IterationReport | ManagerBrief | ResearchBrief | Selection).json_schema(mode="serialization")},
    annotations=TOOL.annotations,
)
PROFILE = types.Tool(
    name="get_sku_profile",
    description="必填 sku，接受我品或竞品编码、品牌加型号或冰箱简称。智能体传 compact=true。follow_up 限原机型和版本的推荐原题。默认 product_definition 查厂家定位、价值、卖点与配置。"
                "为谁解决什么问题、客群、使用场景、任务、关注点、标准及本款回应请指定 profile_type=consumer_demand。"
                "这两种画像用 compact=true,plan=true,prompt=本轮完整原问，收到选项仅回复 PICK 三个序号。"
                "冰箱同档配置及安装条件对照请指定 profile_type=product_benchmark 和已发布渠道。"
                "用 purchase_decision 查入选与比较假设、可核验的消费者自述及具名取舍记录。"
                "卖点调整方案用 message_strategy，宣传方案用 campaign_plan，内容脚本用 content_script。"
                "同题核现款与改款补位用 message_strategy 加 need_choice，不必先指定对标款。",
    inputSchema=CategoryProfile.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(
        ProfileReport | DemandReport | BenchmarkReport | PurchaseDecisionReport | MessageReport | CampaignReport
        | ContentScriptReport | NeedChoiceReport | ManagerBrief | ResearchBrief | Selection).json_schema(mode="serialization")},
    annotations=TOOL.annotations)


MARKET = types.Tool(
    name="get_market_map",
    description="指定 category_code 查询授权基础市场、规格及价格带、价值战场和选购问题。"
                "可查两战场交并差集或单款反查。view=position 查看单款容量、份额和排位。"
                "position_comparison=true 比较两期同款与观察位置。view=space、space_assessment=true 核对同档销量份额和条件增量。",
    inputSchema=MarketRequest.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(MarketReport | PositionReport | SpaceReport | Selection).json_schema(
        mode="serialization")},
    annotations=TOOL.annotations)

MARKET_SIZE = types.Tool(
    name="get_market_size",
    description="按品类、基础市场、价值战场和观察渠道计算授权范围周成交、可比增速及品牌、机型或价带份额。"
                "跨战场用集合运算去重，量额按本期同渠道观察值计算。"
                "view=competition 查看战场竞争格局。提供 brand 主品牌名返回品牌市场地位与排位。"
                "brand_landscape=true 全图核对主力、强弱和同渠道品类基线。"
                "view=opportunity 筛查品牌增长空间，opportunity_review=true 核对同款变化与反例。"
                "view=environment 查看市场、需求关联货品、竞争格局和本品的同期变化。"
                "view=competitor_profile 查看该竞争品牌在本品类的人群、价值与布局。"
                "view=portfolio 用 brand 限定授权本品的主品牌，portfolio_focus 按增减量额、系列、新老款或换档核对贡献。"
                "view=portfolio_plan 查看单渠道本品分工、缺档和替换验证条件。"
                "view=brand_performance 指定 brand 查看分渠道品牌量价、份额和贡献。"
                "view=brand_risk 指定 brand 查看单款贡献集中度、持续失份额和增长机会。"
                "经营复盘可附 operating_goal=units 或 revenue 核对组内与全品牌拖累，不能据此发起促销。"
                "view=competitor_strategy 查看竞争品牌同成员成交变化与可核动作。"
                "view=pricing_ladder 查看冰箱单周成交价带、系列价差与渠道关系。"
                "view=promotion_plan 按单个渠道和促销简报试算活动价和投入条件。"
                "同题核全线与补位用 portfolio_plan 加 line_need，可给 line_band。",
    inputSchema=SizingRequest.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(
        SizingReport | CompetitionReport | BrandReport | EnvironmentReport | PortfolioReport | PortfolioPlanReport
        | BrandPerformanceReport | CompetitorProfileReport | BrandRiskReport | StrategyReport | PricingLadderReport
        | OpportunityReport | PromotionReport | ContributionReport | LineReport
    ).json_schema(mode="serialization")},
    annotations=TOOL.annotations)

VALUE_MAP = types.Tool(
    name="get_product_value_map",
    description="按授权品类查询产品价值地图，按 value_code 查询同一价值的产品方案或机型原文，"
                "并读取 MR-04 同周同渠道的可观察成交规模。重叠方案及价值不能相加。"
                "传 brand 查询品牌产品价值画像。"
                "传 view=capabilities、brand 和 channel 查询品牌同档能力。"
                "view=battlefield_strength 对照同战场、同渠道价带的我品和竞品布局。"
                "view=new_product 按市场和渠道查询冰箱新品定义候选。",
    inputSchema=ValueMapRequest.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(
        ValueMapReport | BrandValueReport | BrandCapabilityReport | StrengthReport | NewProductReport
    ).json_schema(mode="serialization")},
    annotations=TOOL.annotations)

CONSUMER_MAP = types.Tool(
    name="get_consumer_map",
    description="按已授权品类查询消费者洞察地图、机型、分组交集和同渠道周成交。"
                "传 view=layout 和 channel 直接查同渠道的产品布局与价值覆盖。"
                "view=demand_coverage 按同一选购问题查客群、场景对应的成交与本品及对手回应，未指定渠道时分列。",
    inputSchema=ConsumerMapRequest.model_json_schema(),
    outputSchema={"type": "object", **TypeAdapter(
        ConsumerMapReport | LayoutReport | CoverageReport).json_schema(mode="serialization")},
    annotations=TOOL.annotations)

BRAND = types.Tool(
    name="get_brand_profile",
    description="按已授权品类和准确品牌读取品牌画像。consumer_audience 返回人群、共同任务、关注点和机型明细。"
                "joint=true 在同版核品牌价值相关款成交和市场优先级，compare_brand 指定一个授权对手。",
    inputSchema=BrandRequest.model_json_schema(),
    outputSchema=BrandAudienceReport.model_json_schema(mode="serialization"), annotations=TOOL.annotations)


def application(snapshot: Snapshot, token: str, *, developer_grant: Path | None = None):
    from .category_pack import configured
    handlers = {}
    snapshots = configured({snapshot.scope.category_code: snapshot})
    snapshot = snapshots[snapshot.scope.category_code]
    if snapshot.rankings or snapshot.choices:
        handlers[TOOL.name] = endpoint(TOOL, CategoryImpact, snapshots)
    if snapshot.catalog.grant.evidence:
        handlers[PERFORMANCE.name] = endpoint(PERFORMANCE, CategoryPerformance, snapshots)
        if snapshot.catalog.grant.competitors:
            handlers[PAIR.name] = endpoint(PAIR, CategoryPair, snapshots)
        if snapshot.catalog.grant.own:
            handlers[PROFILE.name] = endpoint(PROFILE, CategoryProfile, snapshots)
    if market_available(snapshot):
        handlers[MARKET.name] = MARKET, MarketRequest, lambda q: get_market_map(
            {snapshot.scope.category_code: snapshot}, q)
    if sizing_available(snapshot):
        handlers[MARKET_SIZE.name] = MARKET_SIZE, SizingRequest, lambda q: get_market_size(
            {snapshot.scope.category_code: snapshot}, q)
        handlers[CONSUMER_MAP.name] = CONSUMER_MAP, ConsumerMapRequest, consumer_map_handler(
            {snapshot.scope.category_code: snapshot})
    if brand_profiles_available(snapshot):
        handlers[BRAND.name] = BRAND, BrandRequest, lambda q: get_brand_profile(
            {snapshot.scope.category_code: snapshot}, q)
    if value_map_available(snapshot):
        handlers[VALUE_MAP.name] = VALUE_MAP, ValueMapRequest, lambda q: get_product_value_map(
            {snapshot.scope.category_code: snapshot}, q)
    if not handlers:
        raise ValueError("当前快照没有可授权的分析工具")
    return create_app(token, workflows=handlers, check_current=snapshot.check_current, developer_grant=developer_grant)


def _worker_meta(snapshots, result):
    """Private, read-only supplement. Never extend diagnosis participants or public responses."""
    if not isinstance(result, DiagnosisReport) or result.decision_inputs is None:
        return None
    from .discovery_cohort import discovery_cohorts
    snap = snapshots.get(result.scope.category_code)
    if not snap or snap.scope != result.scope or snap.version != result.version:
        return None
    try:
        rows = discovery_cohorts(snap, result.own.identity.sku, result.decision_inputs)
    except (ValueError, PermissionError, KeyError, StopIteration):
        return None
    return {"catforge/cohorts": [row.model_dump(mode="json") for row in rows]}


def collection_application(snapshots: dict[str, Snapshot], token: str, *, developer_grant: Path | None = None,
                           worker_cohorts: bool = False):
    from .category_pack import configured
    snapshots = configured(snapshots)
    if len(snapshots) == 1:
        return application(next(iter(snapshots.values())), token, developer_grant=developer_grant)

    def check_current():
        for snapshot in snapshots.values():
            snapshot.check_current()

    overview = types.Tool(
        name=MONITOR, description="不传参列出已开放品类。传 category_code 查询授权机型、分渠道周销量、销额和成交均价。"
                                  "可按编码或完整型号查询单款。own 表示本品，in_pool 表示价格监控池成员。",
        inputSchema=ExpertMonitorRequest.model_json_schema(), annotations=TOOL.annotations,
        outputSchema={"type": "object", **TypeAdapter(
            MonitorResult | SubjectMatches).json_schema(mode="serialization")})
    handlers = {
        TOOL.name: endpoint(TOOL, CategoryImpact, snapshots),
        PERFORMANCE.name: endpoint(PERFORMANCE, CategoryPerformance, snapshots),
        PAIR.name: endpoint(PAIR, CategoryPair, snapshots),
        PROFILE.name: endpoint(PROFILE, CategoryProfile, snapshots),
    }
    if any(map(market_available, snapshots.values())):
        handlers[MARKET.name] = MARKET, MarketRequest, lambda q: get_market_map(snapshots, q)
    if any(map(sizing_available, snapshots.values())):
        handlers[MARKET_SIZE.name] = MARKET_SIZE, SizingRequest, lambda q: get_market_size(snapshots, q)
        handlers[CONSUMER_MAP.name] = CONSUMER_MAP, ConsumerMapRequest, consumer_map_handler(snapshots)
    if any(map(brand_profiles_available, snapshots.values())):
        handlers[BRAND.name] = BRAND, BrandRequest, lambda q: get_brand_profile(snapshots, q)
    if any(map(value_map_available, snapshots.values())):
        handlers[VALUE_MAP.name] = VALUE_MAP, ValueMapRequest, lambda q: get_product_value_map(snapshots, q)
    handlers[MONITOR] = overview, ExpertMonitorRequest, lambda q: expert_monitor(snapshots, q)
    return create_app(token, workflows=handlers, check_current=check_current, developer_grant=developer_grant,
                      private_meta=(lambda result: _worker_meta(snapshots, result))
                      if worker_cohorts and not developer_grant else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--sample", action="store_true")
    source.add_argument("--release", type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--public-api", choices=("1.2", "1.3"), default=os.getenv("CATFORGE_PUBLIC_API"),
                        help="仅公开四个工具，指定最高业务版本。未指定时使用独立专家入口。")
    args = parser.parse_args()
    if args.public_api not in (None, "1.2", "1.3"):
        parser.error("不支持的对外版本")
    if args.release and args.port == 8765 and args.public_api is None:
        # A bundle-only upgrade must never expose the private agent registry.
        args.public_api = "1.2"
    if args.public_api and args.sample:
        parser.error("对外接口需要发布清单")
    token = os.environ.get("CATFORGE_GTM_TOKEN")
    if not token and os.environ.get("CREDENTIALS_DIRECTORY"):
        token = (Path(os.environ["CREDENTIALS_DIRECTORY"]) / "gtm-token").read_text().strip()
    if not token:
        parser.error("请设置 CATFORGE_GTM_TOKEN")
    developer = os.environ.get("CATFORGE_GTM_DEVELOPER_GRANT")
    try:
        if args.sample:
            app = application(sample(), token)
        else:
            snapshots = load_collection(args.release)
            grant = Path(developer) if developer else None
            if args.public_api:
                from .public_api import public_application
                app = public_application(snapshots, token, developer_grant=grant, enable_experts=args.public_api == "1.3")
            else:
                app = collection_application(snapshots, token, developer_grant=grant,
                                             worker_cohorts=os.environ.get("CATFORGE_WORKER_COHORTS") == "1")
    except (ValueError, OSError, TypeError, KeyError):
        parser.error("无法载入已授权数据，请核对发布清单、凭据和图包")
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)


if __name__ == "__main__":
    main()
