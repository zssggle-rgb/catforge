"""Read only the current SKU's semantic paths. A claim is not a verified specification."""

from collections import defaultdict
from typing import Literal

from .catalog import Material, Record, known
from .comparison import ParameterPair, ProductComparison
from .knowledge import Knowledge


class Concept(Record):
    node: str
    kind: str
    code: str
    name: str
    quote: str | None = None
    origin: str | None = None
    conditions: str | None = None


class Link(Record):
    source: str
    name: str
    target: str


class Location(Record):
    column: str
    role: str | None
    rank: int | None
    matches: tuple[Literal["title", "body"], ...]


class Response(Record):
    position: int
    axes: tuple[str, ...]
    standard: str
    point: str | None
    claim: str | None
    prerequisites: tuple[str, ...]
    support: str | None
    sources: tuple[Location, ...]
    unresolved: tuple[str, ...]
    parameters: tuple[str, ...]


class Topic(Record):
    number: str
    node: str
    text: str
    factor: str
    role: str
    paths: tuple[Response, ...]
    ranks: tuple[int, ...]
    positioning: tuple[str, ...]
    other_columns: tuple[str, ...]
    status: Literal["ranked", "outside_ranked_copy", "no_direct_response", "incomplete"]


class ProductStory(Record):
    sku: str
    periods: tuple[str, ...]
    audiences: tuple[Material, ...]
    columns: tuple[Material, ...]
    concepts: tuple[Concept, ...]
    links: tuple[Link, ...]
    topics: tuple[Topic, ...]
    gaps: tuple[str, ...]


class Axis(Record):
    axis: str
    own: Topic
    other: Topic
    configuration: dict[str, str]
    gaps: tuple[str, ...]


class ConceptOverlap(Record):
    kind: str
    common: tuple[str, ...]
    own_only: tuple[str, ...]
    other_only: tuple[str, ...]


class Understanding(Record):
    own: ProductStory
    other: ProductStory | None
    overlap: tuple[ConceptOverlap, ...]
    axes: tuple[Axis, ...]
    gaps: tuple[str, ...]


def _concept(d):
    label = "场景" if d.kind == "sku_parsed_scene" else "任务"

    def attr(key):
        value = d.attributes.get(key)
        return value if isinstance(value, str) and known(value) else None

    return Concept(
        node=d.node,
        kind=d.kind,
        code=d.code,
        name=attr("本款" + label) or d.title,
        quote=attr("厂家" + label + "引文"),
        origin=attr("来源性质"),
        conditions=attr("本任务比较前提"),
    )


def _location(column, excerpt):
    names = (("title", column.label), ("body", column.value))
    hits = [k for k, t in names if isinstance(t, str) and excerpt and excerpt in t]
    return Location(
        column=column.evidence_id,
        role=column.role,
        matches=hits,
        rank=column.display_rank if column.role == "商详卖点" and (column.display_rank or 0) > 0 else None,
    )


def _topic(question, paths):
    sources = [s for p in paths for s in p.sources]
    ranks = sorted({s.rank for s in sources if s.rank})
    pos = sorted({s.role for s in sources if s.role and "定位" in s.role})
    other = sorted({s.role for s in sources if s.role and "定位" not in s.role and s.role != "商详卖点"})
    incomplete = any(p.unresolved for p in paths) or any(
        not s.role or (s.role == "商详卖点" and not s.rank) for s in sources
    )
    status = (
        "incomplete"
        if incomplete
        else "ranked"
        if ranks
        else "outside_ranked_copy"
        if sources
        else "no_direct_response"
    )
    return Topic(
        number=question.number,
        node=question.node,
        text=question.text,
        factor=question.factor,
        role=question.role,
        paths=paths,
        ranks=ranks,
        positioning=pos,
        other_columns=other,
        status=status,
    )


def story(product: Knowledge):
    cols = {m.evidence_id: m for m in product.materials if m.kind in ("selling_point", "positioning")}
    audience = tuple(m for m in product.materials if m.kind == "audience_text")
    concepts = tuple(
        _concept(d)
        for d in product.definitions
        if d.domain in ("audience", "scene", "task") or d.kind == "sku_parsed_selling_point"
    )
    points = {c.code: c.node for c in concepts if c.kind == "sku_parsed_selling_point"}
    refs, params, links = {}, defaultdict(set), []
    for edge in product.relations:
        if edge.name == "提炼自":
            refs[edge.source, edge.evidence["evidence_id"]] = edge
        elif edge.name == "关联本款参数" and edge.evidence.get("field"):
            params[edge.source].add(edge.evidence["field"])
        elif edge.domain in ("audience", "scene", "task") or edge.name in ("同题目标客群", "使用场景", "用户任务"):
            links.append(Link(source=edge.source, name=edge.name, target=edge.target))
    topics = []
    for q in product.questions:
        paths = []
        for p in q.paths:
            node = points.get(p.point)
            sources, missing = [], []
            for ref in p.evidence_ids if p.point else ():
                edge = refs.get((node, ref))
                if not edge or edge.target not in cols:
                    missing.append(ref)
                else:
                    sources.append(_location(cols[edge.target], edge.evidence.get("excerpt")))
            paths.append(
                Response(
                    position=p.position,
                    axes=p.common,
                    standard=p.standard,
                    point=p.point,
                    claim=p.response,
                    prerequisites=p.prerequisites,
                    support=p.support,
                    sources=sources,
                    unresolved=missing,
                    parameters=sorted(params[node]),
                )
            )
        topics.append(_topic(q, paths))
    periods = sorted({m.period for m in (*cols.values(), *audience) if m.period})
    gaps = list(product.gaps)
    if not audience:
        gaps.append("缺厂家目标人群原文")
    for kind, label in (("sku_parsed_task", "任务"), ("sku_parsed_scene", "场景")):
        if not any(c.kind == kind for c in concepts):
            gaps.append("未读到本款解析" + label)
    return ProductStory(
        sku=product.identity.sku,
        periods=periods,
        audiences=audience,
        columns=tuple(cols.values()),
        topics=topics,
        concepts=concepts,
        links=links,
        gaps=gaps,
    )


def _fields(topic):
    return {field for p in topic.paths for field in p.parameters}


def _config(field, pair: ParameterPair | None, a, b):
    if not pair or field not in _fields(a) & _fields(b):
        return "one_sided_link"
    if not pair.definition or pair.definition.status != "已确认" or "待核" in (pair.definition.unit or ""):
        return "unknown"
    return pair.comparison


def understanding(products, pair: ProductComparison | None):
    own = story(products[0])
    if not pair:
        return Understanding(own=own, other=None, overlap=(), axes=(), gaps=())
    other = story(products[1])
    gaps = []
    if not own.periods or not other.periods or own.periods != other.periods or len(own.periods) > 1:
        gaps.append("两侧资料期不同或不确定，仅比较所见版本")
    overlap = []
    for kind in ("common_audience", "common_scene", "common_task"):
        a, b = ({c.node for c in s.concepts if c.kind == kind} for s in (own, other))
        overlap.append(
            ConceptOverlap(kind=kind, common=sorted(a & b), own_only=sorted(a - b), other_only=sorted(b - a))
        )
    axes = []
    for row in pair.rows:
        if row.basis != "shared_axis":
            continue
        for axis in row.axes:
            # Recompute placements for the actual shared paths, never borrow another axis' rank.
            lhs, rhs = (
                _topic(t, [p for p in t.paths if axis in p.axes])
                for side, num in ((own, row.left), (other, row.right))
                for t in side.topics
                if t.number == num
            )
            fields = sorted(_fields(lhs) | _fields(rhs))
            config = {f: _config(f, pair.parameters.get(f), lhs, rhs) for f in fields}
            missing = [] if fields else ["共同主张没有可对齐的配置依据"]
            if any(v in ("unknown", "one_sided_link") for v in config.values()):
                missing.append("部分参数未确认或仅一侧关联")
            if any(t.status in ("incomplete", "no_direct_response") for t in (lhs, rhs)):
                missing.append("至少一侧缺完整的直接回应依据")
            axes.append(Axis(axis=axis, own=lhs, other=rhs, configuration=config, gaps=missing))
    return Understanding(own=own, other=other, axes=axes, overlap=overlap, gaps=gaps)


def position(topic):
    parts = list(topic.positioning)
    if topic.ranks:
        parts.append("商详第 " + "、".join(map(str, topic.ranks)) + " 项")
    parts.extend(topic.other_columns)
    if topic.status == "outside_ranked_copy":
        parts.append("未定位到有序商详")
    if topic.status == "incomplete":
        parts.append("部分栏目或序号待核")
    return "、".join(parts) or "未找到直接回应"
