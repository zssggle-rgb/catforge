"""CR-04 paged results on the existing PR-03 tool."""

from .battlefield_strength import StrengthMap
from .brief import Options, Presentation, Writer, answer
from .catalog import Text
from .categories import RoutingError


class StrengthPage(StrengthMap):
    summary: Text
    total_battlefields: int
    next_offset: int | None


class StrengthReport(StrengthPage, Presentation):
    pass


LABELS = {"own_overrepresented": "我品销额份额高于本场基线",
          "competitor_overrepresented": "我品销额份额低于本场基线",
          "own_not_observed": "价带内未观察到我品有效成交",
          "competitor_not_observed": "价带内未观察到竞品有效成交"}


def strength_report(data: StrengthMap, query: Options, *, field: str | None, offset: int, limit: int) -> StrengthReport:
    matched = tuple(r for r in data.battlefields if not field or r.code == field)
    if field and not matched:
        raise RoutingError("未找到指定授权战场。")
    if offset and offset >= len(matched):
        raise RoutingError("超出查询范围，请重新获取起始页。")
    stop = offset + limit
    rows = matched[offset:stop]
    summary = (f"所选基础市场范围有 {data.coverage.members} 款，{data.coverage.with_fields} 款关联战场。"
               f"本次匹配 {len(matched)} 个战场，当页显示 {len(rows)} 个。")
    page = StrengthPage(**data.model_dump(exclude={"battlefields"}), battlefields=rows, summary=summary,
                        total_battlefields=len(matched), next_offset=stop if stop < len(matched) else None)
    w = Writer()
    ref = w.add("覆盖与交集", summary + f"{data.coverage.base_only} 款只有基础市场，"
                f"{data.value_review_missing} 款缺通用价值审阅。", "/coverage", "MR-03 战场与 PR-03 价值", "coverage")
    for i, row in enumerate(rows):
        for j, channel in enumerate(row.channels):
            for k, cell in enumerate(channel.price_cells):
                if cell.position not in LABELS:
                    continue
                detail = (f"{cell.band}，{LABELS[cell.position]}。我品 {len(cell.own_skus)} 款，"
                          f"竞品 {len(cell.competitor_skus)} 款有可分档成交。")
                w.add(row.name + " · " + channel.channel, detail, f"/battlefields/{i}/channels/{j}/price_cells/{k}",
                      "同战场、同渠道价带成交", "conditional")
    questions = (
        answer("怎样判断相对强弱位置？", "价带内双方各至少三款有可分档成交，"
               "且我品销额份额相对本场同渠道基线差达到五个百分点时，才标记相对强弱。", ref),
        answer("未观察到我品就表示需要新增产品吗？", "该状态只表示本窗口和渠道内无有效价带成交记录。"
               "需要继续核对已售机型、选购条件及实际需求。", ref),
        answer("怎样回查同价值下的不同产品方案？", "展开价带内价值关联和有战场题目证据的方案，按同版 SKU 到产品价值地图回查原文。"
               "名称相同仍要逐款核对条件。", ref),
    )
    w.gaps.append("未定价、未见价值和引用待核各自保留。重叠战场和价值的成交量额不能相加。")
    fields = w.finish(page, "战场强弱与产品布局", "观察周 " + "、".join(page.windows.current),
                      "优先核对小样本之外的相对强弱及同价值的双方方案。", questions, query)
    return StrengthReport(**page.model_dump(), **fields)
