"""Versioned access to the same brand research used by the batch program."""

from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .brand_audience import (
    AudienceSignal, BrandAudience, CoverageComparison, compare_audience_coverage, read_brand_audience,
)
from .brand_joint import BrandJoint
from .brand_joint_report import assemble, describe_joint
from .market_size import SizingFilter
from .brief import Options, Presentation, Writer, answer
from .catalog import Record, Text, canonical_hash, require
from .categories import LABELS, RoutingError
from .release import Snapshot


class BrandRequest(Options, SizingFilter):
    joint: bool = Field(False, strict=True, description="联查同品牌客群、价值、成交和市场优先级，比较须明确对手")
    compare_brand: Text | None = Field(None, max_length=256)
    channel: Text | None = None
    market: Text | None = None
    category_code: Text = Field(max_length=64)
    brand: Text = Field(max_length=256)
    profile_type: Literal["consumer_audience"] = "consumer_audience"
    audience_names: tuple[Text, ...] = Field(default=(), max_length=2, description="优先核对的一至两个客群全名或编码")
    version: Text | None = None
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=20, strict=True)

    @model_validator(mode="after")
    def paging(self):
        if self.joint:
            require(not self.audience_names, "联合研究从全体客群核对，请单独查询指定人群")
        else:
            require(not (self.market or self.channel or self.compare_brand or self.week or self.compare_week)
                    and self.weeks == 1, "仅联合研究接受市场、对手、渠道和期间")
        require(not self.offset or self.version, "翻页须传原版本")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if not self.joint:
            for key in ("joint", "channel", "market", "compare_brand", *SizingFilter.model_fields):
                data.pop(key, None)
        return data


class BrandPage(BrandAudience):
    total_skus: int
    total_local_audiences: int
    offset: int
    next_offset: int | None


def _label(row, comparison):
    if sum(g.name == row.name for g in comparison.groups) > 1:
        return f"{row.name}（{row.code}）"
    return row.name


def _summary(profile, comparison, category):
    k, n = comparison.classified, comparison.total
    lead = f"{profile.brand}{category}有 {n} 款授权机型，其中 {k} 款可归类。"
    if not k:
        return lead + "暂无依据归纳服务人群，先补选购问题与客群原文。"
    if 2 * k <= n:
        lead += "可归类的机型未过半，只看已知款。"
    first = comparison.groups[0]
    tie = len(comparison.groups) > 1 and comparison.groups[1].rank == 1
    lead += f"{_label(first, comparison)}在已知款中{'并列' if tie else ''}覆盖最多（{first.coverage}/{k}），"
    lead += f"放到全部授权款中为 {first.coverage}/{n}。"
    if first.breadth == "single":
        return lead + "只有单款线索，不能推及全品牌。"
    if first.breadth == "broad":
        return lead + "可作为产品布局的主打候选，品牌意图仍需核实。"
    return lead + "可以说明产品覆盖，暂不足以判断主打方向。"


def _describe(row: AudienceSignal, group) -> str:
    example = row.example
    case = example.case
    label = {"broad": "主打候选", "repeated": "多款覆盖", "single": "单款线索"}[row.breadth]
    detail = f"{row.coverage} 款，{label}。"
    if row.coverage > 1:
        detail += f"去掉任一支持款后为 {row.remaining_support}/{row.remaining_total}。"
    detail += f"{example.model} 的选购问题涉及{case.factor}，本款客群为{case.audience.name}。"
    if example.task_node:
        task = next(t for t in case.tasks if t.node == example.task_node)
        detail += f"同题任务是{task.name}。"
        if example.task_tag:
            common = next(t for t in group.tasks if t.target.code == example.task_tag)
            detail += f"组内有 {len(common.skus)} 款涉及{common.target.name}。"
    else:
        detail += "同题任务待补。"
    if example.original:
        quote = example.original.value
        detail += f"厂家人群原文「{quote[:72]}{'…' if len(quote) > 72 else ''}」。"
    else:
        detail += "缺本款人群引文，仅按同题标签列示。"
    if len(case.audience.tags) > 1:
        detail += "这条本款客群有多个标签。"
    return detail


def _pair_sides(comparison):
    pair = comparison.pair
    signals = {r.code: r for r in comparison.groups}
    return signals[pair.left], signals[pair.right]


def _pair_overlap(comparison):
    pair = comparison.pair
    left, right = _pair_sides(comparison)
    a, b = _label(left, comparison), _label(right, comparison)
    detail = f"{a}有 {left.coverage} 款，{b}有 {right.coverage} 款，两组重合 {len(pair.overlap_skus)} 款。"
    if pair.same_question_skus:
        detail += f"其中 {len(pair.same_question_skus)} 款在同一问题共标，不能当成独立需求。"
    return detail


def _pair_detail(profile, comparison):
    pair = comparison.pair
    left, right = _pair_sides(comparison)
    a, b = _label(left, comparison), _label(right, comparison)
    detail = _pair_overlap(comparison)
    for field, label in (("tasks", "任务"), ("concerns", "关注点")):
        contrast = getattr(pair, field)
        one, two = ({t.target.code: t for t in getattr(profile.audiences[r.group_index], field)}
                    for r in (left, right))
        if contrast.shared:
            x, y = one[contrast.shared], two[contrast.shared]
            detail += f"共同{label}有{x.target.name}，两组分别涉及 {len(x.skus)}、{len(y.skus)} 款。"
        for code, entries, name in ((contrast.left_only, one, a), (contrast.right_only, two, b)):
            if code:
                item = entries[code]
                detail += f"两组中仅{name}记录{label}「{item.target.name}」（{len(item.skus)} 款）。"
        if not one or not two:
            detail += f"通用{label}的跨组依据不足，缺记录不能排除需求。"
        elif not contrast.left_only and not contrast.right_only:
            detail += f"已归类的{label}相同。"
    return detail


def _coverage(profile, comparison):
    missing = comparison.unclassified
    detail = (f"{missing} 款缺通用客群依据，其中 {len(profile.no_question_skus)} 款缺选购问题。"
              if missing else "全部授权款都有通用客群依据。")
    if profile.local_audiences:
        detail += f"另有 {len(profile.local_audiences)} 条本款客群与标准的关系待归类。"
    return detail


def _overlap(comparison):
    if not comparison.classified:
        return "尚无可归类机型，无法判断重叠。"
    counts = [f"{len(skus)} 款有 {n} 个标签" for n, skus in comparison.tag_buckets.items() if int(n) > 1]
    if not counts:
        return "已归类机型中暂未看到多群重叠。"
    return "，".join(counts) + "。同款跨组计入，覆盖数不能相加。"


def _risk(comparison):
    second = comparison.groups[1].coverage if len(comparison.groups) > 1 else 0
    if second == comparison.groups[0].coverage:
        return (f"已有客群并列首位。若未归类款全归入其中一组，该组可从 {second} 款增至 "
                f"{comparison.challenger_ceiling} 款，不能指定唯一主打人群。")
    effect = "足以追平或超过" if comparison.lead_at_risk else "仍少于"
    return (f"若把未归类款全算给另一组，最多从 {second} 款增至 {comparison.challenger_ceiling} 款，"
            f"{effect}首组的 {comparison.groups[0].coverage} 款。")


class BrandData(Record):
    version: Text
    summary: Text
    brand_audience: BrandPage
    coverage_comparison: CoverageComparison
    joint: BrandJoint | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.joint is None:
            data.pop("joint", None)
        return data

    @property
    def weekly_edition(self):
        return self.joint and self.joint.weekly_edition

    @property
    def scope(self):
        return self.brand_audience.scope


class BrandReport(BrandData, Presentation):
    presentation_digest: Text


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
    comparison = compare_audience_coverage(profile, query.audience_names)
    skus = tuple(profile.members)[start:stop]
    selected = set(skus)
    groups = tuple(group.model_copy(update={"cases": tuple(c for c in group.cases if c.sku in selected)})
                   for group in profile.audiences)
    page = BrandPage(**profile.model_dump(exclude={"members", "audiences", "local_audiences"}),
                     members={sku: profile.members[sku] for sku in skus}, audiences=groups,
                     local_audiences=[case for case in profile.local_audiences if case.sku in selected],
                     total_skus=total, total_local_audiences=len(profile.local_audiences),
                     offset=start, next_offset=stop if stop < total else None)
    base = BrandRequest(category_code=query.category_code, brand=profile.brand, version=profile.version,
                        offset=query.offset, limit=query.limit) if query.joint else query
    original = _audience_report(profile, comparison, page, base, start, skus)
    if not query.joint:
        return original
    joint = assemble(snapshot, profile, comparison, query, original)
    summary, w, ctx, focus, questions = describe_joint(joint, original)
    data = BrandData(version=profile.version, summary=summary, brand_audience=page,
                     coverage_comparison=comparison, joint=joint)
    meta = w.finish(data, profile.brand + " · 客群、价值和市场", ctx, focus, questions, query)
    return _report(data, meta)


def _audience_report(profile, comparison, page, query, start, skus):
    w = Writer()
    category = LABELS.get(query.category_code, query.category_code)
    summary = _summary(profile, comparison, category)
    coverage = _coverage(profile, comparison)
    overlap = _overlap(comparison)
    w.add("资料覆盖", coverage + overlap, "/coverage_comparison", "全体授权机型、未归类名单与标签分布", "coverage")

    def add_group(i, row):
        group = profile.audiences[row.group_index]
        w.add(_label(row, comparison), _describe(row, group), f"/coverage_comparison/groups/{i}",
              "同题客群、代表款引文和去重支持款", "conditional")

    # Keep the contrast within the first three findings on both text and card clients.
    rows = {row.code: (i, row) for i, row in enumerate(comparison.groups)}
    for i, code in enumerate(comparison.focus):
        add_group(*rows.pop(code))
        if i == 0 and comparison.pair:
            w.add("两组需求", _pair_detail(profile, comparison), "/coverage_comparison/pair",
                  "指定两组的机型交集、通用任务和关注点", "conditional")
    if comparison.groups and comparison.unclassified:
        w.add("补齐会改判吗", _risk(comparison), "/coverage_comparison/challenger_ceiling",
              "把未归类款全计入另一组的上界", "conditional")
        if comparison.lead_at_risk:
            w.gaps.append("未归类款可能改变排序，只能按已知款判断。")
    for entry in rows.values():
        add_group(*entry)
    if profile.unknown_brand_count:
        w.gaps.append(f"品类目录有 {profile.unknown_brand_count} 款品牌待核，未计入本品牌。")
    w.gaps.append("实际购买者构成待独立调查。")
    models = list(comparison.missing_models.values())
    missing = "全部授权机型已有通用客群依据。"
    if models:
        examples = "、".join(models[:3])
        missing = coverage + (f"先查{examples}。" if len(examples) < 800 else "")
        if len(models) > 3 or len(examples) >= 800:
            missing += "完整名单见未归类机型表，按原版本翻页复核原文。"
    overlap_refs = [w.cite(overlap, "/coverage_comparison/tag_buckets", "每款关联的不同通用客群数")]
    if comparison.pair:
        joint = _pair_overlap(comparison)
        overlap_refs.append(w.cite(joint, "/coverage_comparison/pair", "所选两组重合机型与同题共标"))
        overlap = joint + overlap
    questions = [
        answer("这些客群覆盖的机型重叠多少？", overlap, *overlap_refs),
        answer("哪些型号缺少可归类的客群依据？", missing,
               w.cite(missing, "/coverage_comparison/missing_models", "未归类 SKU 与完整型号")),
        answer("这些客群可以代表实际买家吗？", "当前只有产品面向的人群资料，实际买家构成待独立调查。",
               w.cite(w.gaps[-1], "/brand_audience/buyer_profile_status", "资料范围")),
    ]
    data = BrandData(version=profile.version, summary=summary, brand_audience=page, coverage_comparison=comparison)
    title = f"{profile.brand} · {category}服务人群画像"
    ctx = f"全品牌产品覆盖，分页明细为第 {start + 1} 至 {start + len(skus)} 款。"
    meta = w.finish(data, title, ctx, "按本款选购问题复核具体型号的依据。", questions,
                    query.model_copy(update={"brand": profile.brand}))
    return _report(data, meta)


def _report(data, meta):
    page, comparison, summary = data.brand_audience, data.coverage_comparison, data.summary
    questions = meta["follow_ups"]
    # Pin the rule-based display to the same rows across JSON clients. The full
    # analysis ID also covers product facts whose decimal representation can vary.
    digest = canonical_hash([
        meta["analysis_id"], summary, page.model_dump(mode="json", exclude={"members"}),
        comparison.model_dump(mode="json"), meta["report"].model_dump(mode="json"), meta["gaps"],
        meta["provenance"].model_dump(mode="json"), [item.model_dump(mode="json") for item in questions],
        *([data.joint.model_dump(mode="json")] if data.joint else []),
    ])
    return BrandReport(**data.model_dump(), **meta, presentation_digest=digest)
