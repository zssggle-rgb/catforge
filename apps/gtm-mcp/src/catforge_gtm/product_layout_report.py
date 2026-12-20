"""Paged ProductLayout in the shared consumer and product evidence endpoint."""

from collections import Counter
from typing import Literal

from pydantic import model_serializer

from .brief import Presentation, Writer, answer
from .catalog import Record, Text, canonical_hash, require
from .categories import RoutingError
from .layout_findings import LayoutAnalysis, describe_overlap, section_key
from .product_layout import ProductLayout

LayoutSection = Literal["coverage", "members", "overlaps"]
STATUS = {"covered": "本品有同题覆盖", "data_unknown": "本品证据待核",
          "observed_gap": "当前未查到本品同题覆盖", "no_own_in_observed_band": "本期本品无同档记录"}


class LayoutPage(ProductLayout):
    section: LayoutSection
    authorized: int
    totals: dict[LayoutSection, int]
    status_counts: dict[Text, int]
    offset: int
    next_offset: int | None


class LayoutData(Record):
    version: Text
    summary: Text
    product_layout: LayoutPage
    analysis: LayoutAnalysis | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.analysis is None:
            data.pop("analysis", None)
        return data

    @property
    def weekly_edition(self):
        return self.analysis.weekly_edition if self.analysis else None

    @property
    def scope(self):
        return self.product_layout.scope


class LayoutReport(LayoutData, Presentation):
    pass


def describe_layout(layout: ProductLayout, query, analysis: LayoutAnalysis | None = None) -> LayoutReport:
    parts = {"coverage": layout.coverage, "members": tuple(layout.members), "overlaps": layout.overlaps}
    selected = parts[query.section]
    if query.offset and query.offset >= len(selected):
        raise RoutingError("布局页超出当前范围。")
    stop = query.offset + query.limit
    rows = selected[query.offset:stop]
    page = LayoutPage(
        **layout.model_dump(exclude={"coverage", "members", "overlaps"}),
        coverage=rows if query.section == "coverage" else (),
        members={sku: layout.members[sku] for sku in rows} if query.section == "members" else {},
        overlaps=rows if query.section == "overlaps" else (),
        section=query.section, authorized=len(layout.members), totals={key: len(value) for key, value in parts.items()},
        status_counts=dict(Counter(cell.status for cell in layout.coverage)),
        offset=query.offset, next_offset=stop if stop < len(selected) else None)
    if analysis is not None:
        return _brief(layout, page, analysis, query)
    summary = (f"{layout.channel} {layout.week} 的授权范围含 {page.authorized} 款，"
               f"{page.totals['coverage']} 个有同题证据的布局组合。")
    if len(layout.unknown_band) == page.authorized:
        summary = f"{layout.channel} {layout.week} 的授权范围含 {page.authorized} 款，缺可核档位，不能判断同档覆盖。"
    w = Writer()
    for key in STATUS:
        if key in page.status_counts:
            w.add(STATUS[key], f"{page.status_counts[key]} 个组合。", f"/product_layout/status_counts/{key}",
                  "同渠道同档的本品及参考成员", "coverage")
    for i, row in enumerate(page.coverage[:3]):
        name = f"{layout.values[row.value]} · {layout.needs[row.need]}"
        w.add(name, f"{row.market} · {row.band}。{STATUS[row.status]}。本品 {len(row.own)} 款，"
              f"参考 {len(row.market_reference)} 款。", f"/product_layout/coverage/{i}",
              "同款同题与 MR-04 分档", "conditional")
    notes = (f"价带待核 {len(layout.unknown_band)} 款，价值待核 {len(layout.unknown_value)} 款，"
             f"需求待核 {len(layout.unknown_need)} 款。同档本品组合有 {len(layout.overlaps)} 对交集。")
    w.gaps.append(notes)
    w.gaps.append("本期观察档位内的缺项仍需核对产品规格和市场完整覆盖。")
    ref = w.add("覆盖范围", summary, "/product_layout/authorized", "本品名单及授权品类范围")
    gap_ref = w.cite(notes, "/product_layout/unknown_band", "价带和同题证据覆盖")
    overlap = w.cite(f"同档本品组合共有 {len(layout.overlaps)} 对非空交集。", "/product_layout/totals/overlaps", "同档交并集")
    questions = (
        answer("如何核对本期覆盖范围？", summary + "切换到成员页即可逐款核对。", ref),
        answer("资料待核怎样进入布局表？", notes, gap_ref),
        answer("如何查看本品定位重叠？", "切换到重叠页看同档本品组合的证据交集和并集。", overlap),
    )
    data = LayoutData(version=layout.version, summary=summary, product_layout=page)
    meta = w.finish(data, "产品布局与价值覆盖", "按同周、同渠道、同题证据核对布局。", w.gaps[-1], questions, query)
    return LayoutReport(**data.model_dump(), **meta)


def _number(n, unit):
    if n is None:
        return "未知"
    value = format(n, ",f")
    return (value.rstrip("0").rstrip(".") if "." in value else value) + unit


def _sales(scope):
    t = scope.current
    if not scope.skus:
        return "没有可核成员"
    return (f"{len(scope.skus)} 款，观察销量{_number(t.units, '台')}、销额{_number(t.revenue, '元')}"
            f"（量额各有 {t.units_cells}/{t.expected_cells}、{t.revenue_cells}/{t.expected_cells} 条记录）")


def _names(layout, pairs):
    labels = [layout.values[v] + " × " + layout.needs[n] for v, n in pairs[:2]]
    return "、".join(labels) + (f"等 {len(pairs)} 项" if len(pairs) > 2 else "") if labels else "未见已证组合"


def describe_member(layout, m):
    role = "本品" if m.role == "own" else "参考款"
    return (f"{m.model} 为{role}，{m.market or '市场待核'}，{m.band or '档位待核'}，"
            f"{'登记系列为' + m.series if m.series else '系列待核'}。"
            f"同题回应 {len(m.pairs)} 项，{_names(layout, [(p.value, p.need) for p in m.pairs])}。")


def _overlap(layout, result):
    pair = result.pair
    left, right = (layout.members[sku].model for sku in pair.own_skus)
    scope = (f"{pair.market} · {pair.band}，{left}与{right}的已证组合交集占并集 "
             f"{len(pair.combinations)}/{pair.union_count}，共同有{_names(layout, pair.combinations)}。")
    for model, extra, risk in ((left, result.left_only, result.left_at_risk),
                               (right, result.right_only, result.right_at_risk)):
        scope += (f"{model} 相对另一款独有 {len(extra)} 项"
                  + (f"（{_names(layout, extra)}）" if extra else "")
                  + f"，计入同档其他本品后，移走该款会失去 {len(risk)} 项已证回应。")
    return scope


def _proof(proof):
    people = "、".join(proof.audiences[:2]) or "客群待核"
    scene = "、".join(proof.scenes[:2]) or "场景待核"
    conditions = "、".join(proof.prerequisites[:2]) or "前提待核"
    quote = f"「{proof.quote}」" if len(proof.quote) <= 90 else "可回查该方案原文"
    return (f"{proof.model} 对应{people}、{scene}。选购问题「{proof.question}」按「{proof.standard}」核对，"
            f"直接回应为{proof.solution}，厂家依据{quote}。{conditions}，支持范围为{proof.support or '待核'}。")


def _case(layout, a, g, case):
    title = f"{g.market or '市场待核'} · {g.band or '未分档'}，{layout.values[g.value]} × {layout.needs[g.need]}"
    label = STATUS[g.status] if g.band else "只核同题供给"
    own, reference = a.observations[g.own], a.observations[g.reference]
    text = f"{title}，{label}。本品{_sales(own)}。参考款{_sales(reference)}。"
    if g.band and len(own.skus) == 1:
        text += "该档仅一款本品有直接回应，移走后将失去该项已证覆盖。"
    if len(reference.skus) == 1 and not own.skus:
        text += "仅一款参考机型有该项记录，去掉它就没有这条参考依据。"
    if g.review == "investigate":
        text += "参考款有正成交及可查标准，优先核实本品规格，不能认定本品无法满足。"
    elif g.review == "check_data" and not g.comparable:
        text += "参考款的可比标准或关联配置仍需核验。"
    for proof in (case.own, case.reference):
        if proof:
            text += _proof(proof)
    possible = sorted(set(g.unresolved) | set(g.partial))
    if possible:
        sku = possible[0]
        text += f"另有 {len(possible)} 款本品可能影响判断，先查{layout.members[sku].model}，{case.own_checks[sku]}。"
    return text


def _brief(layout, page, a, query):
    w = Writer()

    def support(*paths):
        row = w.findings[-1]
        refs = (*row.evidence_refs, *(w.cite(row.detail, path, source) for path, source in paths))
        w.findings[-1] = row.model_copy(update={"evidence_refs": refs})
        return refs

    rows = a.observations
    by_key = {g.key: (i, g) for i, g in enumerate(a.groups)}
    has_band = bool(page.authorized - len(page.unknown_band))
    scope = f"{layout.channel} {layout.week}，授权 {page.authorized} 款，含 {sum(m.role == 'own' for m in a.roster.values())} 款本品。"
    if not has_band:
        reason = "缺少同版可用价带分界" if not a.comparable_bands else "本周没有可分档的正成交"
        conclusion = reason + "，无法判断同档缺位或定位重合，先核对同题产品回应。"
    elif page.section == "overlaps":
        conclusion = f"同档本品有 {len(layout.overlaps)} 对已证组合重合，先看各自独有的需求。"
    elif a.priority.order:
        conclusion = f"优先核查 {len(a.priority.order)} 个有参考成交、未见同档本品回应的组合。"
    elif page.totals["coverage"]:
        conclusion = "没有同时具备直接证据和可比条件的优先缺口，先核查已有回应和资料缺项。"
    else:
        conclusion = "已分档机型未核到同题组合，不能据此断言没有需求。"
    summary = scope + conclusion
    counts = "，".join(f"{name} {page.status_counts.get(status, 0)} 个" for status, name in STATUS.items())
    note = (f"{counts}。其中仅一款本品承接的有 {a.single_own} 个。" if has_band else conclusion)
    w.add("同档判断", note, "/product_layout/status_counts", "全表同档状态及可判边界", "coverage")
    support(("/analysis/comparable_bands", "同版分界可用性"), ("/product_layout/unknown_band", "未分档成员"),
            ("/analysis/single_own", "仅一款承接的已证组合"))
    supply = (f"同周同渠道授权品类{_sales(rows[a.authorized_market])}。"
              f"同一选购问题及其直接回应可核的本品{_sales(rows[a.own_supply])}。"
              f"参考款{_sales(rows[a.reference_supply])}。合并去重后{_sales(rows[a.supply_union])}。")
    if a.priority.order:
        first = a.priority.order[0]
        tied = sum(row.rank == first.rank for row in a.priority.order)
        supply += (f"优先核查组合的参考机型并集{_sales(rows[a.priority_union])}。"
                   + (f"首位并列 {tied} 组。" if tied > 1 else ""))
    w.add("逐款去重的成交", supply, "/analysis/observations", "同渠道、同周 MR-04 机型集合")
    total_refs = support(("/analysis/roster", "授权成员及角色"), ("/analysis/priority", "优先项与并列去重"))
    demand = (f"另有 {len(a.unanswered)} 个需求组存在尚未对上价值原文的问题，涉及机型{_sales(rows[a.unlinked_demand])}。"
              "同款其他问题可能已有回应，两处不能相加。")
    w.add("待查的选购问题", demand, "/analysis/unanswered", "CI-03 同题链接与 PR-03 对齐结果", "coverage")
    support((f"/analysis/observations/{a.unlinked_demand}", "未对上原文的机型成交"))
    for i, case in enumerate(a.cases):
        j, group = by_key[case.key]
        label = {"investigate": "优先核查", "covered": "已有回应", "check_data": "可能改判",
                 "unbanded": "未分档实例"}[group.review]
        if group.review == "unbanded" and case.own:
            label = "未分档本品"
        detail = _case(layout, a, group, case)
        w.add(label, detail, f"/analysis/cases/{i}", "同题标准、直接卖点与厂家原文", "conditional")
        support((f"/analysis/groups/{j}", "同题供给与待核本品"),
                (f"/analysis/observations/{group.own}", "本品观察"),
                (f"/analysis/observations/{group.reference}", "参考款观察"))
    unresolved = f"市场待核 {len(page.unknown_market)} 款，档位待核 {len(page.unknown_band)} 款，"
    unresolved += (f"价值待核 {len(page.unknown_value)} 款，需求待核 {len(page.unknown_need)} 款，"
                   f"两侧有资料但未建立同题回应 {len(page.unlinked)} 款。以上机型可能重合。")
    if a.checks:
        check = a.checks[0]
        unresolved += f"先查{a.roster[check.sku].model}的{'、'.join(check.reasons)}。"
        if check.affected:
            unresolved += (f"关联 {check.affected} 个待核组合，其中 {check.sole_unknown} 个只有这一款本品待核。"
                           "仍须补证重算，不能直接转成已覆盖。")
    series = sum(bool(m.series) for m in a.roster.values())
    unresolved += f"有确认系列的共 {series} 款，未登记的不按型号前缀推定。"
    w.add("先补哪些资料", unresolved, "/analysis/checks", "可改变判断的本品与未知项", "coverage")
    check_refs = support(("/analysis/roster", "系列、市场和档位登记"), ("/product_layout/unknown_value", "价值待核"),
                         ("/product_layout/unknown_need", "需求待核"), ("/product_layout/unlinked", "同题待核"))
    extra = (_overlap(layout, a.overlap) if a.overlap else
             "同档范围未核到已证组合重合的本品对，不能据此判断互补。" if has_band else
             "缺可核的同档范围，不能对照定位重合或独有组合。")
    w.add("本品定位对照", extra, "/analysis/overlap" if a.overlap else "/product_layout/totals/overlaps",
          "同档组合交并、差集及第三款承接", "conditional")
    overlap_refs = support(("/product_layout/unknown_band", "定位比较范围"), ("/analysis/groups", "同档其他承接款"))
    for sku, m in list(page.members.items())[:3]:
        key = sku.replace("~", "~0").replace("/", "~1")
        w.add("成员明细", describe_member(layout, m), "/product_layout/members/" + key, "系列登记、角色和直接回应")
    for i, row in enumerate(page.overlaps[:3]):
        w.add("重叠明细", _overlap(layout, describe_overlap(layout, row)), f"/product_layout/overlaps/{i}",
              "同档定位和独有需求", "conditional")
    for i, row in enumerate(page.coverage[:3]):
        w.add("覆盖明细", f"{row.market} · {row.band}，{layout.values[row.value]} × {layout.needs[row.need]}。"
              f"{STATUS[row.status]}。本品 {len(row.own)} 款，参考 {len(row.market_reference)} 款，待核 {len(row.unresolved)} 款。",
              f"/product_layout/coverage/{i}", "当页同题组合", "conditional")
    w.gaps.extend(["同款、同题、同一选择标准的直接回应只说明有供给，不能证明满足全部条件、购买动机或新增销量。",
                   "成交按机型、周和渠道去重。组合可重合，新增只扣除严格排在前面的组，并列共用同一基准。",
                   "定位重合只用于核查，不能据此合并产品或决定上下市。"])
    if query.offset or page.next_offset is not None:
        w.gaps.append(f"优先项按全表计算。本页明细从第 {query.offset + 1} 项开始，共 {page.totals[page.section]} 项。")
    questions = (
        answer("哪款资料会改变这个判断？", unresolved, *check_refs),
        answer("参考成交去重了吗？", supply + "同一机型同周同渠道只计一次，多组按并集取原始成交。", *total_refs),
        answer("两个型号各自还覆盖什么？", extra, *overlap_refs),
    )
    data = LayoutData(version=layout.version, summary=summary, product_layout=page, analysis=a)
    meta = w.finish(data, "产品布局、价值覆盖与空缺", "按完整授权品类核对，按单周单渠道看本品与参考机型。",
                    "建议先查未分档本品及同题原文，再核实相同条件下的适用规格。", questions, query)
    return LayoutReport(**data.model_dump(), **meta)


def collect_layout_pages(first: LayoutReport, query, fetch, *, limit=150):
    """Reconstruct one section from signed, ordered pages of one authorized study."""
    page = first.product_layout
    a = first.analysis
    require(query.layout_insights and a and not query.offset and 1 <= limit <= 150
            and query.version in (None, first.version), "请从同版布局研究首页开始")
    expected = a.section_keys[query.section]
    require(len(set(expected)) == len(expected) == page.totals[query.section], "专题成员重复或不完整")
    params = {"coverage", "members", "overlaps", "offset", "next_offset"}
    baseline = page.model_dump(exclude=params)
    report, result = first, []
    while True:
        page = report.product_layout
        require(page.model_dump(exclude=params) == baseline and report.analysis == a
                and page.section == query.section and page.channel == query.channel and page.version == first.version
                and page.offset == query.offset == len(result) and not report.reply, "布局页范围、版本或顺序不一致")
        raw = report.model_dump(mode="json")
        signed = ["suggestions-v1", "LayoutData", {k: raw[k] for k in LayoutData.model_fields},
                  query.model_dump(mode="json", exclude={"ai", "follow_up", "version"}),
                  raw["report"], raw["follow_ups"], raw["provenance"]["evidence"]]
        require(canonical_hash(signed) == report.analysis_id, "布局页查询或证据签名不一致")
        selected = tuple(getattr(page, query.section))
        require(tuple(map(section_key, selected)) == expected[query.offset:query.offset + query.limit],
                "专题成员遗漏、重复或错位")
        result.extend(page.members.values() if page.section == "members" else selected)
        offset = len(result) if len(result) < len(expected) else None
        require(page.next_offset == offset, "专题缺页或错页")
        if offset is None:
            return tuple(result)
        query = query.model_copy(update={"offset": offset, "limit": limit, "version": first.version})
        report = fetch(query)
