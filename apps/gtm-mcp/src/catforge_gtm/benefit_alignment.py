"""Project each SKU once, before seeing the peer list. Keep the two directions distinct."""
from collections import defaultdict
from dataclasses import dataclass
import re
from typing import Literal

from .benefit_rules import DEPTH, MEASURES, assertions, hit, operations as _operations, qualifier, vocabulary
from .catalog import Record, Text, canonical_hash
from .evidence_scope import available


class Proof(Record):
    sku: Text
    reason: Text
    statement: Text
    questions: tuple[Text, ...]
    features: tuple[Text, ...]
    quotes: tuple[Text, ...]
    # Only excerpts from the already authorised decision sources.
    passages: tuple[Text, ...]
    basis: Literal["原句", "图谱解释", "同向路径", "仅理由", "图谱维度"]
    prominence: Literal["核心", "其他", "仅比较"]
    conditions: tuple[Text, ...] = ()


class Unit(Record):
    label: Text
    level: Literal["结果", "维度"]
    conditions: tuple[Text, ...]
    evidence: tuple[Text, ...]


class Match(Record):
    label: Text
    state: Literal["主打", "具备", "部分", "仅理由", "未证实", "同维度"]
    conditions: tuple[Text, ...] = ()
    evidence: tuple[Text, ...] = ()


class Operation(Record):
    label: Text
    evidence: tuple[Text, ...]


@dataclass(frozen=True)
class Profile:
    sku: str
    core: tuple[Unit, ...]
    evidence: dict[str, Proof]
    index: dict[tuple[str, str], tuple[str, ...]]
    operations: tuple[Operation, ...]
    unresolved: tuple[str, ...]


def _paths(pack, sku):
    card = pack.cards[sku]
    if not available(card):
        return
    scope = card.get("evidence_scope") or {}
    grouped = defaultdict(dict)
    for source in pack.decision_sources.get(sku, ()):
        for link in source.links:
            for h in link.reasons:
                if h in card["reasons"] and h not in scope.get("holds", ()):
                    grouped[h][source.evidence_id] = source
    for h in sorted(grouped):
        reason = card["reasons"][h]
        rank = "其他"
        if h in scope.get("compare_only", ()):
            rank = "仅比较"
        elif reason["role"] == "核心" and (not scope or h in scope["priority"]):
            rank = "核心"
        rows = sorted(grouped[h].values(), key=lambda s: s.evidence_id)
        yield h, rank, reason["text"], rows


def _proof(sku, h, rank, statement, rows, basis, conditions=()):
    return Proof(sku=sku, reason=h, statement=statement, prominence=rank, basis=basis,
                 questions=sorted({link.standard.split("/")[-1] for r in rows
                                   for link in r.links if h in link.reasons}),
                 features=sorted({r.label for r in rows}),
                 quotes=[r.evidence_id.split("/")[-1] for r in rows],
                 passages=[r.value for r in rows], conditions=conditions)


def _contexts(h, rows):
    """Only passages on the same source, point and question may supply a qualifier."""
    paths = defaultdict(list)
    for row in rows:
        origin = row.evidence_id.rsplit("/", 1)[0]
        parts = assertions(row.value)
        for link in row.links:
            if h in link.reasons:
                paths[origin, link.standard, link.point].append((row, link.label, parts))
    for group in paths.values():
        for row, feature, parts in group:
            for part in parts:
                yield row, feature, part, group


def _scope(facet, row, feature, part, group, explanation):
    if facet.exclude and re.search(facet.exclude, part):
        return
    basis = "原句"
    # Bind the object to this assertion, not to every object named in the reason.
    targets = [k for k, pattern in facet.targets if re.search(pattern, part)]
    if not targets and feature:
        targets = [k for k, pattern in facet.targets if hit(pattern, feature)
                   or any(re.search(pattern, p) for p in explanation)]
        if targets:
            basis = "图谱解释"
    if len(targets) > 1:
        return
    label = f"{targets[0]}·{facet.label}" if targets else facet.label
    found = {row.evidence_id: row}

    def supported(pattern):
        nonlocal basis
        if re.search(pattern, part):
            return True
        for other, _, parts in group:
            if any(qualifier(pattern, p) for p in parts):
                found[other.evidence_id] = other
                return True
        if facet.clarify and any(re.search(pattern, p) for p in explanation):
            basis = "图谱解释"
            return True
        return False

    if facet.context and not supported(facet.context):
        return
    conditions = tuple(k for k, pattern in facet.conditions if supported(pattern))
    return label, basis, sorted(found.values(), key=lambda x: x.evidence_id), conditions


def _read(facet, statements, contexts, rows, rank):
    explanation = [p for p in statements if re.search(facet.result, p)]
    clarification = () if rank == "仅比较" else explanation
    direct = False
    for row, feature, part, group in contexts:
        if not re.search(facet.result, part):
            continue
        scope = _scope(facet, row, "" if rank == "仅比较" else feature, part, group, clarification)
        if scope:
            direct = True
            yield scope
    if direct:
        return
    if facet.indirect:
        indirect = {r.evidence_id: r for r, _, part, _ in contexts if re.search(facet.indirect, part)}
        if indirect:
            yield facet.label, "同向路径", list(indirect.values()), ()
            return
    if explanation:
        yield facet.label, "仅理由", rows, ()


def _dimensions(category, driver, rows):
    groups = defaultdict(list)
    for row in rows:
        measures = [name for name, pattern in DEPTH + MEASURES.get(category, ()) if hit(pattern, row.value)]
        for name in measures or [None]:
            groups[name].append(row)
    for name, group in groups.items():
        label = driver if not name or name == driver else f"{driver}（{name}）"
        yield label, group, bool(name)


def project(pack, sku, category):
    evidence, index, core, operations = {}, defaultdict(list), defaultdict(list), defaultdict(set)

    def save(key, proof):
        ref = canonical_hash(proof.model_dump(mode="json"))[:20]
        evidence[ref] = proof
        if key:
            index[key].append(ref)
        return ref

    for h, rank, statement, rows in _paths(pack, sku):
        confirmed = set()
        contexts = list(_contexts(h, rows))
        statements = assertions(statement)
        for rule in vocabulary(category):
            for label, basis, found, conditions in _read(rule, statements, contexts, rows, rank):
                key = ("结果", label)
                ref = save(key, _proof(sku, h, rank, statement, found, basis, conditions))
                if rank == "核心" and basis in ("原句", "图谱解释"):
                    core[key].append(ref)
                    confirmed.update(r.evidence_id for r in found)
        # A common driver by itself never establishes equivalent performance.
        axes = {axis for x in rows for link in x.links if h in link.reasons for axis in link.axes}
        for axis in sorted(axes):
            if axis not in pack.drivers:
                continue
            subset = [x for x in rows if any(h in link.reasons and axis in link.axes for link in x.links)]
            for label, found, measured in _dimensions(category, pack.drivers[axis], subset):
                key = ("维度", label)
                ref = save(key, _proof(sku, h, rank, statement, found, "图谱维度"))
                separate = measured and any(r.evidence_id not in confirmed for r in found)
                if rank == "核心" and (not confirmed or separate):
                    core[key].append(ref)
        for row in rows:
            for action in _operations(row.value):
                operations[action].add(save(None, _proof(sku, h, rank, statement, [row], "原句")))
    accepted = {evidence[k].reason for keys in core.values() for k in keys}
    missing = set((pack.cards[sku].get("evidence_scope") or {}).get("priority", ())) - accepted
    units = tuple(Unit(label=label, level=level, evidence=sorted(set(refs)),
                       conditions=sorted({c for ref in refs for c in evidence[ref].conditions}))
                  for (level, label), refs in sorted(core.items()))
    return Profile(sku, units, evidence, {k: tuple(sorted(set(v))) for k, v in index.items()},
                   tuple(Operation(label=k, evidence=sorted(v)) for k, v in sorted(operations.items())),
                   tuple(sorted(missing)))


DIRECT = frozenset(("主打", "具备"))


def align(unit: Unit, other: Profile):
    return _align(unit, other, (unit.conditions,))


def _align(unit, other, scopes):
    refs = other.index.get((unit.level, unit.label), ())
    rows = {ref: other.evidence[ref] for ref in refs}
    direct = [p for p in rows.values() if p.basis in ("原句", "图谱解释")]
    conditions = sorted({c for p in direct for c in p.conditions})
    if not rows:
        state = "未证实"
    elif unit.level == "维度":
        state = "同维度"
    elif direct:
        # A joint promise needs a joint proof. Independent promises can be met separately.
        covered = [[p for p in direct if set(required) <= set(p.conditions)] for required in scopes]
        if not all(covered):
            state = "部分"
        elif all(any(p.prominence == "核心" for p in group) for group in covered):
            state = "主打"
        else:
            state = "具备"
    elif any(p.basis == "同向路径" for p in rows.values()):
        state = "部分"
    else:
        state = "仅理由"
    return Match(label=unit.label, state=state, evidence=refs, conditions=conditions)


def directional(unit, anchor, other, checks):
    """Never promote a reviewed partial, separate or unverified pair of passages."""
    sources = [anchor.evidence[k] for k in unit.evidence]
    scopes = {p.conditions for p in sources} or {unit.conditions}
    match = _align(unit, other, scopes)
    if not checks or match.state not in DIRECT | {"部分"}:
        return match
    sides = (sources, [other.evidence[k] for k in match.evidence])
    limits = set()
    for row in checks:
        if row.reasons:
            applies = all(any(p.reason == reason for p in group)
                          for group, reason in zip(sides, row.reasons, strict=True))
        else:
            applies = all(any(ref.split("/")[-1] in p.quotes for ref in refs for p in group)
                          for group, refs in zip(sides, (row.left, row.right), strict=True))
        if applies:
            limits.add(row.match)
    if limits & {"S", "U"}:
        return match.model_copy(update={"state": "未证实", "evidence": (), "conditions": ()})
    if "P" in limits:
        return match.model_copy(update={"state": "部分"})
    return match
