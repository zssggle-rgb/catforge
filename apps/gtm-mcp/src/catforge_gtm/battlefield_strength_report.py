"""CR-04 paged results on the existing PR-03 tool."""

from .battlefield_strength import StrengthMap
from .brief import Options, Presentation
from .catalog import Text
from .categories import RoutingError
from .market_size import MarketStudy
from .product_value import ProductValueMap
from .strength_brief import describe_strength
from .strength_review import PositionReview, contrast_price_cells


class StrengthPage(StrengthMap):
    summary: Text
    total_battlefields: int
    next_offset: int | None
    position_review: PositionReview


class StrengthReport(StrengthPage, Presentation):
    pass


def strength_report(data: StrengthMap, query: Options, *, field: str | None, offset: int, limit: int,
                    study: MarketStudy, values: ProductValueMap) -> StrengthReport:
    matched = tuple(r for r in data.battlefields if not field or r.code == field)
    if field and not matched:
        raise RoutingError("未找到指定授权战场。")
    if offset and offset >= len(matched):
        raise RoutingError("超出查询范围，请重新获取起始页。")
    review = contrast_price_cells(study, values, data, market=query.market, field=field, channel=query.channel)
    stop = offset + limit
    rows = matched[offset:stop]
    summary = (f"所选基础市场范围有 {data.coverage.members} 款，{data.coverage.with_fields} 款关联战场。"
               f"本次匹配 {len(matched)} 个战场，当页显示 {len(rows)} 个。")
    page = StrengthPage(**data.model_dump(exclude={"battlefields"}), battlefields=rows, summary=summary,
                        total_battlefields=len(matched), next_offset=stop if stop < len(matched) else None,
                        position_review=review)
    return StrengthReport(**page.model_dump(), **describe_strength(page, query))
