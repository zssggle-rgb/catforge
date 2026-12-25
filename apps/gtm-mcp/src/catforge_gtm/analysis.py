"""Static competition evidence. No scoring, task scheduling, graph writes or MCP calls."""

from collections import defaultdict
from typing import Literal

from .catalog import Product, Query, Record, Scope, require
from .choices import ChoiceScope
from .ranking import Direction
from .release import Snapshot

UNKNOWN = {"board_missing", "truncated", "missing_pair"}


class Comparison(Record):
    own: Product
    competitor_to_own: Direction
    own_to_competitor: Direction
    relation: Literal["mutual", "competitor_only", "own_only", "partial_hit", "unknown", "no_top_hit"]
    confidence: Literal["paired_evidence", "ranking_only", "no_match_evidence"]
    gaps: tuple[str, ...]


class Question(Record):
    question: str
    name: str
    benefit: str
    standard: str
    condition: str
    own_skus: list[str]
    shared_core_skus: list[str]
    evidence_ids: list[str]
    next_check: str


class Coverage(Record):
    own_count: int
    competitor_list_hits: int
    own_list_hits: int
    mutual: int
    distinct_hits: int
    incomplete: int
    without_question_evidence: int


class MissingPair(Record):
    anchor: str
    candidate: str


class Report(Record):
    source: Literal["sample", "published"]
    version: str
    # A category tracking board can be projected over a choice-only weekly release.
    # Its edition is bound on the board; never invent a legacy ranking algorithm.
    scope: Scope | ChoiceScope
    top_n: int
    status: Literal["ok", "ambiguous", "unavailable"]
    competitor: Product | None = None
    coverage: Coverage | None = None
    comparisons: list[Comparison] = []
    purchase_questions: list[Question] = []
    first_compare: list[str] = []
    needs_calculation: list[MissingPair] = []
    summary: str
    limits: str = "仅说明产品竞争关系。未上榜不能推断无竞争，名次不能推断动态威胁或经营优先级。"


def compare(snapshot: Snapshot, target: str, own: str, n: int, groups: dict) -> Comparison:
    rankings = snapshot.rankings
    forward = rankings.direction(target, own, n)
    reverse = rankings.direction(own, target, n)
    hits = [d for d in (forward, reverse) if d.status == "matched"]
    gaps = []
    supported = False
    for label, direction in (("竞品榜", forward), ("我品榜", reverse)):
        if direction.status != "matched":
            message = {
                "board_missing": "当前无榜单", "truncated": "已发布范围不足",
                "missing_pair": "候选范围内缺逐对记录", "not_listed": "未上榜，逐对结论未知",
                "outside_pool": "不在候选范围", "pending": "逐对结果待核",
                "excluded": "逐对结果已排除", "outside_top_n": "名次在指定范围外",
            }[direction.status]
            gaps.append(label + " · " + message)
            continue
        evidence = direction.pair.evidence
        if not evidence or not any(r.supported for r in evidence.reasons):
            gaps.append(label + " · 缺可核对的双方逐项购买依据")
            continue
        for reason in evidence.reasons:
            if not reason.supported:
                continue
            supported = True
            x, a = ((reason.anchor, reason.candidate) if direction is forward
                    else (reason.candidate, reason.anchor))
            key = (x.question, x.name, reason.reason, x.standard, reason.condition)
            members, cores, refs = groups[key]
            members.add(own)
            if x.priority == a.priority == 2:
                cores.add(own)
            refs.add(evidence.evidence_id)
    incomplete = any(d.status in UNKNOWN for d in (forward, reverse))
    if len(hits) == 2:
        relation = "mutual"
    elif incomplete:
        relation = "partial_hit" if hits else "unknown"
    elif hits:
        relation = "competitor_only" if forward.status == "matched" else "own_only"
    else:
        relation = "no_top_hit"
    return Comparison(
        own=rankings.catalog.view(own), competitor_to_own=forward, own_to_competitor=reverse,
        relation=relation, gaps=tuple(gaps),
        confidence="paired_evidence" if supported else "ranking_only" if hits else "no_match_evidence",
    )


def analyze(snapshot: Snapshot, query: Query) -> Report:
    snapshot.check_current()
    require(query.version in (None, snapshot.version), "数据版本已切换")
    require(snapshot.rankings is not None, "当前版本未绑定竞品榜")
    catalog = snapshot.catalog
    own, matches = catalog.resolve(query)
    meta = dict(version=snapshot.version, scope=snapshot.scope, top_n=query.top_n,
                source="sample" if snapshot.sample else "published")
    if len(matches) != 1:
        snapshot.check_current()
        return Report(**meta, status="ambiguous" if matches else "unavailable",
                      summary="完整型号对应多款，请改用 SKU 编码。" if matches else "当前授权快照中未找到该型号。")
    target = matches[0].sku
    groups = defaultdict(lambda: (set(), set(), set()))
    rows = [compare(snapshot, target, sku, query.top_n, groups) for sku in own]
    questions = []
    for (question, name, benefit, standard, condition), (members, cores, refs) in sorted(groups.items()):
        questions.append(Question(
            question=question, name=name, standard=standard, benefit=benefit, condition=condition,
            own_skus=sorted(members), shared_core_skus=sorted(cores), evidence_ids=sorted(refs),
            next_check=(f"对照各款在「{name}」上的差异和适用条件，检查顾客能否区分。"
                        if len(members) > 1 else f"核对「{name}」的双方原文与适用条件。"),
        ))
    mutual = {row.own.sku for row in rows if row.relation == "mutual"}
    coverage = Coverage(
        own_count=len(rows), mutual=len(mutual),
        competitor_list_hits=sum(r.competitor_to_own.status == "matched" for r in rows),
        own_list_hits=sum(r.own_to_competitor.status == "matched" for r in rows),
        distinct_hits=sum(r.relation not in ("unknown", "no_top_hit") for r in rows),
        incomplete=sum(r.relation in ("partial_hit", "unknown") for r in rows),
        without_question_evidence=sum(r.confidence == "ranking_only" for r in rows),
    )
    first = sorted({sku for q in questions for sku in q.shared_core_skus if sku in mutual})
    missing = []
    for row in rows:
        if row.competitor_to_own.status == "missing_pair":
            missing.append(MissingPair(anchor=target, candidate=row.own.sku))
        if row.own_to_competitor.status == "missing_pair":
            missing.append(MissingPair(anchor=row.own.sku, candidate=target))
    summary = (f"在所选 {len(own)} 款我品中，按双方原榜前 {query.top_n} 名含并列，"
               f"已确认至少一方上榜 {coverage.distinct_hits} 款，互相上榜 {len(mutual)} 款。")
    if coverage.incomplete:
        summary += f"有 {coverage.incomplete} 款缺少完整方向数据。"
    if first:
        for sku in first:
            reasons = "、".join(dict.fromkeys(q.name for q in questions if sku in q.shared_core_skus))
            summary += f"先对标{catalog.view(sku).model}（{sku}），双方互相上榜且都把「{reasons}」列为核心。"
    else:
        summary += "未确认互相上榜且双方核心购买理由相交的型号，暂不指定优先对标款。"
    snapshot.check_current()
    return Report(**meta, status="ok", competitor=catalog.view(target), comparisons=rows, coverage=coverage,
                  purchase_questions=questions, first_compare=first, needs_calculation=missing, summary=summary)
