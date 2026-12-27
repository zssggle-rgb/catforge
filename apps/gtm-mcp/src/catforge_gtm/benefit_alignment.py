"""Project each SKU once, before seeing the peer list. Keep the two directions distinct."""
from collections import defaultdict
from dataclasses import dataclass
from typing import Literal

from .benefit_rules import hit, vocabulary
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


def _read(facet, statement, rows, rank):
    context = statement + "，" + "，".join(x.label + "，" + x.value for x in rows)
    if facet.context and not hit(facet.context, context):
        return
    found = [x for x in rows if hit(facet.result, x.value)]
    if found:
        basis = "原句"
        # A condition may be in the adjacent passage of the same claim.
        if facet.conditions or facet.context:
            slots = {x.evidence_id.split("/")[0] for x in found}
            found = [x for x in rows if x.evidence_id.split("/")[0] in slots]
    elif hit(facet.result, statement):
        basis = "图谱解释" if facet.clarify and rank != "仅比较" else "仅理由"
        found = rows
    elif facet.indirect and (found := [x for x in rows if hit(facet.indirect, x.value)]):
        basis = "同向路径"
    else:
        return
    text = "，".join(x.value for x in found)
    if rank != "仅比较":
        text += "，" + statement
    return basis, found, tuple(k for k, pattern in facet.conditions if hit(pattern, text))


def _operations(text):
    if not hit("洗|清洁|油污|甩油|油杯|油网|拆机", text):
        return
    for label, pattern in (
        ("提示清洗", "提示清洗|提醒清洗|清洁提醒|自动提示清洁"),
        ("手动触发", "一键.{0,10}(洗|清洁|甩离|启动)"),
        ("自动触发", "自动启动.{0,5}(清洗|清洁)|无需启动清洁"),
        ("机器执行", "自动清洁|自动清洗|自清洁|自旋洗|一键甩离"),
        ("无需拆机", "免拆洗|无需拆机|免拆机"),
        ("减少倾倒", "减少.{0,6}倾倒|减少倒油"),
    ):
        if hit(pattern, text):
            yield label


def project(pack, sku, category):
    evidence, index, core, operations = {}, defaultdict(list), defaultdict(list), defaultdict(set)

    def save(key, proof):
        ref = canonical_hash(proof.model_dump(mode="json"))[:20]
        evidence[ref] = proof
        if key:
            index[key].append(ref)
        return ref

    for h, rank, statement, rows in _paths(pack, sku):
        confirmed = False
        for rule in vocabulary(category):
            match = _read(rule, statement, rows, rank)
            if not match:
                continue
            basis, found, conditions = match
            key = ("结果", rule.label)
            ref = save(key, _proof(sku, h, rank, statement, found, basis, conditions))
            if rank == "核心" and basis in ("原句", "图谱解释"):
                core[key].append(ref)
                confirmed = True
        # A common driver by itself never establishes equivalent performance.
        axes = {axis for x in rows for link in x.links if h in link.reasons for axis in link.axes}
        for axis in sorted(axes):
            if axis not in pack.drivers:
                continue
            key = ("维度", pack.drivers[axis])
            subset = [x for x in rows if any(h in link.reasons and axis in link.axes for link in x.links)]
            ref = save(key, _proof(sku, h, rank, statement, subset, "图谱维度"))
            if not confirmed and rank == "核心":
                core[key].append(ref)
        op_text = "，".join(x.value for x in rows)
        if rank != "仅比较":
            op_text += "，" + statement + "，" + "，".join(x.label for x in rows)
        for action in _operations(op_text):
            operations[action].add(save(None, _proof(sku, h, rank, statement, rows, "图谱解释")))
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
    refs = other.index.get((unit.level, unit.label), ())
    rows = {ref: other.evidence[ref] for ref in refs}
    direct = [p for p in rows.values() if p.basis in ("原句", "图谱解释")]
    conditions = sorted({c for p in direct for c in p.conditions})
    if not rows:
        state = "未证实"
    elif unit.level == "维度":
        state = "同维度"
    elif direct:
        main = [p for p in direct if p.prominence == "核心"]
        if not set(unit.conditions) <= set(conditions):
            state = "部分"
        elif main and set(unit.conditions) <= {c for p in main for c in p.conditions}:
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
    match = align(unit, other)
    if not checks or match.state not in DIRECT | {"部分"}:
        return match
    sides = ([anchor.evidence[k] for k in unit.evidence], [other.evidence[k] for k in match.evidence])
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
