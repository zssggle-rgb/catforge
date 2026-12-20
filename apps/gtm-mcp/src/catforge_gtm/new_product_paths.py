"""PI-01. Keep the same question, criterion and direct response together across four studies."""

import re
from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal

from .catalog import Digest, Record, Text, canonical_hash, known, require
from .market_size import Totals, observed_totals, price_basis_available
from .product_layout import CoverageCell, LayoutProof
from .retail import price_band
from .strength_review import BandRules, Position, contrast_price_cells

Route = Literal["existing", "iteration", "prototype", "verify"]
ROUTES = ("existing", "iteration", "prototype", "verify")


class Member(Record):
    model: Text
    role: Literal["own", "competitor"]
    band: Text | None
    units: Decimal | None
    revenue: Decimal | None
    evidence_id: Text | None


class Evidence(Record):
    response: LayoutProof
    fields: tuple[Text, ...]
    tasks: tuple[Text, ...]
    people: tuple[Text, ...]
    scenes: tuple[Text, ...]
    core: bool
    state: Literal["linked", "claim", "limited", "unknown"]

    @property
    def complete(self):
        return bool(self.people and self.scenes and self.tasks and self.state != "unknown")

    @property
    def qualified(self):
        return self.complete and self.core and self.state == "linked"


class Decision(Record):
    cell: CoverageCell
    action: Route
    reason: Text
    fields: dict[Text, tuple[Text, ...]]
    reference: Text | None
    existing: Text | None
    supported: tuple[Text, ...]
    removed: Text | None
    remaining_revenue: Decimal | None
    proof_sha256: Digest


class Example(Record):
    index: int
    need: Text
    value: Text
    reference: Evidence | None
    existing: Evidence | None
    field: Text | None
    strength: Position | None
    baseline_pct: Decimal | None


class DesignReview(Record):
    band_basis: Text | None
    rules: BandRules | None
    roster: dict[Text, Member]
    unknown_own_market: tuple[Text, ...]
    unmatched: tuple[Text, ...]
    unpriced: tuple[Text, ...]
    directions: tuple[Decision, ...]
    totals: dict[Route, int]
    examples: tuple[Example, ...]
    trials: tuple[int, ...]
    combined: Totals
    combined_skus: tuple[Text, ...]
    combined_sha256: Digest


def _status(p):
    # A missing claim, a pending qualifier and an observed limitation are
    # different states. Never use free-form absence as a measured failure.
    if not all(known(x) for x in (p.standard, p.quote, p.value_quote, p.solution)):
        return "unknown"
    text = p.support or ""
    if re.search("待核|未知|不确定|未确认|尚无|是否|缺资料|缺证", text):
        return "unknown"
    linked = (p.evidence_scope == "linked_parameters" and known(text) and p.prerequisites
              and all(known(x) for x in p.prerequisites))
    if linked and re.fullmatch(r"(?:同条件)?(?:实测|复测)(?:未达标|未通过|不满足本项标准)[。.]?", text):
        return "limited"
    if re.search("不支持|不能|未通过|未达标|不满足|无法|不达标|不符合|不适用|未验证|未实测", text):
        return "unknown"
    return "linked" if linked and not re.search("声明|仅供|宣称|待验|未核", text) else "claim"


def _trace(p, question, fields):
    criterion, = (c for c in question.criteria if c.node == p.criterion and c.position == p.position)
    require(criterion.standard == p.standard and p.question == question.question and any(
        r.point and r.point.node == p.point_node and r.point.name == p.solution and
        r.support == p.support and r.prerequisites == p.prerequisites and
        any((q.evidence_id, q.excerpt) == (p.evidence_id, p.quote) for q in r.quotes)
        for r in criterion.responses), "同题标准、条件或原文错配")
    people = [a.name for a in question.audiences if not criterion.local_audiences or a.local in criterion.local_audiences]
    tasks = [t.name for t in question.tasks if not p.need.startswith("task:") or
             any(p.need == "task:" + tag.code for tag in t.tags)]
    scenes = sorted({s.name for s in question.scenes if known(s.name)})
    return Evidence(response=p, fields=tuple(sorted(fields)), core=question.role == "核心选购因素",
                    people=sorted({x for x in people if known(x)}), scenes=scenes,
                    tasks=sorted({x for x in tasks if known(x)}), state=_status(p))


def _direct(layout, consumer, product, proofs, members):
    links = {(g.key, a.sku, a.node) for g in consumer.groups for a in g.links}
    products = {m.market.sku: m for m in product.members}
    field_nodes = defaultdict(set)
    for member in members:
        for field in member.fields:
            for question in field.questions:
                field_nodes[member.sku, question.node].add(field.code)
    traces = defaultdict(list)
    for member in members:
        sku = member.sku
        questions = {q.node: q for q in consumer.members[sku].needs}
        sources = {(value, node, point.point_node, point.solution_id, point.evidence_scope,
                    source.source.evidence_id, source.quote, point.quote)
                   for value, group in products[sku].values.items() for source in group
                   for point in source.solutions for node in point.question_nodes}
        for pair in layout.members[sku].pairs:
            for p in proofs.get((sku, pair.value, pair.need), ()):
                node = p.question_node
                fields = field_nodes[sku, node]
                if not fields or (pair.need, sku, node) not in links or node not in pair.question_nodes:
                    continue
                require((p.sku, p.model, p.need, p.value) == (sku, member.model, pair.need, pair.value) and
                        node in questions and (p.value, node, p.point_node, p.solution_id, p.evidence_scope,
                                               p.evidence_id, p.value_quote, p.quote) in sources, "同题产品回应越界")
                traces[sku, pair.need].append(_trace(p, questions[node], fields))
    return traces


def _same_task(left, right):
    a, b = left.response, right.response
    return (a.need == b.need and a.standard == b.standard and a.prerequisites == b.prerequisites
            and (a.need.startswith("task:") or bool(set(left.tasks).intersection(right.tasks)))
            and bool(set(left.fields).intersection(right.fields))
            and bool(set(left.people).intersection(right.people)) and bool(set(left.scenes).intersection(right.scenes)))


def _order(item):
    p = item.response
    return (not item.qualified, not item.complete, not item.core, item.state != "linked",
            p.sku, p.question_node, p.criterion, p.point_node, p.evidence_id, p.quote)


def assess_existing_supply(cell, traces, roster, *, missing_link=False):
    """A different solution to the very same requirement can defeat the proposal."""
    peers = sorted((e for sku in cell.market_reference for e in traces[sku, cell.need]
                    if e.response.value == cell.value and e.state not in ("limited", "unknown")), key=_order)
    own = sorted((e for sku in cell.own_scope for e in traces[sku, cell.need]), key=_order)
    # Count corroborating models, not repeated tags or quotations. A high
    # sales singleton must not displace a better-supported trial.
    evidence = [e for e in peers if e.qualified]
    reference = min(evidence, key=lambda target: -len({e.response.sku for e in evidence if _same_task(e, target)}),
                    default=peers[0] if peers else None)
    aligned = [e for e in own if e.complete and (_same_task(e, reference) if reference else e.response.value == cell.value)]
    usable = [e for e in aligned if e.state == "linked"]
    limited = [e for e in aligned if e.state == "limited"]
    existing = next(iter(usable or limited or aligned or own), None)
    supported = sorted({e.response.sku for e in peers if e.qualified and _same_task(e, reference)})
    main = min(supported, key=lambda s: (-roster[s].revenue, s)) if supported else None
    remaining = [roster[s].revenue for s in supported if s != main]
    fields = defaultdict(set)
    for e in peers:
        for field in e.fields:
            fields[field].add(e.response.sku)
    action = "verify"
    if {e.response.sku for e in usable} & {e.response.sku for e in limited}:
        reason = "同一现款的参数依据与实测限制冲突，先复核同条件记录。"
    elif usable:
        action, reason = "existing", "同档现款有相同条件的直接回应。先核现款能否承担，通过就停止新增。"
    elif cell.unresolved:
        reason = "本品仍有价位或同题资料待核。补齐后重排，不能把缺记录当成缺功能。"
    elif not cell.own_scope:
        reason = "当周未见本品同档成交。先查在售、铺货和缺货，补货能解决就停止新增。"
    elif not reference or not reference.complete:
        reason = "缺同一原题下的客群、场景、任务或直接对照，先补证。"
    elif not reference.qualified:
        reason = "核心标准或参数支持不足，厂家描述只能列为首轮试验。"
    elif limited:
        action, reason = "iteration", "同条件有实测限制，先验证改现款。改后达标且保住原任务，就不另开一款。"
    elif own or cell.own:
        reason = "同需求有其他现款回应，标准或适用条件尚未对齐，先做同条件对照。"
    elif missing_link:
        reason = "现款已有该需求记录，先补同题回应或战场关联。"
    elif len(supported) < 2:
        reason = "移去主要对标后缺少同条件参照，先补独立样本。"
    else:
        action = "prototype"
        reason = "同条件有多款参照，布局未见同题承接。先排除漏标、缺货和可改现款，再决定是否试制新品。"
    decision = Decision(cell=cell, action=action, reason=reason,
                        fields={k: sorted(v) for k, v in sorted(fields.items())},
                        reference=reference.response.sku if reference else None,
                        existing=existing.response.sku if existing else None,
                        supported=supported, removed=main, remaining_revenue=sum(remaining) if remaining else None,
                        proof_sha256=canonical_hash([e.model_dump(mode="json") for e in peers + own]))
    return decision, reference, existing


def _roster(study, layout, members, rules):
    rows = [r for r in study.observations if r.channel == layout.channel and r.week == layout.week]
    by_sku = {r.sku: r for r in rows}
    require(len(rows) == len(by_sku), "同一渠道业务周机型成交重复")
    roster = {}
    for member in members:
        sku = member.sku
        current, row = layout.members[sku], by_sku.get(sku)
        band = price_band(row, rules.cuts, rules.labels) if row and rules else None
        evidence = row.evidence_id if row else None
        require((current.sku, current.market, current.model, current.band, current.price_evidence) ==
                (sku, member.market, member.model, band, evidence), "机型、周成交或同档依据不一致")
        roster[sku] = Member(model=member.model, role=current.role, band=band, units=row.quantity if row else None,
                             revenue=row.amount if row else None, evidence_id=evidence)
    return roster, by_sku


def _rank(result):
    decision, reference, _ = result
    cell = decision.cell
    return (ROUTES.index(decision.action), not (reference and reference.qualified),
            -len(decision.supported), cell.observed_revenue is None,
            -cell.observed_revenue if cell.observed_revenue is not None else None,
            decision.remaining_revenue is None, cell.band, cell.need, cell.value)


def _examples(results, layout, review, limit):
    positions = {(review.fields[review.baselines[p.baseline_index].field_index].code, p.band): p
                 for p in review.positions}
    examples, trials, seen, shown = [], [], set(), set()
    # Reserve the first eligible example of each route before taking
    # additional cases. Prefer a prototype over a second iteration trial.
    stages = ("prototype", "iteration", "verify")
    eligible = [i for i, (d, ref, _) in enumerate(results) if ref and ref.complete and d.action in stages]
    for stage in (*stages, None):
        for i in eligible:
            decision = results[i][0]
            key = decision.cell.band, decision.cell.need
            if (stage and decision.action != stage) or key in seen or len(trials) >= min(3, limit):
                continue
            trials.append(i)
            seen.add(key)
            if stage:
                break
    trials.sort()
    for i, (decision, reference, existing) in enumerate(results):
        cell = decision.cell
        if i not in trials and decision.action in shown:
            continue
        shown.add(decision.action)
        # Retain all overlaps on the decision. One field illustrates the
        # standard, and must be attached to the selected question itself.
        source = reference or existing
        field = min(source.fields, key=lambda f: (-len(decision.fields.get(f, ())), f)) if source else None
        position = positions[field, cell.band] if field else None
        baseline = review.baselines[position.baseline_index].own_share_pct if position else None
        examples.append(Example(index=i, need=layout.needs[cell.need], value=layout.values[cell.value],
                                reference=reference, existing=existing, field=field, strength=position,
                                baseline_pct=baseline))
    return examples, trials


def compare_design_paths(study, layout, consumer, product, strength, proofs, *, segment, members, band, need, limit):
    market, channel = segment.name, layout.channel
    require(not layout.band_basis or layout.price_period in study.weekly_edition.weeks, "发布分界与周表版本不一致")
    review = contrast_price_cells(study, product, strength, market=market, field=None, channel=channel)
    available = price_basis_available(study, members, channel) and segment.labels and segment.cuts_cny
    rules = BandRules(labels=segment.labels, cuts=segment.cuts_cny) if available else None
    roster, rows = _roster(study, layout, members, rules)
    require(all(layout.members[m.market.sku].role == m.role for m in product.members), "机型归属不一致")
    traces = _direct(layout, consumer, product, proofs, members) if rules else {}
    results, union = [], set()
    expected = defaultdict(set)
    for sku, item in roster.items():
        if item.band and (not band or item.band == band):
            for pair in layout.members[sku].pairs:
                if not need or need == pair.need:
                    expected[item.band, pair.need, pair.value].add(sku)
    unknown = {s for s, m in layout.members.items() if m.role == "own" and not m.band and m.market in (None, market)}
    for cell in layout.coverage:
        if cell.market != market or (band and band != cell.band) or (need and need != cell.need):
            continue
        skus = set(cell.own) | set(cell.market_reference)
        unresolved = unknown | {s for s in cell.own_scope if not layout.members[s].pairs}
        require(skus == expected.pop((cell.band, cell.need, cell.value), None)
                and len(skus) == len(cell.own) + len(cell.market_reference)
                and set(cell.unresolved) == unresolved
                and all(roster[s].role == ("own" if s in cell.own else "competitor") for s in skus)
                and set(cell.own_scope) == {s for s, m in roster.items() if m.band == cell.band and m.role == "own"},
                "同档本品或对标成员错位")
        totals = observed_totals([rows[s] for s in skus], len(skus))
        require((totals.units, totals.revenue, totals.observed_cells, totals.expected_cells) ==
                (cell.observed_units, cell.observed_revenue, cell.observed_cells, cell.expected_cells),
                "同题去重成交不一致")
        pending = any(cell.need in layout.members[s].needs and not traces[s, cell.need] for s in cell.own_scope)
        results.append(assess_existing_supply(cell, traces, roster, missing_link=pending))
        union.update(skus)
    require(not expected, "同题布局有遗漏")
    results.sort(key=_rank)
    examples, trials = _examples(results, layout, review, limit)
    counts = Counter(d.action for d, _, _ in results)
    combined = observed_totals([rows[s] for s in sorted(union)], len(union))
    return DesignReview(
        band_basis=layout.band_basis, rules=rules, roster=roster,
        unknown_own_market=sorted(s for s in layout.unknown_market if layout.members[s].role == "own"),
        unmatched=sorted(s for s in roster if not layout.members[s].pairs),
        unpriced=sorted(s for s, m in roster.items() if not m.band),
        directions=[d for d, _, _ in results], totals={key: counts[key] for key in ROUTES},
        examples=examples, trials=trials, combined=combined, combined_skus=sorted(union),
        combined_sha256=canonical_hash(sorted(rows[s].evidence_id for s in union)))
