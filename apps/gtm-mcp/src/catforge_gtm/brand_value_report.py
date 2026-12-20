"""Read the brand value profile through the product value map tool's existing pages."""

from collections import Counter
from collections.abc import Iterable
from typing import Literal

from .brand_value import BrandProductValue, BrandValueEntry, BrandValueMember, ValueBreadth, summarize_value_breadth
from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, normalized, require
from .categories import RoutingError
from .semantic import Edition
from .value_brief import _literals


class BrandValuePage(Record):
    question_id: Literal["PR-01"] = "PR-01"
    method_version: Literal["1.1"] = "1.1"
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
    value_breadth: ValueBreadth
    selected_code: Text | None
    view: Literal["solutions", "members"]
    offset: int
    number_literals: dict[Text, Text] = {}
    values: tuple[BrandValueEntry, ...]
    members: tuple[BrandValueMember, ...]
    matches: int
    next_offset: int | None


class BrandValueReport(BrandValuePage, Presentation):
    pass


LIMIT = "当前只观察一个授权品类和冻结快照。品牌持续性、跨品类一致性和消费者品牌认知需补证。"
SCOPE = {"linked_parameters": "有关联参数", "manufacturer_only": "仅厂家表述", "check_parameters": "参数待核"}


def _titles(rows, codes):
    labels = [r.value.definition for r in rows if r.value.definition.code in codes]
    counts = Counter(d.title for d in labels)
    return "、".join(f"{d.title}（{d.code}）" if counts[d.title] > 1 else d.title for d in labels)


def _overview(brand, breadth, selected):
    n, k = breadth.authorized, breadth.mapped
    prefix = f"{brand}在本品类有{n}款授权产品，其中{k}款有直接价值证据。"
    if not k:
        return prefix + "暂无资料可判断多款共同价值。"
    row = breadth.rows[0]
    title = _titles(breadth.rows, breadth.top_codes)
    if selected:
        lead = f"所选价值“{title}”"
    elif row.common_to_mapped:
        lead = f"这{k}款共同支持{len(breadth.top_codes)}项价值，分别是{title}"
    elif row.repeated:
        lead = f"目前资料中覆盖最广的价值为{title}"
    else:
        lead = "仅见单款证据，不能判断多款重复。涉及" + title
    return prefix + f"{lead}。按有资料的产品算，每项覆盖{row.supported}/{k}，按全部授权产品算为{row.supported}/{n}。"


def _sensitivity(b):
    if not b.rows:
        return "尚无支持款，不能做删款检验。先补厂家原文及价值审阅。"
    r = b.rows[0]
    remaining = r.after_removal
    result = (f"上述各项分别移去一款支持产品后，覆盖变为{remaining}/{b.authorized - 1}。"
              if b.authorized > 1 else "移去唯一一款后没有可比机型。")
    if r.broad_candidate:
        result += "仍有多款且占剩余授权款过半，可列广覆盖候选。"
    elif r.repeated_after_removal:
        result += "多款仍重复，但未占剩余授权款过半。"
    elif r.repeated:
        result += "只剩一款，重复性依赖这两款。"
    else:
        result += "原有证据随该款消失。"
    if b.unmapped_skus:
        result += (f"若只补待核款资料，支持数可在{r.supported}至{r.upper_supported}款之间。"
                   "这是缺证范围，不能当成真实功能覆盖率。")
    return result


def _series(row):
    value = row.value
    names = "、".join(item.name for item in value.series[:4])
    if value.basis == "multiple_series":
        detail = f"跨{len(value.series)}个已确认系列（{names}）"
    elif value.basis == "one_series":
        detail = f"这些产品只涉及一个已确认系列（{names}）"
    elif names:
        detail = f"已确认{names}，其余系列待核"
    else:
        detail = "系列均待核"
    return f"{value.definition.title}有{row.supported}款支持，{detail}，系列待核{len(value.unknown_series_skus)}款。"


def _sample(b, row, example):
    key = row.value.definition.code
    member = b.roster[example.sku]
    proof = member.values[key][example.proof_index]
    # Long claims can end in an operating condition. Keep the complete quotation in the evidence.
    excerpt = f"厂家原文“{proof.quote}”" if len(proof.quote) <= 180 else "厂家原文较长，请对照完整引文核查使用条件"
    detail = f"{member.model}{excerpt}"
    if example.solution_index is None:
        return detail + "，实现方案待核。"
    point = proof.solutions[example.solution_index]
    return detail + f"，对应“{point.name}”（{SCOPE[point.evidence_scope]}）。"


def _implementation(b, row):
    value = row.value
    prefix = (f"{value.definition.title}在有资料的产品中占{row.supported}/{b.mapped}，"
              f"在全部授权产品中占{row.supported}/{b.authorized}，{row.with_solution}款可核方案。")
    if value.missing_solution_skus:
        prefix += f"{len(value.missing_solution_skus)}款有直接原文，具体方案待核。"
    if value.solutions:
        width = max(len(s.skus) for s in value.solutions)
        prefix += (f"共{len(value.solutions)}个方案标识，最广的单一方案覆盖{width}款"
                   + (f"（{len(row.widest_solutions)}项并列）" if len(row.widest_solutions) > 1 else "") + "。")
    return prefix + "".join(_sample(b, row, example) for example in row.examples)


def _common_solution(b):
    rows = [(r, s) for r in b.rows for s in r.value.solutions if s.code in r.widest_solutions and len(s.skus) > 1]
    if not rows:
        return "暂无至少两款共用同一方案标识的直接证据。价值相同也可能采用不同做法。"
    row, solution = rows[0]
    names = "、".join(b.roster[sku].model for sku in solution.skus[:5])
    return (f"例如{row.value.definition.title}的“{solution.name}”，共{len(solution.skus)}款，包括{names}。"
            "同一方案标识不能证明不同机型的技术效果相同。")


def _escape(text):
    return text.replace("~", "~0").replace("/", "~1")


def _describe(result, query):
    b = result.value_breadth
    w = Writer()
    root = "/value_breadth"
    covered = (f"本次{len(b.rows)}项价值。{len(b.unmapped_skus)}款价值待核，{result.unknown_series}款系列待核。"
               f"品类另有{result.unknown_brand_count}款品牌未知，未纳入品牌分母。"
               "待核不能解释成没有该功能。")
    weak = next((r for r in b.rows if not r.repeated), None)
    if weak:
        model = b.roster[weak.value.skus[0]].model
        covered += f"{len(b.single_codes)}项仅一款支持，例如{weak.value.definition.title}只见于{model}。"
    coverage = w.add("资料覆盖", covered, root, "同版 PR-03 授权成员和价值映射", "coverage")
    deleted = _sensitivity(b)
    sensitivity = w.add("移去一款后", deleted, root + "/rows", "移去一个支持款后重算全部授权款分母", "conditional")
    # Include the directly referenced column in addition to the aggregate, even off the current page.
    def add_case(index, label):
        row = b.rows[index]
        path = f"{root}/rows/{index}"
        ref = w.add(label, _implementation(b, row), path, "同一价值下按方案标识去重", "conditional")
        refs = [ref]
        for sample in row.examples:
            pointer = (f"{root}/roster/{_escape(sample.sku)}/values/{_escape(row.value.definition.code)}"
                       f"/{sample.proof_index}")
            proof = b.roster[sample.sku].values[row.value.definition.code][sample.proof_index]
            refs.append(w.cite(proof.quote, pointer, "本款厂家原栏 " + proof.source.evidence_id))
        w.findings[-1] = w.findings[-1].model_copy(update={"evidence_refs": tuple(refs)})
        return refs

    if result.members:
        models = "、".join(row.member.market.model for row in result.members)
        w.add("本页机型", f"命中{result.matches}款，本页{len(result.members)}款，含{models}。",
              "/members", "当前所选机型及原文", "coverage")
    for index in range(min(2, len(b.rows))):
        add_case(index, "代表做法" if not index else "另一项价值")
    if b.rows:
        note = _series(b.rows[0])
        if not weak:
            note += "本次所查价值均有多款支持。"
        if len(b.broad_codes) > len(b.top_codes):
            note += f"共{len(b.broad_codes)}项通过删款后的多数门槛。"
        w.add("系列和特例", note, root, "确认系列登记及逐款支持集合", "conditional")
    for i, row in enumerate(b.rows[2:8], 2):
        add_case(i, "方案补充 · " + row.value.definition.title)
    for i, row in enumerate(result.members):
        label = row.member.market.model
        w.add(label, f"本款关联{len(row.member.values)}项价值，系列为{row.series.name or '待核'}。",
              f"/members/{i}", "同版机型与原文")
    w.gaps.extend([LIMIT, "方案标识按原名归集。不同名称未必代表技术不同。厂家标称及参数联系不能替代性能实测。"])
    source = w.cite(LIMIT, "/longitudinal_evidence", "当前快照覆盖")
    shared = _common_solution(b)
    implementation = w.cite(shared, root + "/rows", "同方案机型及本款证据")
    series = _series(b.rows[0]) if b.rows else "缺少可供核对的价值。"
    questions = (
        answer("哪些机型共用方案？", shared, coverage, implementation),
        answer("去掉一款后还成立吗？", deleted, sensitivity, coverage),
        answer("跨了哪些系列，能说明长期持续吗？", series + LIMIT, coverage, source),
    )
    context = "按本品类主品牌登记统计。每项价值内及每个方案内按机型去重，同款可支持多项。"
    return w.finish(result, "品牌产品价值画像", context, "建议先补待核款的厂家原文，再查系列登记和历代资料。",
                    questions, query.model_copy(update={"brand": result.brand}))


def describe_brand_value(data: BrandProductValue, query) -> BrandValueReport:
    require(query.brand and query.category_code == data.scope.category_code
            and (not query.version or query.version == data.version)
            and normalized(query.brand.strip()) == normalized(data.brand), "品牌、品类或版本不符")
    breadth = summarize_value_breadth(data, query.value_code)
    # Replayed snapshots can be deserialized with a different object-key order.
    if query.view == "members":
        skus = breadth.rows[0].value.skus if query.value_code else sorted(breadth.roster)
        rows = tuple(data.members[sku] for sku in skus)
    else:
        rows = tuple(sorted((r.value for r in breadth.rows), key=lambda v: (-len(v.skus), v.definition.code)))
    if query.offset and query.offset >= len(rows):
        raise RoutingError("当前品牌页已超出范围。")
    end = query.offset + query.limit
    page = rows[query.offset:end]
    result = BrandValuePage(
        version=data.version, scope=data.scope, summary=_overview(data.brand, breadth, query.value_code),
        brand=data.brand, editions=data.editions, view=query.view, selected_code=query.value_code, offset=query.offset,
        authorized_members=len(data.members), unmapped=len(data.unmapped_skus), value_breadth=breadth,
        unknown_series=len(data.unknown_series_skus), unknown_brand_count=data.unknown_brand_count,
        values=page if query.view != "members" else (), members=page if query.view == "members" else (),
        matches=len(rows), next_offset=end if end < len(rows) else None)
    literals = dict(_literals(result.model_dump(mode="json")))
    result = result.model_copy(update={"number_literals": literals})
    return BrandValueReport(**result.model_dump(), **_describe(result, query))


def collect_brand_pages(pages: Iterable[BrandValueReport]) -> tuple[BrandValueEntry | BrandValueMember, ...]:
    rows = []
    baseline = None
    offset = 0
    for page in pages:
        header = (page.scope, page.brand, page.version, page.editions, page.view, page.selected_code,
                  page.matches, page.value_breadth)
        if baseline is None:
            baseline = header
        require(header == baseline and page.offset == offset, "品牌价值页范围或版本不一致")
        parts = page.members if page.view == "members" else page.values
        require((parts or not page.matches) and not (page.values and page.members), "品牌价值分页内容不符")
        rows.extend(parts)
        offset = page.next_offset
        require(len(rows) <= page.matches and offset == (len(rows) if len(rows) < page.matches else None),
                "品牌价值页游标错误")
    require(baseline and offset is None, "品牌价值分页不完整")
    breadth = baseline[-1]
    if baseline[4] == "members":
        expected = breadth.rows[0].value.skus if baseline[5] else sorted(breadth.roster)
        require([r.member.market.sku for r in rows] == list(expected), "机型名单错位")
        for row in rows:
            m = row.member
            source = breadth.roster[m.market.sku]
            require((m.market.model, m.market.brand, m.role, m.coverage, m.values, row.series) ==
                    (source.model, source.brand, source.role, source.coverage, source.values, source.series),
                    "机型证据错位")
    else:
        require(rows == sorted((r.value for r in breadth.rows), key=lambda v: (-len(v.skus), v.definition.code)),
                "品牌价值分页错位")
    return tuple(rows)
