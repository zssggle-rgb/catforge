"""Versioned access to the same brand research used by the batch program."""

from typing import Literal

from pydantic import Field, model_validator

from .brand_audience import BrandAudience, read_brand_audience
from .brief import Options, Presentation, Writer, answer
from .catalog import Record, Text, require
from .categories import LABELS, RoutingError
from .release import Snapshot


class BrandRequest(Options):
    category_code: Text = Field(max_length=64)
    brand: Text = Field(max_length=256)
    profile_type: Literal["consumer_audience"] = "consumer_audience"
    version: Text | None = None
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=20, strict=True)

    @model_validator(mode="after")
    def paging(self):
        require(not self.offset or self.version, "翻页须传原版本")
        return self


class BrandPage(BrandAudience):
    total_skus: int
    total_local_audiences: int
    offset: int
    next_offset: int | None


class BrandData(Record):
    version: Text
    summary: Text
    brand_audience: BrandPage

    @property
    def scope(self):
        return self.brand_audience.scope


class BrandReport(BrandData, Presentation):
    pass


def brand_profiles_available(snapshot: Snapshot) -> bool:
    return bool(snapshot.catalog.grant.evidence and snapshot.catalog.grant.own
                and "battlefield" in snapshot.knowledge.versions)


def get_brand_profile(snapshots: dict[str, Snapshot], query: BrandRequest) -> BrandReport:
    snapshot = snapshots.get(query.category_code)
    if not snapshot or not brand_profiles_available(snapshot):
        raise RoutingError("请指定已有品牌画像权限的品类。")
    profile = read_brand_audience(snapshot, query.brand, version=query.version)
    start, stop = query.offset, query.offset + query.limit
    total = len(profile.members)
    if start >= total:
        raise RoutingError("该页超出查询范围。")
    skus = tuple(profile.members)[start:stop]
    selected = set(skus)
    groups = tuple(group.model_copy(update={"cases": tuple(c for c in group.cases if c.sku in selected)})
                   for group in profile.audiences)
    page = BrandPage(**profile.model_dump(exclude={"members", "audiences", "local_audiences"}),
                     members={sku: profile.members[sku] for sku in skus}, audiences=groups,
                     local_audiences=[case for case in profile.local_audiences if case.sku in selected],
                     total_skus=total, total_local_audiences=len(profile.local_audiences),
                     offset=start, next_offset=stop if stop < total else None)
    w = Writer()
    missing = len(profile.no_common_audience_skus)
    summary = f"{profile.brand}在本品类有 {total} 款授权机型，{total - missing} 款有通用客群依据。"
    coverage = f"{missing} 款缺通用客群依据，{len(profile.no_question_skus)} 款缺选购问题。"
    ref = w.add("资料覆盖", coverage, "/brand_audience/no_common_audience_skus", "授权机型和同题人群关系", "coverage")
    groups_ref = w.cite("通用客群标签可重叠。同一型号可出现在多个客群。", "/brand_audience/audiences",
                        "逐客群的去重机型名单")
    for i, group in enumerate(page.audiences):
        w.add(group.audience.name, profile.describe_audience(group), f"/brand_audience/audiences/{i}",
              "同题客群、任务和关注点", "conditional")
    if missing:
        w.gaps.append(coverage)
    w.gaps.append("实际购买者构成待独立调查。")
    boundary = w.cite(w.gaps[-1], "/brand_audience/buyer_profile_status", "资料范围")
    questions = [
        answer("哪些型号缺少可归类的客群依据？", coverage + "可按页核对这些完整型号及已有原文。", ref),
        answer("能把各客群覆盖的机型数相加吗？", "同一款可以关联多个人群。看合计时按授权机型去重。", groups_ref),
        answer("这些客群可以代表实际买家吗？", "当前只有产品面向的人群资料，实际买家构成待独立调查。", boundary),
    ]
    data = BrandData(version=profile.version, summary=summary, brand_audience=page)
    category = LABELS.get(query.category_code, query.category_code)
    title = f"{profile.brand} · {category}服务人群画像"
    ctx = f"全品牌汇总与当前第 {start + 1} 至 {start + len(skus)} 款明细。"
    meta = w.finish(data, title, ctx, "按本款选购问题复核具体型号的依据。", questions,
                    query.model_copy(update={"brand": profile.brand}))
    return BrandReport(**data.model_dump(), **meta)
