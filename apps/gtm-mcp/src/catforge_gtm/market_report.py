"""A bounded, versioned page of MR-03 and its brand-manager interpretation."""

from collections.abc import Callable
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .brief import Options, Presentation, Writer, answer
from .catalog import Record, Text, normalized, require
from .categories import LABELS, RoutingError
from .identity import Selection, candidates
from .market import MarketFilter, MarketMap, read_market_map
from .market_memberships import ParticipationCounts, summarize_memberships
from .market_size import SizingFilter
from .position_brief import position_findings
from .position_comparison import Metric
from .product_position import ProductPosition, read_product_position
from .product_space import ProductSpace, SpaceSelection, read_product_space
from .recommendations import Suggestions
from .release import Snapshot
from .space_brief import space_findings


class MarketInput(Options, MarketFilter):
    category_code: Text = Field(max_length=64, description="必填，使用已授权品类代码")
    version: Text | None = None
    offset: int = Field(0, ge=0, strict=True)
    limit: int = Field(5, ge=1, le=30, strict=True)

    @model_validator(mode="after")
    def paging(self):
        require(not self.offset or self.version and not self.sku, "翻页须传原版本，单款不分页")
        return self


class MarketPositionInput(MarketInput, SizingFilter):
    view: Literal["map", "position"] = "map"


class MarketViewInput(MarketPositionInput, SpaceSelection):
    view: Literal["map", "position", "space"] = "map"


class PositionComparisonOptions(Record):
    position_comparison: bool = Field(False, strict=True, description="单款按同渠道两期比较观察与同款份额、排名")
    position_metric: Metric = "revenue"
    position_field: Text | None = Field(None, description="优先展示本款直接参与的战场编码，不改变同市场分母")


class PositionComparisonInput(MarketPositionInput, PositionComparisonOptions):
    pass


class SpaceOptions(Record):
    space_assessment: bool = Field(False, strict=True, description="展示同档基准、带符号份额差、情景状态与市场现状")
    space_metric: Metric = Field("revenue", description="多渠道增量排序优先项，不改变销量份额分母")


class SpaceAssessmentInput(MarketViewInput, SpaceOptions):
    pass


class MarketRequest(MarketViewInput, PositionComparisonOptions, SpaceOptions):
    include_membership_summary: bool = Field(False, strict=True, description="按全部命中款统计战场分布和同款入场证据")

    @model_validator(mode="after")
    def position_selection(self):
        require(not self.space_assessment or self.view == "space", "同档空间试算只适用于单款空间")
        require(self.space_assessment or self.space_metric == "revenue", "仅在空间试算时指定增量排序")
        require(not self.position_comparison or self.view == "position", "两期位置比较仅适用于单款位置")
        require(self.position_comparison or (self.position_field is None and self.position_metric == "revenue"),
                "仅在比较位置时选择优先战场或指标")
        require(not self.include_membership_summary or (self.view == "map" and not self.sku),
                "入场统计仅适用于市场或品类名单")
        if self.view in ("position", "space"):
            require(self.sku and not self.fields and not self.band, "单款市场地位须指定机型，可按渠道筛选")
        else:
            require(not self.week and not self.compare_week and self.weeks == 1, "业务周设置只适用于单款市场位置")
        require(self.view == "space" or (not self.reference_fields and self.target_share_pct is None),
                "参考战场与参考份额仅适用于可争取空间")
        return self


class PositionData(ProductPosition):
    summary: Text


class PositionReport(PositionData, Presentation):
    pass


class SpaceData(ProductSpace):
    version: Text
    summary: Text

    @property
    def scope(self):
        return self.position.scope

    @property
    def weekly_edition(self):
        return self.position.weekly_edition


class SpaceReport(SpaceData, Presentation):
    pass


class MarketPage(MarketMap):
    offset: int
    next_offset: int | None
    participation: ParticipationCounts | None = None

    @model_serializer(mode="wrap")
    def serialize_page(self, handler):
        # Old analysis IDs include every serialized field, including nulls.
        page = handler(self)
        if self.participation is None:
            page.pop("participation", None)
        return page


class MarketData(Record):
    version: Text
    summary: Text
    market_map: MarketPage

    @property
    def scope(self):
        return self.market_map.scope


class MarketReport(MarketData, Presentation):
    def text(self):
        lines = [self.report.title, self.summary, self.report.context]
        if self.reply:
            lines.insert(0, self.reply.answer)
        lines.extend(f"• {f.label}　{f.detail}" for f in self.report.findings)
        lines.extend(self.gaps)
        lines.append("你可能还想问\n" + "\n".join(f"{i}. {q.question}" for i, q in enumerate(self.follow_ups, 1)))
        return "\n\n".join(lines)


def _short(name, market):
    return name.removeprefix(market + " · ")


def collect_market_members(first: MarketPage, fetch: Callable[[MarketRequest], MarketPage], *,
                           limit: int = 30) -> MarketMap:
    """Reassemble an authorized list, including legacy pages, with the caller's same MCP session."""
    require(first.offset == 0 and not first.selection.sku, "请从市场名单首页开始")
    header = first.model_dump(exclude={"members", "offset", "next_offset"})
    page, members = first, []
    while True:
        require(page.offset == len(members) and page.model_dump(exclude={"members", "offset", "next_offset"}) == header,
                "缺页或市场版本、条件、目录不一致")
        if page.offset:
            require(len(page.members) == min(limit, first.matches - page.offset), "翻页成员数量不符")
        members.extend(page.members)
        expected = len(members) if len(members) < first.matches else None
        require(page.next_offset == expected and (expected is None or page.members), "后续页缺失或重复")
        if expected is None:
            break
        page = fetch(MarketRequest(**first.selection.model_dump(), category_code=first.scope.category_code,
                                   version=first.version, offset=expected, limit=limit,
                                   include_membership_summary=first.participation is not None))
    require([m.sku for m in members] == sorted({m.sku for m in members}) and len(members) == first.matches,
            "成员重复、乱序或遗漏")
    result = MarketMap(**first.model_dump(include=set(MarketMap.model_fields) - {"members"}), members=members)
    rebuilt = summarize_memberships(result)
    if first.participation:
        require(first.participation.model_copy(update={"example": None}) == rebuilt, "名单与全量统计不符")
    return result


def _specs(m):
    require(all(len(row) == len(m.spec_fields) for row in m.specs), "市场规格字段与取值不匹配")
    return "、".join("＋".join(f"{key}为{value}" for key, value in zip(m.spec_fields, row)) for row in m.specs)


def _membership_findings(w, page):
    q, counts = page.selection, page.participation
    if not q.market and q.coverage == "all" and page.markets:
        groups = "；".join(f"{m.name} {m.count} 款（{_specs(m) or '规格分界待核'}）" for m in page.markets)
        total = sum(len(m.fields) for m in page.markets)
        w.add("基础市场", f"按已确认归属每款只列一次。{groups}。各市场共 {total} 个价值战场。",
              "/market_map/markets", "授权基础市场及其战场目录", "coverage")
    if not page.matches:
        w.gaps.append("本次条件下没有匹配机型，仅能核对授权目录。")
        return
    text = (f"本次命中 {page.matches} 款，{counts.with_fields} 款有直接战场关系，"
            f"其中 {counts.multiple} 款参与多个战场。")
    if counts.with_fields:
        text += (f"单款最多参与 {counts.max_fields} 个战场，达到这一数量的有 {counts.tied} 款。"
                 f"共 {counts.links} 条入场关系，{counts.overlapping_pairs} 对战场有共同机型。合计覆盖要按款去重。")
    if q.fields:
        text += "这里保留入选机型参与的其他战场。"
    if counts.missing_questions:
        text += f"其中 {counts.missing_questions} 条关系的具体选购问题待核。"
    gaps = [(counts.unassigned, "未归属"), (counts.conflicts, "归属冲突"),
            (counts.graph_only_base, "有基础归属但缺直接战场关系"), (counts.supplement, "仅有补充市场资料")]
    missing = [f"{n} 款{name}" for n, name in sorted(gaps, key=lambda gap: -gap[0]) if n]
    if missing:
        text += "，".join(missing) + "。缺少关联不能说明产品不具备相应能力。"
    w.add("战场覆盖", text, "/market_map/participation", "筛选后全部机型的直接关系，按款去重", "coverage")
    sample = counts.example
    if sample and len(sample.proofs) == 2:
        reasons = "；".join(f"「{_short(p.name, sample.market)}」依据“{p.question.question}”"
                           f"（{p.role or p.question.role}）" for p in sample.proofs)
        w.add("同款入场依据", f"{sample.market}的 {sample.model} 参与 {counts.max_fields} 个战场。"
              f"其中{reasons}。这是同款的两项入场依据，不能据此判断购买动机。",
              "/market_map/participation/example", "同一机型两个战场的直接选购问题")
    elif counts.multiple:
        w.gaps.append("最多入场的代表款缺少两场的完整问题依据，暂不解释该款入场理由。")


def _describe(w, page, pool):
    q = page.selection
    row = page.members[0] if q.sku else None
    if row:
        if not row.market:
            return f"{row.model} 的市场归属待核，暂不推断其参与的价值战场。"
        summary = f"{row.brand or ''} {row.model} 属于{row.market}。"
        summary += f"已关联 {len(row.fields)} 个价值战场。" if row.fields else "已知基础市场，暂无直接战场关系。"
        for i, f in enumerate(row.fields):
            detail = "、".join(dict.fromkeys(v.factor for v in f.questions)) or "具体选购问题待核"
            if f.role:
                detail += f"（{f.role}）"
            label = _short(f.name, row.market)
            ref = w.add(label, detail, f"/market_map/members/0/fields/{i}", "本款入场问题")
            if f.questions:
                pool.offer("why", 0 if len(f.questions) > 1 else 1, f"这款产品为什么进入「{label}」？",
                           " ".join(x.question for x in f.questions), ref, anchors=(label,))
        if q.channel:
            summary += f"{q.channel}位于「{row.band}」元价格带。" if row.band else f"{q.channel}未确定价格带。"
        return summary
    if not q.market and q.coverage == "all":
        return f"授权范围内共 {page.authorized} 款，已确认 {len(page.markets)} 个基础市场。"
    title = q.market or {"unassigned": "尚未归属", "conflict": "归属冲突", "base_only": "只有基础市场"}[q.coverage]
    if q.band:
        title += f"（{q.channel}，{q.band}）"
    if q.fields:
        group = next(m for m in page.markets if m.name == q.market)
        names = {f.code: _short(f.name, group.name) for f in group.fields}
        a = names[q.fields[0]]
        if page.overlap:
            b, overlap = names[q.fields[1]], page.overlap
            full = (f"共同 {overlap.intersection} 款，去重合计 {overlap.union} 款。"
                    f"仅关联「{a}」{overlap.left_only} 款，仅关联「{b}」{overlap.right_only} 款。")
            ref = w.add("两战场交叉", full, "/market_map/overlap", "同一范围成员集合")
            pool.offer("overlap", 1, "两个战场各有多少款独有机型？",
                       full + "查看对应的单侧清单可逐款核对，仅比较这两个战场。", ref)
            label = dict(intersection="同时关联", union="至少关联一项",
                         left_only=f"仅关联「{a}」", right_only=f"仅关联「{b}」")[q.operation]
            return f"{title}中，对照「{a}」和「{b}」，{label}的有 {page.matches} 款。"
        else:
            title += f"「{a}」"
    if q.market and q.coverage == "base_only":
        title += "中仅有基础市场归属的机型"
    return f"{title}，本次符合条件的机型共 {page.matches} 款。"


def _segments(w, page, pool):
    q = page.selection
    selected = page.members[0].market if q.sku else q.market
    for i, m in enumerate(page.markets):
        if (selected and m.name != selected) or (q.sku and not selected):
            continue
        path = f"/market_map/markets/{i}"
        content = (f"共 {m.count} 款，其中 {m.with_fields} 款关联 {len(m.fields)} 个战场，"
                   f"{m.count - m.with_fields} 款仅有基础市场归属。")
        if m.specs and page.participation:
            content += "规格组合为" + _specs(m) + "。"
        elif m.specs:
            content += "规格组合为" + "、".join("＋".join(v) for v in m.specs) + "。"
        if page.participation and not q.fields and q.coverage == "all" and m.fields:
            content += "战场包括" + "、".join(f"{f.code} {_short(f.name, m.name)}" for f in m.fields) + "。"
        if m.labels and m.cuts_cny:
            content += "价格带（元）为" + "、".join(m.labels) + "。"
        if m.priced is not None:
            content += f"{q.channel}同期可计算均价 {m.priced} 款，缺有效均价 {m.count - m.priced} 款。"
        ref = w.add(m.name + "（全部授权机型）", content, path, "基础市场与已发布分界", "coverage")
        if m.fields:
            high = max(f.count for f in m.fields)
            leaders = [_short(f.name, m.name) for f in m.fields if f.count == high]
            names = "、".join(f"「{name}」" for name in leaders)
            lead = f"{names}并列，各关联" if len(leaders) > 1 else f"{names}关联"
            ref = w.cite(f"{lead} {high} 款。", path + "/fields", "同一基础市场授权机型数")
            pool.offer("reach", 3, f"{m.name}中，哪个选购方向关联的机型最多？",
                       f"{lead} {high} 款。机型覆盖数不能代表消费者偏好强弱。", ref)
        entries = [(j, f) for j, f in enumerate(m.fields) if not q.fields or f.code in q.fields]
        if not q.market:
            entries = sorted(entries, key=lambda pair: (pair[1].example is None, -pair[1].count))[:1]
        for j, f in entries:
            if page.participation and q.coverage == "all":
                detail = f"{f.code} 在{m.name}全部授权机型中关联 {f.count} 款。"
                detail += (f"机型 {f.example_sku} 的选购问题为“{f.example.question}”"
                           if f.example else "具体选购问题待核。")
            elif q.market and not page.participation:
                detail = f"市场内共 {f.count} 款。" + (f"选购问题示例为“{f.example.question}”" if f.example else "")
            else:
                continue
            w.add(_short(f.name, m.name), detail, f"{path}/fields/{j}", "授权战场成员和选购问题")
        if m.supplement:
            pool.offer("extra", 2, f"{m.name}有多少款只有补充市场资料？",
                       f"{m.supplement} 款。仅计入基础市场，不推断其参与的战场。",
                       w.cite(str(m.supplement), path + "/supplement", "补充市场归属"))


def _fmt(value):
    return f"{value:,.2f}" if value is not None else "未知"


def _selected_model(snapshot: Snapshot, query: MarketRequest):
    snapshot.check_current()
    if query.version and query.version != snapshot.version:
        raise RoutingError("版本已切换，请重新查询。")
    choices = candidates({query.category_code: snapshot}, "sku", query.sku, "model", query.category_code)
    names = {"".join(normalized(x.model).split()) for x in choices}
    raw = "".join(normalized(query.sku).split())
    # Model lookups may resolve a refrigerator abbreviation, never an alternate raw SKU key.
    if (not choices or len(names) != len(choices) or len(names) > 12
            or any(x.sku == query.sku and raw not in names for x in choices)):
        raise RoutingError("请核对授权品类及完整型号，同名款请改用授权 SKU。")
    if len(choices) == 1:
        return query.model_copy(update={"sku": choices[0].sku, "lookup": "sku"})
    require(not query.follow_up, "请重新确认选款后再追问")
    listing = "、".join(f"{x.brand} {x.model}" for x in choices)
    return Selection(field="sku", requested=query.sku, options=choices,
                     manager_report=f"对应多款授权机型，请确认完整型号。候选有{listing}。")


def _position(snapshot: Snapshot, query: MarketRequest) -> PositionReport | Selection:
    if query.position_comparison and query.lookup == "model":
        query = _selected_model(snapshot, query)
        if isinstance(query, Selection):
            return query
    windows = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    result = read_product_position(snapshot, query.sku, windows, lookup=query.lookup, channel=query.channel,
                                   version=query.version, position_comparison=query.position_comparison)
    member = result.product
    if query.position_comparison:
        w, summary, context, questions = position_findings(result, query.position_metric, query.position_field)
        data = PositionData(**result.model_dump(), summary=summary)
        identity = PositionComparisonInput.model_validate(
            query.model_dump(include=set(PositionComparisonInput.model_fields)) | {"sku": member.sku})
        meta = w.finish(data, "单款市场位置变化", context, "建议先核对缺周和相反信号，再查看各战场的同款分母。",
                        questions, identity)
        return PositionReport(**data.model_dump(), **meta)
    summary = (f"{member.model}归入{member.market}，有 {len(member.fields)} 个直接战场。"
               if member.market else f"{member.model} 的基础市场归属待核。")
    data = PositionData(**result.model_dump(), summary=summary)
    writer = Writer()
    basis = writer.add("市场归属", summary, "/product", "MR-03 同版机型关系", "coverage")
    retail = {report.channel: report.retail for report in data.retail}
    for i, place in enumerate(data.places):
        ledger = place.size
        current = ledger.current
        product = retail[ledger.channel]
        detail = (f"本款销量 {_fmt(product.units)} 台、销额 {_fmt(product.revenue)} 元，"
                  f"观察量份额 {_fmt(place.units_share_pct)}%、额份额 {_fmt(place.revenue_share_pct)}%，"
                  f"完整记录机型中量排名 {place.units_rank or '未知'}/{place.ranked_units_skus}，"
                  f"额排名 {place.revenue_rank or '未知'}/{place.ranked_revenue_skus}。"
                  f"市场观察量额 {_fmt(current.units)} 台、{_fmt(current.revenue)} 元，"
                  f"可比增速 {_fmt(ledger.growth.units_pct)}% 和 {_fmt(ledger.growth.revenue_pct)}%。")
        writer.add(f"{ledger.channel} · {place.label}", detail, f"/places/{i}",
                   "MR-04 同渠道分母与 BA-05 量额", "conditional")
    questions = (
        answer("为什么同一机型有多个份额？", "每场按本场成员和同渠道周成交分别统计，重叠份额不能直接相加。", basis),
        answer("为什么部分排名留空？", "该指标须覆盖当期每周。缺周或缺该指标时保留未知。", basis),
        answer("如何阅读市场增速？", "比较期等长且使用两期每周都有量、有额的相同机型。", basis),
    )
    context = ("本期 " + "、".join(data.windows.current) + "。适用范围是冰箱授权观察名单或本次所选品类。"
               "同渠道计算，份额分母为选定市场或战场当期已观察成交。")
    if not data.places:
        writer.gaps.append("市场归属尚未确认，可读取本款分渠道成交。")
    identity = MarketPositionInput.model_validate(query.model_dump(include=set(MarketPositionInput.model_fields)) | {
        "sku": member.sku,
    })
    meta = writer.finish(data, "单款市场位置", context, "结合销量、销额、观察覆盖和排名查看该款位置。",
                         questions, identity)
    return PositionReport(**data.model_dump(), **meta)


def _space(snapshot: Snapshot, query: MarketRequest) -> SpaceReport | Selection:
    if query.space_assessment and query.lookup == "model":
        query = _selected_model(snapshot, query)
        if isinstance(query, Selection):
            return query
    window = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    selection = SpaceSelection(reference_fields=query.reference_fields, target_share_pct=query.target_share_pct)
    result = read_product_space(snapshot, query.sku, window, selection, lookup=query.lookup,
                                channel=query.channel, version=query.version, space_assessment=query.space_assessment)
    model = result.position.product
    if query.space_assessment:
        w, summary, context, questions = space_findings(result, query.space_metric)
        data = SpaceData(**result.model_dump(), version=result.position.version, summary=summary)
        identity = SpaceAssessmentInput.model_validate(
            query.model_dump(include=set(SpaceAssessmentInput.model_fields)) | {"sku": model.sku})
        meta = w.finish(data, "单款同档销量份额情景", context, "建议先确认分档与缺报，再核对渠道供给和目标可达性。",
                        questions, identity)
        return SpaceReport(**data.model_dump(), **meta)
    label = model.market or "市场归属待核"
    data = SpaceData(**result.model_dump(), version=result.position.version,
                     summary=f"{model.model} · {label} · {len(result.scenarios)} 个观察渠道。")
    writer = Writer()
    ref = writer.add("本款位置", f"基础市场 {label}，直接战场 {len(model.fields)} 项。"
                     f"参考战场范围 {'、'.join(selection.reference_fields) or '基础市场'}。",
                     "/position", "MR-05 本款位置", "coverage")
    for i, scenario in enumerate(result.scenarios):
        if scenario.missing:
            detail = f"观察市场容量 {_fmt(scenario.observed_market_units)} 台。{scenario.missing}。"
        else:
            detail = (f"观察市场容量 {_fmt(scenario.observed_market_units)} 台。"
                      f"同档样本 {len(scenario.comparable_peers)} 款参考机型，含本款容量 {_fmt(scenario.comparable_units)} 台。"
                      f"本款目前份额 {_fmt(scenario.current_share_pct)}%，目标 {_fmt(scenario.reference_share_pct)}%。"
                      f"按均价 {_fmt(scenario.price_assumption_cny)} 元，情景增量 "
                      f"{_fmt(scenario.added_units)} 台、{_fmt(scenario.added_revenue)} 元。")
        writer.add(scenario.channel, detail, f"/scenarios/{i}", "同渠道同档证据",
                   "coverage" if scenario.missing else "conditional")
    questions = (
        answer("参考份额如何选？", "使用同市场、同渠道、同档且期内每周有量额的参考机型。可传指定目标，"
               "也可使用参考机型销量份额中位数。", ref),
        answer("目标低于当前份额时怎么算？", "在固定可比容量的情景下，新增量按零计。", ref),
        answer("两个战场如何统计？", "同渠道取本款直接战场的成员并集，再查符合价带和完整周的参考机型。", ref),
    )
    context = ("可比容量和本款成交均价固定。增量用于份额情景比较，需另行核实渠道、供给及业务可达性。")
    identity = MarketViewInput.model_validate(query.model_dump(include=set(MarketViewInput.model_fields)) | {
        "sku": model.sku,
    })
    meta = writer.finish(data, "单款市场空间情景", context, "核对参考机型和新增量额成立的条件。",
                         questions, identity)
    return SpaceReport(**data.model_dump(), **meta)


def get_market_map(snapshots: dict[str, Snapshot], query: MarketRequest) -> MarketReport | PositionReport | SpaceReport | Selection:
    snap = snapshots.get(query.category_code)
    if not snap or snap.scope.category_code != query.category_code:
        raise RoutingError("请指定已授权的品类。")
    if query.view == "position":
        return _position(snap, query)
    if query.view == "space":
        return _space(snap, query)
    selection = MarketFilter.model_validate(query.model_dump(include=set(MarketFilter.model_fields)))
    result = read_market_map(snap, selection, version=query.version)
    start, stop = query.offset, query.offset + query.limit
    if start and start >= result.matches:
        raise RoutingError("该页超出查询范围。")
    counts = summarize_memberships(result, snap) if query.include_membership_summary else None
    page = MarketPage(**result.model_dump(exclude={"members"}), members=result.members[start:stop], participation=counts,
                      offset=start, next_offset=stop if stop < result.matches else None)
    w = Writer()
    pool = Suggestions(query.displayed_summary or "")
    summary = _describe(w, page, pool)
    if counts:
        _membership_findings(w, page)
    _segments(w, page, pool)
    coverage = f"本品类授权 {page.authorized} 款，未归属 {page.unassigned} 款，归属冲突 {page.conflicts} 款。"
    ref = w.add("查询范围", coverage, "/market_map", "品类授权范围", "coverage")
    if page.members and not query.sku:
        names = "、".join(f"{m.brand or ''} {m.model}" for m in page.members)
        w.add(f"第 {start + 1} 至 {start + len(page.members)} 款", names,
              "/market_map/members", "授权机型清单")
    ctx = "机型数按授权清单去重。不同战场可重叠，机型数量不能代表市场销量或份额。"
    if page.price_period:
        ctx += f"价格带依据 {page.price_period} 的" + "、".join(page.channels) + "。"
    else:
        w.gaps.append("未绑定同版价格带，不用当前报价补划。")
    if query.channel:
        ctx += f"本次按{query.channel}同期周成交均价归档。仅销量和销额均为正时分档。"
    if page.next_offset:
        ctx += f"本页显示 {len(page.members)} 款，仍有 {page.matches - stop} 款可翻页。"
    pool.offer("scope", 8, "还有多少款没有确定市场归属？", coverage + "待核机型单列，不分摊到市场。", ref)
    pool.offer("sum", 1 if counts and not page.overlap else 9, "跨战场的机型怎么统计？",
               "以机型为单位，同款可参与多个战场。看合计时取并集去重。", ref)
    pool.offer("size", 10, "能从机型数判断市场份额吗？", "还需要同渠道、同业务期的成交量额及可比市场分母。", ref)
    data = MarketData(version=page.version, summary=summary, market_map=page)
    title = LABELS.get(query.category_code, query.category_code) + "市场地图"
    identity = MarketInput.model_validate(query.model_dump(include=set(MarketInput.model_fields)) | {
        "sku": page.selection.sku,
    })
    meta = w.finish(data, title, ctx, "从市场查看战场成员，再按完整型号回查入场问题。", pool.choose(), identity)
    meta["provenance"] = meta["provenance"].model_copy(update={"weekly_version": page.weekly_version})
    return MarketReport(**data.model_dump(), **meta)
