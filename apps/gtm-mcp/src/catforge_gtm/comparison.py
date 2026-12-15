"""One authorized T7/T8 pair. Shared axes are candidates, never semantic equivalence."""

from collections import defaultdict
from typing import Literal

from .catalog import Material, Product, ProductScope, Record, Selector, Text, known, require
from .conditions import Scenario, ScenarioResult, evaluate
from .knowledge import Knowledge, ParameterInfo, read_t7, read_t8
from .release import Snapshot
from .semantic import Domain, Edition, Question


class Placement(Record):
    question: Question
    columns: tuple[Text, ...]
    ranks: tuple[int, ...]
    unresolved: tuple[Text, ...]
    confidence: Literal["direct", "incomplete", "no_direct_response"]


class Coverage(Record):
    questions: int
    top3: int
    top5: int
    incomplete: int


class Side(Record):
    identity: Product
    columns: tuple[Material, ...]
    unlinked_columns: tuple[Text, ...]
    questions: tuple[Placement, ...]
    by_role: dict[str, Coverage]
    gaps: tuple[str, ...]


class Row(Record):
    left: str | None
    right: str | None
    axes: tuple[Text, ...] = ()
    candidates: tuple[Text, ...] = ()
    basis: Literal["shared_axis", "ambiguous", "unmapped", "no_counterpart", "coverage_unknown"]
    both_top3: tuple[Text, ...] = ()
    both_top5: tuple[Text, ...] = ()


class ParameterPair(Record):
    definition: ParameterInfo | None
    left: Material | None
    right: Material | None
    comparison: Literal["same_recorded_value", "different_recorded_value", "unknown"]


class ProductComparison(Record):
    version: Text
    scope: ProductScope
    editions: dict[Domain, Edition]
    other_role: Literal["own", "competitor"]
    left: Side
    right: Side
    rows: tuple[Row, ...]
    parameters: dict[str, ParameterPair]
    scenarios: tuple[ScenarioResult, ...]


def _rank(column: Material) -> int | None:
    if column.kind == "selling_point" and column.display_rank and column.display_rank > 0:
        return column.display_rank
    return None


def product_side(product: Knowledge):
    columns = tuple(m for m in product.materials if m.kind in ("positioning", "selling_point"))
    # T2 verified question -> parsed point -> material. Resolve by the original fact node,
    # not by column number, ordering, a phrase, or a point identifier on a different SKU.
    source = {}
    for relation in product.relations:
        if relation.name == "提炼自":
            ref = relation.evidence["evidence_id"]
            require(source.setdefault(ref, relation.target) == relation.target, "原始栏目引用有歧义")
    used, questions, shown = set(), [], {}
    by_role = defaultdict(list)
    for q in product.questions:
        refs = {ref for path in q.paths if path.point for ref in path.evidence_ids}
        ids = {source.get(ref) for ref in refs}
        matched = tuple(c for c in columns if c.evidence_id in ids)
        resolved = tuple(c.evidence_id for c in matched)
        used.update(resolved)
        ranks = {c.evidence_id: _rank(c) for c in matched}
        missing = tuple(sorted(ref for ref in refs if source.get(ref) not in ranks))
        confidence = "direct" if refs else "no_direct_response"
        if missing or any(c.role == "商详卖点" and not _rank(c) for c in matched):
            confidence = "incomplete"
        placement = Placement(question=q, columns=resolved, ranks=sorted({r for r in ranks.values() if r}),
                              unresolved=missing, confidence=confidence)
        questions.append(placement)
        by_role[q.role].append(placement)
        for path in q.paths:
            if path.point:
                for ref in path.evidence_ids:
                    if rank := ranks.get(source.get(ref)):
                        for axis in path.common:
                            key = q.number, axis
                            shown[key] = min(shown.get(key, rank), rank)
    coverage = {
        role: Coverage(questions=len(items), top3=sum(bool(i.ranks and i.ranks[0] <= 3) for i in items),
                       top5=sum(bool(i.ranks and i.ranks[0] <= 5) for i in items),
                       incomplete=sum(i.confidence != "direct" for i in items))
        for role, items in by_role.items()
    }
    return Side(identity=product.identity, columns=columns, questions=questions, by_role=coverage,
                unlinked_columns=[c.evidence_id for c in columns if c.evidence_id not in used],
                gaps=product.gaps), shown


def _axes(side: Side):
    return {i.question.number: {a for p in i.question.paths for a in p.common if known(a)}
            for i in side.questions}


def _rows(left, right, left_shown, right_shown):
    a, b = _axes(left), _axes(right)
    links = defaultdict(dict)
    reverse = defaultdict(dict)
    for i, first in a.items():
        for j, other in b.items():
            if common := first & other:
                links[i][j] = reverse[j][i] = sorted(common)

    def separate(i, axes, candidates, available, is_left):
        basis = ("coverage_unknown" if not available else "ambiguous" if candidates
                 else "unmapped" if not axes else "no_counterpart")
        return Row(left=i if is_left else None, right=None if is_left else i, basis=basis,
                   candidates=tuple(candidates), axes=sorted(axes))

    paired = set()
    for i, axes in a.items():
        if len(links[i]) == 1:
            j, common = next(iter(links[i].items()))
            if len(reverse[j]) == 1:
                paired.add(j)
                # Both ranks must support this axis, not a different path of a multi-part question.
                ranks = {c: max(left_shown[i, c], right_shown[j, c]) for c in common
                         if (i, c) in left_shown and (j, c) in right_shown}
                yield Row(left=i, right=j, basis="shared_axis", axes=common,
                          both_top3=[c for c, r in ranks.items() if r <= 3],
                          both_top5=[c for c, r in ranks.items() if r <= 5])
                continue
        yield separate(i, axes, links[i], b, True)
    for j, axes in b.items():
        if j not in paired:
            yield separate(j, axes, reverse[j], a, False)


def _parameters(left: Knowledge, right: Knowledge):
    def fields(product):
        return {m.label: m for m in product.materials if m.kind == "parameter" and m.label}

    a, b = fields(left), fields(right)
    pairs = {}
    for key in sorted(a.keys() | b.keys()):
        definition = left.parameters.get(key) or right.parameters.get(key)
        first, other = a.get(key), b.get(key)
        state = "unknown"
        if (definition and definition.status == "已确认" and first and other
                and known(first.value) is not None and known(other.value) is not None
                and type(first.value) is type(other.value)):
            state = "same_recorded_value" if first.value == other.value else "different_recorded_value"
        pairs[key] = ParameterPair(definition=definition, left=first, right=other, comparison=state)
    return pairs


def compare_products(snapshot: Snapshot, own: Selector, other: Selector, *, version: str | None = None,
                     scenarios: tuple[Scenario, ...] = ()) -> ProductComparison:
    pair = (read_t7(snapshot, own, portfolio=(other,), version=version) if other.role == "own"
            else read_t8(snapshot, own, other, version=version))
    return compare_read(snapshot, pair, other.role, scenarios)


def compare_read(snapshot, pair, role, scenarios):
    """Use the same authorized T2 read for comparison and the product narrative."""
    require(snapshot.catalog.grant.evidence, "当前授权不允许比较产品证据")
    require(len(pair.products) == 2, "请指定两个不同型号")
    require(len({s.name for s in scenarios}) == len(scenarios), "情景名称重复")
    a, b = pair.products.values()
    left, left_shown = product_side(a)
    right, right_shown = product_side(b)
    offers = snapshot.catalog.offers
    result = ProductComparison(
        version=pair.version, scope=pair.scope, editions=pair.editions, other_role=role,
        left=left, right=right, rows=tuple(_rows(left, right, left_shown, right_shown)),
        parameters=_parameters(a, b),
        scenarios=tuple(evaluate(s, a, b, offers.get(a.identity.sku, ()), offers.get(b.identity.sku, ()))
                        for s in scenarios),
    )
    snapshot.check_current()
    return result
