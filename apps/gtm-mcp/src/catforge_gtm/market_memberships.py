"""MR-03. Count unique authorized members before pagination and retain a traceable example."""

from collections import Counter
from typing import Literal

from .catalog import Record, Text, require
from .market import EntryQuestion, MarketMap, MarketMember, Segment, _filter
from .market_size import battlefield_intersections, coverage_counts
from .release import Snapshot


class FieldProof(Record):
    sku: Text
    code: Text
    name: Text
    role: str | None
    relation: Literal["购买问题支持入场"]
    source: Text
    target: Text
    question_number: Text
    question: EntryQuestion


class Example(Record):
    sku: Text
    model: Text
    node: Text
    market: Text
    market_node: Text
    field_codes: tuple[Text, ...]
    proofs: tuple[FieldProof, ...]


class Frequency(Record):
    fields: int
    members: int


class ParticipationCounts(Record):
    method_version: Literal["1.0"] = "1.0"
    distribution: tuple[Frequency, ...]
    with_fields: int
    multiple: int
    max_fields: int | None
    tied: int
    links: int
    overlapping_pairs: int
    missing_questions: int
    supplement: int
    graph_only_base: int
    unassigned: int
    conflicts: int
    example: Example | None


def _example(snap: Snapshot, row: MarketMember) -> Example:
    profile = snap.knowledge.profiles[row.sku]
    require(snap.catalog.view(row.sku).node == row.node, "示例机型与目录不一致")
    proofs = []
    for f in row.fields:
        require(any(m.sku == row.sku and m.market == row.market and m.field == f.code
                    and m.node == f.node and m.name == f.name and m.role == f.role
                    for m in profile.memberships), "示例战场与机型不一致")
        if not f.questions or len(proofs) == 2:
            continue
        q = f.questions[0]
        original = next((item for item in profile.questions if item.node == q.node), None)
        require(original and original.market == row.market and original.text == q.question
                and original.role == q.role and original.factor == q.factor, "示例问题与机型不一致")
        edge = next((r for r in profile.relations if r.name == "购买问题支持入场" and r.source == f.node
                     and r.target == q.node and r.evidence.get("field") == f.code
                     and r.evidence.get("question") == original.number), None)
        require(edge, "示例缺少同款入场依据")
        proofs.append(FieldProof(sku=row.sku, code=f.code, name=f.name, role=f.role, relation=edge.name,
                                 source=edge.source, target=edge.target, question_number=original.number, question=q))
    return Example(sku=row.sku, model=row.model, node=row.node, market=row.market, market_node=row.market_node,
                   field_codes=[f.code for f in row.fields], proofs=proofs)


def _reconcile(market: Segment, rows: list[MarketMember]) -> None:
    """Reconcile the directory with the rows, including the actual example SKU and question."""
    counts = coverage_counts(tuple(rows))
    require((counts.members, counts.with_fields, counts.supplement) ==
            (market.count, market.with_fields, market.supplement), "授权目录与成员不符")
    by_code = Counter(f.code for row in rows for f in row.fields)
    require(by_code == {f.code: f.count for f in market.fields}, "战场款数与目录不符")
    for f in market.fields:
        linked = next(((row.sku, entry.questions[0]) for row in rows for entry in row.fields
                       if entry.code == f.code and entry.questions), (None, None))
        require(linked == (f.example_sku, f.example), "战场示例与成员入场问题不符")


def summarize_memberships(result: MarketMap, snapshot: Snapshot | None = None) -> ParticipationCounts:
    """Only complete selections may supply a maximum. Legacy pages have no original edge numbers."""
    rows = result.members
    require(len(rows) == result.matches == len({r.sku for r in rows}), "成员不全或重复")
    require(sum(m.count for m in result.markets) + result.conflicts + result.unassigned == result.authorized,
            "授权市场数量不符")
    require(all(len(r.fields) == len({f.code for f in r.fields}) for r in rows), "同一机型的战场重复")
    counts = coverage_counts(rows)
    q = result.selection
    groups = {m.name: m for m in result.markets}
    require(len(groups) == len(result.markets) and (not q.market or q.market in groups), "基础市场不唯一或缺失")
    selected, _ = _filter(rows, q, result.markets)
    require(len(selected) == result.matches, "成员不符合筛选条件")
    if len(q.fields) == 2:
        overlap = result.overlap
        require(overlap and getattr(overlap, q.operation) == result.matches and
                overlap.union == overlap.left_only + overlap.right_only + overlap.intersection, "战场交叉范围不符")
    by_market = {name: [] for name in groups}
    for row in rows:
        if row.market:
            require(row.market in groups and row.source in ("graph", "supplement")
                    and (row.source == "graph" or not row.fields), "机型市场归属错误")
            require(all(any((f.node, f.code, f.name) == (a.node, a.code, a.name) for a in groups[row.market].fields)
                        for f in row.fields), "机型战场与目录不符")
            by_market[row.market].append(row)
        else:
            require(not row.fields and row.source in ("conflict", "unassigned"), "待核机型有战场归属")
    if q.coverage == "all" and not (q.band or q.fields or q.sku):
        for market in groups.values():
            if not q.market or market.name == q.market:
                _reconcile(market, by_market[market.name])
        require((counts.unassigned, counts.conflicts) == ((0, 0) if q.market else (result.unassigned, result.conflicts)),
                "未归属或冲突款数不符")
    histogram = Counter(len(row.fields) for row in rows)
    maximum = max(histogram, default=0) or None
    representative = None
    if maximum and snapshot is not None:
        require(snapshot.scope == result.scope and snapshot.version == result.version, "示例版本不一致")
        winner = min((r for r in rows if len(r.fields) == maximum), key=lambda row: row.sku)
        representative = _example(snapshot, winner)
    return ParticipationCounts(
        distribution=[Frequency(fields=k, members=n) for k, n in sorted(histogram.items())],
        with_fields=counts.with_fields, multiple=counts.with_multiple_fields,
        max_fields=maximum, tied=histogram[maximum] if maximum else 0, links=counts.memberships,
        overlapping_pairs=sum(len(battlefield_intersections(tuple(group))) for group in by_market.values()),
        missing_questions=sum(not field.questions for row in rows for field in row.fields),
        supplement=counts.supplement, graph_only_base=counts.base_only - counts.supplement,
        unassigned=counts.unassigned, conflicts=counts.conflicts, example=representative,
    )
