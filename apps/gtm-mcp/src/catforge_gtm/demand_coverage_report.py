"""A single CI-03 receipt, paged after the cross-channel study is complete."""

from .brief import Presentation, Writer, answer
from .catalog import Record, Text, canonical_hash, require
from .categories import RoutingError
from .demand_coverage import CoverageScope, CoverageStudy, DemandGroup
from .product_layout_report import _number


class CoveragePage(CoverageScope):
    offset: int
    next_offset: int | None
    groups: tuple[DemandGroup, ...]
    # Keep evidence for the all-page findings even when their member rows are on other pages.
    examples: dict[Text, DemandGroup]


class CoverageData(Record):
    version: Text
    summary: Text
    consumer_map: CoveragePage
    limitations: tuple[Text, ...]

    @property
    def scope(self):
        return self.consumer_map.scope

    @property
    def weekly_edition(self):
        return self.consumer_map.weekly_edition


class CoverageReport(CoverageData, Presentation):
    pass


def _name(g):
    return f"{g.audience.name}在{g.scene.name}的{g.label}" + ("（关注点回退）" if g.need.startswith("concern:") else "")


def _amount(obs):
    return _number(obs.current.revenue, "元") if obs.skus else "无关联款"


def _scale(obs):
    t = obs.current
    return (f"{len(obs.skus)}款，销额{_amount(obs)}（实报{t.revenue_cells}/{t.expected_cells}格），"
            f"销量{_number(t.units, '台')}（实报{t.units_cells}/{t.expected_cells}格）")


def _who(s):
    if not s.own.skus and not s.reference.skus:
        return "未核实同题直接回应"
    parts = []
    for role, scope in (("我品", s.own), ("对手", s.reference)):
        if scope.skus:
            t = scope.current
            parts.append(f"{role}{len(scope.skus)}款，关联销额{_amount(scope)}（实报{t.revenue_cells}/{t.expected_cells}格）")
    return ("仅见一方同题回应，" if len(parts) == 1 else "双方均有同题回应，") + "。".join(parts)


def _headline(g, i):
    s = g.sales[i]
    extra = s.increment
    increment = ""
    if extra and extra.rank > 1:
        increment = (f"扣除更高名次后另有{len(extra.additional_skus)}款"
                     + (f"、实报{_number(extra.current.revenue, '元')}" if extra.additional_skus else "") + "。")
    return (f"{_name(g)}关联{_scale(s.associated)}。{_who(s)}。"
            f"全组{len(s.complete.skus)}款有完整五项依据，{len(s.unanswered.skus)}款待核回应。{increment}")


def _overlap(page):
    first = page.channels[0].overlap
    if not first:
        return "未见两组共用同一款机型。"
    rows = []
    for c in page.channels:
        pair = c.overlap
        rows.append(f"{c.channel}共有款销额{_amount(pair.shared)}，两侧独有分别为{_amount(pair.left_only)}和"
                    f"{_amount(pair.right_only)}，合看{_amount(pair.union)}。")
    return (f"{_name(page.examples[first.left])}与{_name(page.examples[first.right])}共用{len(first.shared.skus)}款，"
            f"其中{len(first.same_question_skus)}款在同一选购问题中出现。" + "".join(rows) + "不能把共有成交分给两个动机。")


def _source(page):
    lines, seen = [], set()
    for c in page.channels:
        for key in (*c.leaders[:1], c.own_example, c.reference_only):
            if not key or key in seen:
                continue
            seen.add(key)
            g = page.examples[key]
            proof = next((p for row in g.paths for p in row.proofs), None)
            if proof:
                role = "我品" if page.roster[proof.sku].role == "own" else "对手"
                lines.append(f"{_name(g)}可查{role}{proof.model}，标准“{proof.standard}”，厂家引文“{proof.quote}”。")
    # Never truncate a quote or attribute one response to the entire group.
    example = next((line for line in lines if len(line) <= 1050), None)
    if example:
        return example + "这是本款的直接回应，不能代表整组产品或实际购买原因。"
    if lines:
        return "厂家原文较长，请按首组明细核对同一问题、选择标准及卖点引文。"
    return "首组未核实直接回应。请核对客群、场景、同一选择标准和厂家原栏。"


def _remove(page):
    lines = []
    for i, c in enumerate(page.channels):
        if not c.leaders:
            continue
        g = page.examples[c.reference_only or c.leaders[0]]
        s = g.sales[i]
        if s.removed:
            remaining = _scale(s.remaining) if s.remaining.skus else "该组已无其他关联款，成交依赖单款"
            replies = (set(s.own.skus) | set(s.reference.skus)) - {s.removed}
            lines.append(f"{c.channel}的{_name(g)}移去已报销额最高的{page.roster[s.removed].model}后，"
                         f"{remaining}，还可核实{len(replies)}款同题回应。")
    return "".join(lines) or "没有足够的正销额记录，无法选择主力款做移除核查。"


def _examples(channels):
    keys = set()
    for c in channels:
        keys.update((*c.leaders, c.reference_only, c.own_example))
        keys.update(p.group for p in c.priority)
        if c.overlap:
            keys.update((c.overlap.left, c.overlap.right))
    return keys - {None}


def _findings(w, page):
    for i, c in enumerate(page.channels):
        show = dict.fromkeys((*c.leaders, c.reference_only, c.own_example))
        groups = [page.examples[k] for k in show if k]
        text = "".join(_headline(g, i) for g in groups) or "未见可按正销额或实报销量列出的组合。"
        if c.leading_count > 1:
            text = f"{c.leading_count}组实报销额并列最高，以下列举代表组合。" + text
        if c.priority:
            if len(c.priority) > 1:
                text += f"按同档对手实报销额有{len(c.priority)}项并列优先，以下举例。"
            for b in c.priority[:2]:
                text += (f"优先核查{_name(page.examples[b.group])}在{b.market}（价档{b.band}）能否承接{b.title}，"
                         f"同档对手{_scale(b.reference)}。")
        if not c.bands_available or not c.assigned:
            text += "仅列未分档关联成交，不能判断同档缺口。"
        w.add(c.channel, text, f"/consumer_map/channels/{i}", "同题成员、角色与同渠道周成交", "conditional")
    details = (
        ("跨组去重", "哪两组重复最多，合看多少？", _overlap(page), "/consumer_map/channels"),
        ("同题依据", "哪款能证明产品直接回应了需求？", _source(page), "/consumer_map/examples"),
        ("移除主力", "拿掉一款主力后还剩什么？", _remove(page), "/consumer_map/channels"),
    )
    questions = []
    for label, question, text, path in details:
        ref = w.add(label, text, path, "同版组合路径和成员并集", "conditional")
        questions.append(answer(question, text, ref))
    return questions


def describe_coverage(study: CoverageStudy, query) -> CoverageReport:
    header = study.header
    start, stop = query.offset, query.offset + query.limit
    if start and start >= header.total:
        raise RoutingError("需求组合页超出当前范围。")
    keys = _examples(header.channels)
    page = CoveragePage(**header.model_dump(), offset=start, next_offset=stop if stop < header.total else None,
                        groups=study.groups[start:stop], examples={g.key: g for g in study.groups if g.key in keys})
    w = Writer()
    questions = _findings(w, page)
    summary = " ".join(f"{c.channel}有{c.positive}组关联正销额，另有{c.units_only}组有销量但缺额。"
                       for c in page.channels)
    if len(page.channels) > 1:
        summary += "各渠道独立核查，不合计或推断跨渠道优势。"
    if len(page.windows.current) > 1:
        w.gaps.append("仅给所问期间的关联成交，核查同档布局需再指定一个业务周。")
    if not page.value_evidence:
        w.gaps.append("缺同版产品价值依据，暂不能核实哪方有直接回应。")
    w.gaps.append("渠道分列，量额各按实报格统计。仅见对手回应不证明独占，缺证不等于我品空缺。"
                  "同题关联不代表购买人数或动机。")
    unclassified = len(page.channels[0].unclassified.skus)
    period = "至".join(dict.fromkeys((page.windows.current[0], page.windows.current[-1])))
    context = (f"{period}，授权{len(page.roster)}款，"
               f"{unclassified}款未归入组合。{page.total}组按全量实报销额比较，明细分页。")
    data = CoverageData(version=page.version, summary=summary, consumer_map=page, limitations=w.gaps)
    meta = w.finish(data, "哪些需求有成交，谁在回应", context, "建议先核对关键款的适用客群、原文和成交归档。",
                    questions, query)
    return CoverageReport(**data.model_dump(), **meta)


def collect_coverage_pages(first, query, fetch, *, limit=20):
    """Only accept a complete ordered traversal of the same authorized projection."""
    require(query.view == "demand_coverage" and not query.offset and 1 <= limit <= 150
            and query.version in (None, first.version), "请从同版需求回应首页开始")
    skip = {"offset", "next_offset", "groups"}
    header = first.consumer_map.model_dump(exclude=skip)
    report, rows = first, []
    while True:
        page = report.consumer_map
        require(page.model_dump(exclude=skip) == header and page.version == report.version == first.version
                and page.channel == query.channel and page.scope.category_code == query.category_code
                and page.offset == query.offset == len(rows) and not report.reply and report.gaps == report.limitations
                and len(page.groups) == min(query.limit, page.total - len(rows)), "需求回应页范围、长度或顺序不一致")
        raw = report.model_dump(mode="json")
        signature = ["suggestions-v1", "CoverageData", {k: raw[k] for k in CoverageData.model_fields},
                     query.model_dump(mode="json", exclude={"ai", "follow_up", "version"}),
                     raw["report"], raw["follow_ups"], raw["provenance"]["evidence"]]
        require(canonical_hash(signature) == report.analysis_id, "需求回应页签名不符")
        rows.extend(page.groups)
        offset = len(rows) if len(rows) < page.total else None
        require(page.next_offset == offset, "需求回应明细缺页")
        if offset is None:
            keys = [r.key for r in rows]
            require(len(set(keys)) == page.total and canonical_hash(keys) == page.groups_sha256
                    and page.examples == {r.key: r for r in rows if r.key in _examples(page.channels)},
                    "需求组合重复、遗漏或错位")
            return tuple(rows)
        query = query.model_copy(update={"offset": offset, "limit": limit, "version": first.version})
        report = fetch(query)
