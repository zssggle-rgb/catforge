"""Versioned access to the same brand research used by the batch program."""

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator

from .brand_audience import AudienceCoverage, BrandAudience, TargetCoverage, read_brand_audience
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


class AudienceSignal(Record):
    code: Text
    name: Text
    coverage: int
    breadth: Literal["broad", "repeated", "single"]
    sku: Text
    model: Text
    question_node: Text
    local_audience: Text
    task: Text | None
    factor: Text
    shared_task: TargetCoverage | None
    shared_concern: TargetCoverage | None
    distinct_task: TargetCoverage | None
    distinct_concern: TargetCoverage | None


class AudienceFocus(Record):
    method_version: Literal["1.1"] = "1.1"
    overlap_skus: tuple[Text, ...]
    groups: tuple[AudienceSignal, ...]


def _example(group: AudienceCoverage):
    # Prefer an example of a widely supported task, then the most complete
    # same-question evidence. Never borrow another question's factor or task.
    support = {t.target.code: len(t.skus) for t in group.tasks}
    examples = ((c, t) for c in group.cases for t in (c.tasks or (None,)))

    def rank(pair):
        case, task = pair
        weight = max((support[tag.code] for tag in task.tags), default=0) if task else -1
        return -weight, not case.criteria, case.sku, case.question_node, case.audience.local

    return min(examples, key=rank)


def _signal(profile: BrandAudience, group: AudienceCoverage) -> AudienceSignal:
    case, task = _example(group)
    count = len(group.skus)
    # Even without one supporting model, a broad audience must retain multiple
    # models and a strict majority of the entire remaining authorized range.
    broad = count >= 3 and 2 * (count - 1) > len(profile.members) - 1

    def strongest(entries, shared, common):
        return min((e for e in entries if (e.target.code in shared) == common),
                   key=lambda e: (-len(e.skus), e.target.code), default=None)

    return AudienceSignal(
        code=group.audience.code, name=group.audience.name, coverage=count,
        breadth="broad" if broad else "repeated" if count > 1 else "single",
        sku=case.sku, model=profile.members[case.sku].product.model, question_node=case.question_node,
        local_audience=case.audience.local, task=task.name if task else None, factor=case.factor,
        shared_task=strongest(group.tasks, profile.shared_tasks, True),
        shared_concern=strongest(group.concerns, profile.shared_concerns, True),
        distinct_task=strongest(group.tasks, profile.shared_tasks, False),
        distinct_concern=strongest(group.concerns, profile.shared_concerns, False))


def _focus(profile: BrandAudience) -> AudienceFocus:
    counts = Counter(sku for group in profile.audiences for sku in group.skus)
    ordered = sorted(profile.audiences, key=lambda g: (-len(g.skus), g.audience.code))
    return AudienceFocus(overlap_skus=sorted(s for s, n in counts.items() if n > 1),
                         groups=tuple(_signal(profile, group) for group in ordered))


def _describe(row: AudienceSignal) -> str:
    label = {"broad": "主打候选，去掉任一支持款后仍有多款且过半",
             "repeated": "多款可覆盖", "single": "单款线索"}[row.breadth]
    task = f"任务是{row.task}" if row.task else "任务待补"
    detail = f"{row.coverage} 款，{label}。以 {row.model} 为例，{task}，关注{row.factor}。"
    for prefix, items in (("本组与其他客群共同涉及", (row.shared_task, row.shared_concern)),
                          ("目前仅本组记录", (row.distinct_task, row.distinct_concern))):
        names = list(dict.fromkeys(i.target.name for i in items if i))
        if names:
            detail += f"{prefix}{'、'.join(names)}。"
    return detail


class BrandData(Record):
    version: Text
    summary: Text
    brand_audience: BrandPage
    audience_focus: AudienceFocus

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
    category = LABELS.get(query.category_code, query.category_code)
    focus = _focus(profile)
    summary = f"{profile.brand}{category}的 {total} 款授权机型中，{total - missing} 款有通用客群依据。"
    if not focus.groups:
        summary += "暂无依据归纳服务人群。"
    elif focus.groups[0].breadth != "broad":
        summary += "只能说明产品可覆盖谁，暂不足以确认品牌主打人群。"
    else:
        summary += "按产品覆盖筛选主打候选，品牌定位仍需核实。"
    coverage = (f"{missing} 款缺通用客群依据，其中 {len(profile.no_question_skus)} 款缺选购问题。"
                if missing else "全部授权机型都有通用客群依据。")
    if focus.overlap_skus:
        coverage += f"{len(focus.overlap_skus)} 款涉及多个客群，覆盖数不能相加。"
    if page.total_local_audiences:
        coverage += f"另有 {page.total_local_audiences} 条本款人群与标准的关系待归类。"
    ref = w.add("资料覆盖", coverage, "/brand_audience", "授权机型和同题人群关系", "coverage")
    groups_ref = w.cite("通用客群标签可重叠。同一型号可出现在多个客群。", "/brand_audience/audiences",
                        "逐客群的去重机型名单")
    for i, group in enumerate(focus.groups):
        w.add(group.name, _describe(group), f"/audience_focus/groups/{i}",
              "全品牌去重覆盖、同题代表款和组内任务与关注点", "conditional")
    if missing:
        w.gaps.append("未归类机型可能改变客群排序。")
    if profile.unknown_brand_count:
        w.gaps.append(f"品类目录有 {profile.unknown_brand_count} 款品牌待核，未计入本品牌。")
    w.gaps.append("实际购买者构成待独立调查。")
    boundary = w.cite(w.gaps[-1], "/brand_audience/buyer_profile_status", "资料范围")
    questions = [
        answer("哪些型号缺少可归类的客群依据？", coverage + "可按页核对这些完整型号及已有原文。", ref),
        answer("能把各客群覆盖的机型数相加吗？", "同一款可以关联多个人群。看合计时按授权机型去重。", groups_ref),
        answer("这些客群可以代表实际买家吗？", "当前只有产品面向的人群资料，实际买家构成待独立调查。", boundary),
    ]
    data = BrandData(version=profile.version, summary=summary, brand_audience=page, audience_focus=focus)
    title = f"{profile.brand} · {category}服务人群画像"
    ctx = f"全品牌汇总与当前第 {start + 1} 至 {start + len(skus)} 款明细。"
    meta = w.finish(data, title, ctx, "按本款选购问题复核具体型号的依据。", questions,
                    query.model_copy(update={"brand": profile.brand}))
    return BrandReport(**data.model_dump(), **meta)
