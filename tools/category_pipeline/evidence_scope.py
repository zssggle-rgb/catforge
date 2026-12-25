"""Compile local review decisions once, before ranking. Never rewrite the intake receipt."""
from collections import defaultdict
import re
from typing import TypedDict


class Scope(TypedDict):
    version: int
    sku: str
    source: str
    closed: bool
    fields: list[str]
    slots: list[str]
    holds: list[str]
    background: list[str]
    paths: dict[str, dict[str, dict[str, list[str]]]]
    priority: list[str]
    disputed: list[str]
    compare_only: list[str]


def resolve(doc: dict, conflicts=()) -> Scope:
    source, groups = doc["provenance"], doc["groups"]
    facts = groups["facts"]["value"]
    points = groups["product"]["value"]["points"]
    directions = groups["demand"]["value"]["directions"]
    links = groups["links"]["value"]
    reasons = groups["reasons"]["value"]["whole"]
    view = groups["reasons"]["view"]
    passages, materials = doc["passages"], facts["source_slots"]
    holds = set(source["pending"])
    fields, slots = set(), set()
    closed = any(not re.fullmatch(r"[RSH][0-9]+|position", k) for k in holds)
    for key, row in source["unresolved"].items():
        p = row.get("point") if isinstance(row, dict) else None
        if p in points and key == "reverse/" + p:
            holds.add(p)
        else:
            closed = True
    for pair in source["source_conflicts"]:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            closed = True
            continue
        ref, field = pair
        if ref not in passages or field not in facts["parameters"]:
            closed = True
            continue
        slots.add(passages[ref][0])
        fields.add(field)
    for conflict in conflicts:
        slot = conflict.get("slot")
        if not conflict.get("evidence_id") or materials.get(slot, {}).get("evidence_id") != conflict["evidence_id"]:
            closed = True
        else:
            slots.add(slot)
            fields.add(conflict["field"])
    closed |= not slots <= materials.keys() or not fields <= facts["parameters"].keys()

    def blocked(refs):
        return any(r not in passages or passages[r][0] in slots or passages[r][0] not in materials for r in refs)

    background = {q for q, item in directions.items() if blocked(item["refs"])}
    for p, point in points.items():
        if fields.intersection(point["parameters"]) or any(
                blocked(point[k]) for k in ("basis", "technology", "function", "performance")):
            holds.add(p)
        if blocked(point["lead"]):
            background.add(p)
    # Membership must be explicit. Sharing a paragraph or a similar name is insufficient.
    by_edge = defaultdict(set)
    needed = {}
    for h, item in reasons.items():
        members = set(item["points"]).difference(source["removed_support"].get(h, ()))
        if closed or h in holds or not members or members & holds or not members <= points.keys():
            continue
        needed[h] = members
        for p in members:
            for q in item["standards"]:
                by_edge[q, p].add(h)
    paths, covered = {}, defaultdict(set)
    for q, row in links["rows"].items():
        if q in holds or not directions.get(q, {}).get("question"):
            continue
        for p, edge in row["edges"].items():
            if (q, p) not in by_edge or edge["role"] != "直接回应" or q + "/" + p in links["held"]:
                continue
            for ref in sorted(set(points[p]["basis"]) & set(edge["anchors"])):
                context_limited = q in background or p in background
                if context_limited and ref not in directions[q]["refs"]:
                    continue
                slot, text = passages[ref]
                entry = materials[slot]
                if (not ref.startswith(slot + ".") or not text.strip() or not entry.get("evidence_id")
                        or entry["kind"] != "selling_point" or not any(
                            text in (entry.get(k) or "") for k in ("title", "description"))):
                    continue
                matches = sorted(h for h in by_edge[q, p] if ref in reasons[h]["sources"])
                if matches:
                    paths.setdefault(q, {}).setdefault(p, {})[ref] = matches
                    if not context_limited:
                        for h in matches:
                            covered[h].add(p)
    disputed = set(view["disagreements"])
    if view.get("priority_undetermined"):
        disputed.update(reasons)
    priority = [h for h, members in needed.items() if h not in disputed
                and reasons[h]["role"] == "核心" and covered[h] == members]
    partial = {h for h, members in needed.items() if covered[h] != members}
    return Scope(version=1, sku=doc["identity"]["sku"], source=doc["source_sha256"],
                 closed=closed, fields=sorted(fields), compare_only=sorted(partial | disputed),
                 slots=sorted(slots), holds=sorted(holds), background=sorted(background), paths=paths,
                 priority=sorted(priority), disputed=sorted(disputed))


def support(scope: Scope) -> dict[str, list[str]]:
    members = defaultdict(set)
    for row in scope["paths"].values():
        for point, refs in row.items():
            for reasons in refs.values():
                for h in reasons:
                    members[h].add(point)
    return {h: sorted(points) for h, points in members.items()}


def permitted_topics(reason: str, proposed: list[str], limits: dict[str, dict[str, str]]) -> list[str]:
    """A local veto is not a verdict on the reason, source paragraph or another use."""
    return [topic for topic in proposed if topic not in limits.get(reason, {})]


def comparison_view(product, scope: Scope):
    """Remove disputed parameters only from derived conditions, not the registered facts."""
    return dict(product, parameters={k: v for k, v in product["parameters"].items()
                                     if not scope["closed"] and k not in scope["fields"]})


def local_conflicts(doc):
    """Carry the original local holds into the market role index alongside measure reviews."""
    rows = []
    for pair in doc.get("provenance", {}).get("source_conflicts", ()):
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            continue
        ref, field = pair
        facts = doc["groups"]["facts"]["value"]
        if ref in doc["passages"] and field in facts["parameters"]:
            slot = doc["passages"][ref][0]
            rows.append(dict(field=field, slot=slot, status="review",
                             evidence_id=facts["source_slots"][slot]["evidence_id"]))
    return rows


def project(doc: dict, scope: Scope) -> dict:
    """One immutable view shared by purpose, peer, grounding and market-role stages."""
    if scope["sku"] != doc["identity"]["sku"] or scope["source"] != doc["source_sha256"]:
        raise ValueError("证据范围来自其他产品或版本")
    groups = doc["groups"]
    group = groups["reasons"]
    value = group["value"]
    refs, standards = defaultdict(set), defaultdict(set)
    for question, edges in scope["paths"].items():
        for passages in edges.values():
            for ref, codes in passages.items():
                for h in codes:
                    refs[h].add(ref)
                    standards[h].add(question)
    whole = {}
    for h, item in value["whole"].items():
        role = item["role"]
        if h not in refs:
            role = "辅助"
        elif role == "核心" and h not in scope["priority"]:
            role = "重要"
        whole[h] = dict(item, role=role, sources=sorted(refs[h]), standards=sorted(standards[h]))
    projection = dict(group, value=dict(value, whole=whole))
    return dict(doc, groups=dict(groups, reasons=projection))
