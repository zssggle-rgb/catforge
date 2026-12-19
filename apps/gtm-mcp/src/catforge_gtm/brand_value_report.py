"""Read the brand value profile through the product value map tool's existing pages."""

from typing import Literal

from .brand_value import BrandProductValue, BrandValueEntry, BrandValueMember
from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .categories import RoutingError
from .semantic import Edition


class BrandValuePage(Record):
    question_id: Literal["PR-01"] = "PR-01"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    summary: Text
    brand: Text
    editions: dict[str, Edition]
    authorized_members: int
    unmapped: int
    unknown_series: int
    unknown_brand_count: int
    longitudinal_evidence: Literal["single_snapshot"] = "single_snapshot"
    values: tuple[BrandValueEntry, ...]
    members: tuple[BrandValueMember, ...]
    matches: int
    next_offset: int | None


class BrandValueReport(BrandValuePage, Presentation):
    pass


def describe_brand_value(data: BrandProductValue, query) -> BrandValueReport:
    entries = tuple(v for v in data.values if query.value_code in (None, v.definition.code))
    if query.value_code and not entries:
        raise RoutingError("该主品牌在授权品类内没有此价值的直接证据。")
    skus = set(entries[0].skus) if query.value_code else data.members.keys()
    rows = tuple(m for sku, m in data.members.items() if sku in skus) if query.view == "members" else entries
    if query.offset and query.offset >= len(rows):
        raise RoutingError("当前品牌页已超出范围。")
    end = query.offset + query.limit
    page = rows[query.offset:end]
    summary = (f"{data.brand}在所选品类的授权目录内有 {len(data.members)} 款，"
               f"{len(data.values)} 项有直接产品证据的价值。")
    result = BrandValuePage(
        version=data.version, scope=data.scope, summary=summary, brand=data.brand, editions=data.editions,
        authorized_members=len(data.members), unmapped=len(data.unmapped_skus),
        unknown_series=len(data.unknown_series_skus), unknown_brand_count=data.unknown_brand_count,
        values=page if query.view != "members" else (), members=page if query.view == "members" else (),
        matches=len(rows), next_offset=end if end < len(rows) else None)
    w = Writer()
    coverage = f"{len(data.unmapped_skus)} 款价值待核，{len(data.unknown_series_skus)} 款系列待核。"
    ref = w.add("主品牌授权覆盖", summary + coverage, "/authorized_members", "主品牌登记和 PR-03 映射", "coverage")
    for i, value in enumerate(result.values):
        detail = (f"{len(value.skus)} 款提供直接证据，{len(value.series)} 个已确认系列，"
                  f"{len(value.unknown_series_skus)} 款系列待核。")
        if value.solutions:
            detail += "可查看" + "、".join(s.name for s in value.solutions[:3]) + "等方案原文。"
        w.add(value.definition.title, detail, f"/values/{i}", "同版 PR-03 方案与本款标称", "conditional")
    for i, row in enumerate(result.members):
        w.add(row.member.market.model, f"{len(row.member.values)} 项价值已关联，"
              f"系列为{row.series.name or '待核'}。", f"/members/{i}", "机型和直接证据")
    w.gaps.append("当前只观察一个授权品类和冻结快照。品牌持续性、跨品类一致性和消费者品牌认知需补证。")
    source = w.cite(w.gaps[0], "/longitudinal_evidence", "当前快照覆盖")
    questions = (
        answer("如何查看某一价值的产品依据？", "按价值编码查成员，沿同款原文、方案节点和问题记录复核。", ref),
        answer("哪些产品可用来判断跨系列共同价值？", "只使用已确认同款系列登记，并保留系列待核款。", ref),
        answer("这些价值在历史上是否持续？", w.gaps[0], source),
    )
    meta = w.finish(result, "品牌产品价值画像", "同品类内的价值覆盖与产品方案。",
                    w.gaps[0], questions, query.model_copy(update={"brand": data.brand}))
    return BrandValueReport(**result.model_dump(), **meta)
