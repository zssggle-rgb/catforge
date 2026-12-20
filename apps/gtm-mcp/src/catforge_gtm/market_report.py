"""A bounded, versioned page of MR-03 and its brand-manager interpretation."""

from typing import Literal

from pydantic import Field, model_validator

from .brief import Options, Presentation, Writer, answer
from .catalog import Record, Text, require
from .categories import LABELS, RoutingError
from .market import MarketFilter, MarketMap, read_market_map
from .market_size import SizingFilter
from .product_position import ProductPosition, read_product_position
from .product_space import ProductSpace, SpaceSelection, read_product_space
from .recommendations import Suggestions
from .release import Snapshot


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


class MarketRequest(MarketPositionInput, SpaceSelection):
    view: Literal["map", "position", "space"] = "map"

    @model_validator(mode="after")
    def position_selection(self):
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


class ParticipationCounts(Record):
    """All matches before paging, including other fields of the selected SKUs."""

    with_fields: int
    multiple: int
    max_fields: int
    links: int
    missing_questions: int
    supplement: int
    graph_only_base: int
    unassigned: int
    conflicts: int


class MarketPage(MarketMap):
    offset: int
    next_offset: int | None
    participation: ParticipationCounts | None = None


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


def _participation_counts(result: MarketMap) -> ParticipationCounts:
    rows = result.members
    counts = [len(row.fields) for row in rows]
    return ParticipationCounts(
        with_fields=sum(n > 0 for n in counts), multiple=sum(n > 1 for n in counts),
        max_fields=max(counts, default=0), links=sum(counts),
        missing_questions=sum(not field.questions for row in rows for field in row.fields),
        supplement=sum(row.source == "supplement" for row in rows),
        graph_only_base=sum(row.source == "graph" and not row.fields for row in rows),
        unassigned=sum(row.source == "unassigned" for row in rows),
        conflicts=sum(row.source == "conflict" for row in rows),
    )


def _membership_findings(w, page):
    q, counts = page.selection, page.participation
    if not q.market and q.coverage == "all" and page.markets:
        groups = "、".join(f"{m.name} {m.count} 款" for m in page.markets)
        total = sum(len(m.fields) for m in page.markets)
        w.add("基础市场", f"按已确认归属每款只列一次。{groups}。各市场共 {total} 个价值战场。",
              "/market_map/markets", "授权基础市场及其战场目录", "coverage")
    if not page.matches:
        w.gaps.append("本次条件下没有匹配机型，仅能核对授权目录。")
        return
    text = (f"符合条件的机型中，{counts.with_fields} 款有直接战场关系，"
            f"其中 {counts.multiple} 款参与多个战场。")
    if counts.with_fields:
        text += f"单款最多参与 {counts.max_fields} 个战场，共有 {counts.links} 条机型与战场关系。"
    if q.fields:
        text += "这里保留入选机型参与的其他战场。"
    if counts.missing_questions:
        text += f"其中 {counts.missing_questions} 条关系的具体选购问题待核。"
    missing = []
    if counts.supplement:
        missing.append(f"{counts.supplement} 款仅有补充市场资料")
    if counts.graph_only_base:
        missing.append(f"{counts.graph_only_base} 款有基础归属但缺直接战场关系")
    if counts.unassigned or counts.conflicts:
        missing.append(f"未归属 {counts.unassigned} 款、归属冲突 {counts.conflicts} 款单列")
    if missing:
        text += "，".join(missing) + "。缺少关联不能说明产品不具备相应能力。"
    w.add("战场覆盖", text, "/market_map/participation", "筛选后全部机型的直接关系，按款去重", "coverage")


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
        if m.specs:
            content += "规格组合为" + "、".join("＋".join(v) for v in m.specs) + "。"
        if q.market and not q.fields and q.coverage == "all" and m.fields:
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
        if q.market and q.coverage == "all":
            for j, f in enumerate(m.fields):
                if q.fields and f.code not in q.fields:
                    continue
                detail = f"{f.code} 在全市场授权范围关联 {f.count} 款。"
                detail += f"选购问题示例为“{f.example.question}”" if f.example else "具体选购问题待核。"
                w.add(_short(f.name, m.name), detail, f"{path}/fields/{j}", "授权战场成员和选购问题")
        elif not q.sku and not q.market and q.coverage == "all" and m.fields:
            j, field = max(enumerate(m.fields), key=lambda pair: (pair[1].example is not None, pair[1].count))
            if field.example:
                detail = (f"「{_short(field.name, m.name)}」关联 {field.count} 款。"
                          f"其中一款的选购问题是“{field.example.question}”")
                w.add(m.name + "选购示例", detail, f"{path}/fields/{j}", "战场成员数与示例机型的直接问题")
        if m.supplement:
            pool.offer("extra", 2, f"{m.name}有多少款只有补充市场资料？",
                       f"{m.supplement} 款。仅计入基础市场，不推断其参与的战场。",
                       w.cite(str(m.supplement), path + "/supplement", "补充市场归属"))


def _fmt(value):
    return f"{value:,.2f}" if value is not None else "未知"


def _position(snapshot: Snapshot, query: MarketRequest) -> PositionReport:
    windows = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    result = read_product_position(snapshot, query.sku, windows, lookup=query.lookup, channel=query.channel,
                                   version=query.version)
    member = result.product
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
    identity = MarketPositionInput.model_validate(query.model_dump(exclude={"reference_fields", "target_share_pct"}) | {
        "sku": member.sku,
    })
    meta = writer.finish(data, "单款市场位置", context, "结合销量、销额、观察覆盖和排名查看该款位置。",
                         questions, identity)
    return PositionReport(**data.model_dump(), **meta)


def _space(snapshot: Snapshot, query: MarketRequest) -> SpaceReport:
    window = SizingFilter(week=query.week, weeks=query.weeks, compare_week=query.compare_week)
    selection = SpaceSelection(reference_fields=query.reference_fields, target_share_pct=query.target_share_pct)
    result = read_product_space(snapshot, query.sku, window, selection, lookup=query.lookup,
                                channel=query.channel, version=query.version)
    model = result.position.product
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
    meta = writer.finish(data, "单款市场空间情景", context, "核对参考机型和新增量额成立的条件。",
                         questions, query.model_copy(update={"sku": model.sku}))
    return SpaceReport(**data.model_dump(), **meta)


def get_market_map(snapshots: dict[str, Snapshot], query: MarketRequest) -> MarketReport | PositionReport | SpaceReport:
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
    counts = None if query.sku else _participation_counts(result)
    page = MarketPage(**result.model_dump(exclude={"members"}), members=result.members[start:stop], participation=counts,
                      offset=start, next_offset=stop if stop < result.matches else None)
    w = Writer()
    pool = Suggestions(query.displayed_summary or "")
    summary = _describe(w, page, pool)
    if not query.sku:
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
    pool.offer("sum", 9, "跨战场的机型怎么统计？", "以机型为单位，同款可参与多个战场。看合计时取并集去重。", ref)
    pool.offer("size", 10, "能从机型数判断市场份额吗？", "还需要同渠道、同业务期的成交量额及可比市场分母。", ref)
    data = MarketData(version=page.version, summary=summary, market_map=page)
    title = LABELS.get(query.category_code, query.category_code) + "市场地图"
    identity = MarketInput.model_validate(query.model_dump(include=set(MarketInput.model_fields)) | {
        "sku": page.selection.sku,
    })
    meta = w.finish(data, title, ctx, "从市场查看战场成员，再按完整型号回查入场问题。", pool.choose(), identity)
    meta["provenance"] = meta["provenance"].model_copy(update={"weekly_version": page.weekly_version})
    return MarketReport(**data.model_dump(), **meta)
