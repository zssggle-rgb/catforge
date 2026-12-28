"""External 1.2 inputs stay independent of the private agent's growing toolset."""
from typing import Literal

from mcp import types
from pydantic import Field, TypeAdapter

from .brief import Options
from .catalog import Query, Record, Text, require
from .categories import MONITOR, MonitorFields, MonitorResult, RoutingError, monitor, query_access, select
from .impact_report import ChoiceReport, ImpactRequest, RankingReport, explain_impact
from .products import PairInput, PairRequest, PerformanceRequest, ProductReport, ProductRequest, compare, performance

IMPACT = "analyze_new_competitor_impact"
SINGLE = "analyze_key_product_performance"
PAIR = "compare_products"
READ_ONLY = types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)


class Category(Record):
    category_code: Text | None = Field(default=None, max_length=64,
                                       description="品类代码。可先用 query_monitored_products 列出当前可用范围。")


class MonitorRequest(MonitorFields, Category):
    pass


class CategoryImpact(Query, Options, Category):
    view: Literal["auto", "choices", "rankings", "both"] = Field(
        default="auto",
        description="auto 优先查选购图。choices 只查选购，rankings 只查原榜，both 分列两种口径。top_n 只影响原榜。")


class CategoryPerformance(ProductRequest, Category):
    sibling: Text | None = Field(default=None, max_length=256, description="可选的同门我品，使用相同查找方式")


class CategoryPair(PairInput, Category):
    pass


def legacy(snapshots):
    def run(query, base, execute):
        snap = select(query_access(snapshots) if base is ImpactRequest else snapshots, query)
        original = base.model_validate(query.model_dump(exclude={"category_code"}))
        if base is PerformanceRequest:
            # The newer single-product workflow can resolve aliases. 1.2 required an exact match.
            require(snap.catalog.matching(original.selector(original.own)), "未匹配我品")
        return execute(snap, original)

    def monitored(query):
        if query.category_code and query.category_code not in snapshots:
            raise RoutingError("该品类未开放。")
        return monitor(snapshots, query)

    def spec(name, description, request, output, execute):
        tool = types.Tool(name=name, description=description, inputSchema=request.model_json_schema(),
                          outputSchema=output, annotations=READ_ONLY)
        return tool, request, execute

    suffix = " 可用 category_code 指定品类。"
    product = ProductReport.model_json_schema(mode="serialization")
    return {
        IMPACT: spec(IMPACT, "反查竞品与授权我品的双向选购关系、类型、购买条件和覆盖。可另查品牌原榜。适用新品及在售款。" + suffix,
                     CategoryImpact, {"type": "object", **TypeAdapter(ChoiceReport | RankingReport).json_schema(
                         mode="serialization")}, lambda q: run(q, ImpactRequest, explain_impact)),
        SINGLE: spec(SINGLE, "复盘我品近期成交、渠道变化、卖点与同门差异。" + suffix, CategoryPerformance,
                     product, lambda q: run(q, PerformanceRequest, performance)),
        PAIR: spec(PAIR, "指定我品和竞品，对照产品配置、卖点和同周同渠道的成交量价。" + suffix, CategoryPair,
                   product, lambda q: run(q, PairRequest, compare)),
        MONITOR: spec(MONITOR, "不传参列出已开放品类。传 category_code 查询授权机型、分渠道周销量、销额和成交均价。"
                      "可按编码或完整型号查询单款。own 表示本品，in_pool 表示价格监控池成员。",
                      MonitorRequest, MonitorResult.model_json_schema(mode="serialization"), monitored),
    }
