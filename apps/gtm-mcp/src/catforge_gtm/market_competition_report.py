"""Expose market competition through the existing market size tool."""

from typing import TYPE_CHECKING, Literal

from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .categories import RoutingError
from .market_competition import CLOSE_RATIO, BattlefieldCompetition, battlefield_competition
from .market_size import (CoverageCounts, MarketStudy, Windows, battlefield_intersections, coverage_counts,
                          market_members)
from .retail import WeeklyEdition
from .semantic import Edition

if TYPE_CHECKING:
    from .market_size_report import CompetitionInput


class FieldIntersection(Record):
    left: Text
    right: Text
    members: int


class CompetitionData(Record):
    question_id: Literal["CR-03"] = "CR-03"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    edition: Edition
    weekly_edition: WeeklyEdition
    windows: Windows
    coverage: CoverageCounts
    intersections: tuple[FieldIntersection, ...]
    total_battlefields: int
    battlefields: tuple[BattlefieldCompetition, ...]
    next_offset: int | None
    summary: Text


class CompetitionReport(CompetitionData, Presentation):
    pass


CHANGE = {"closer": "头部份额更接近", "less_close": "头部份额分化", "mixed": "两项变化方向不一",
          "stable": "头部接近程度持平", "unavailable": "可比变化未知"}


def competition_report(study: MarketStudy, query: "CompetitionInput") -> CompetitionReport:
    members = market_members(study, query)
    coverage = coverage_counts(members)
    field_ids = [(market.name, field.code)
                 for market in study.market_map.markets if not query.market or query.market == market.name
                 for field in market.fields if not query.fields or field.code in query.fields]
    if query.offset and query.offset >= len(field_ids):
        raise RoutingError("该页超出战场范围。")
    end = query.offset + query.limit
    rows = tuple(battlefield_competition(study, market=market, field=field, channel=query.channel)
                 for market, field in field_ids[query.offset:end])
    summary = (f"所选范围含 {coverage.members} 款，其中 {coverage.with_fields} 款关联战场，"
               f"合计 {len(field_ids)} 个战场。品牌份额和竞争强度按观察渠道分别计算。")
    intersections = tuple(FieldIntersection(left=left, right=right, members=count)
                          for (left, right), count in battlefield_intersections(members).items())
    data = CompetitionData(scope=ProductScope(**study.market_map.scope.model_dump(
        include=set(ProductScope.model_fields))), version=study.market_map.version, edition=study.market_map.edition,
        weekly_edition=study.weekly_edition, windows=study.windows, coverage=coverage,
        intersections=intersections, total_battlefields=len(field_ids), battlefields=rows,
        next_offset=end if end < len(field_ids) else None, summary=summary)
    writer = Writer()
    coverage_ref = writer.add("战场覆盖", f"{coverage.with_multiple_fields} 款属于多个战场，"
                              f"{coverage.base_only} 款仅有基础市场。未归属 {coverage.unassigned} 款，"
                              f"归属冲突 {coverage.conflicts} 款。", "/coverage", "MR-03 成员与交集", "coverage")
    for index, field in enumerate(rows):
        for number, channel in enumerate(field.channels):
            current = channel.current
            label = f"{field.battlefield} · {channel.channel_size.channel}"
            leaders = "、".join(current.leading_brands)
            if leaders:
                share = next(b.revenue_share_pct for b in channel.brands if b.key == current.leading_brands[0])
                detail = (f"观察销额领先 {leaders}（各 {share:.2f}%）。"
                          f"接近领先品牌 {len(current.close_rivals)} 家，集中度 {current.hhi:.1f}。")
            else:
                detail = "当前缺少可解释的品牌销额和分母，领先及集中度未知。"
            detail += f"同成员对照覆盖 {channel.comparable.skus} 款，{CHANGE[channel.comparable.change]}。"
            writer.add(label, detail, f"/battlefields/{index}/channels/{number}", "MR-04 同渠道战场销额",
                       "conditional" if leaders else "coverage")
    context = (f"本期 {'、'.join(data.windows.current)}，对比期 {'、'.join(data.windows.previous) or '未覆盖'}。"
               "各战场成交可重叠，渠道与战场份额各按本范围解释。")
    writer.gaps.append("集中度按可见销额计算。渠道间成交及跨战场份额不加总。")
    questions = (
        answer("怎样判断品牌表现接近？",
               f"以每个战场、同渠道的销额份额为准，达到领先份额的 {CLOSE_RATIO:.0%} 且低于领先份额列为接近对手。"
               "同份额的领先品牌全部并列。", coverage_ref),
        answer("怎样比较前后竞争强度？",
               "用同渠道两期每周量额均可见的机型，比较头部份额差以及接近品牌数。"
               "比较结果描述观察到的份额变化。", coverage_ref),
        answer("战场的份额可以合计吗？",
               "同一机型可能进入多个战场。扩大所选范围时，先去重机型，再核对同渠道、同期间的成交分母。", coverage_ref),
    )
    fields = writer.finish(data, "价值战场竞争格局", context, "先查领先者和接近对手，再看可比覆盖与份额变化。",
                           questions, query)
    return CompetitionReport(**data.model_dump(), **fields)
