"""Source-side acceptance oracle. Never import the production policy or its projections."""
from dataclasses import dataclass
import re

# A reason number is local to the signed SKU and version. A citation is not a paragraph.
PathKey = tuple[str, str, str, str]  # reason, question, point, passage


@dataclass(frozen=True)
class Expected:
    sku: str
    source: str
    paths: dict[PathKey, tuple[str, str]]
    priority: frozenset[str]
    fields: frozenset[str]
    quarantine: bool
    contextual: frozenset[PathKey] = frozenset()
    intact_reasons: frozenset[str] = frozenset()

    @property
    def reasons(self):
        return {h for h, _, _, _ in self.paths}

    def differences(self, paths, proofs):
        """Report loss separately from fabrication. Require proof *and* verbatim provenance."""
        return dict(missing=sorted(self.paths.keys() - paths.keys()),
                    excess=sorted(paths.keys() - self.paths.keys()),
                    misquoted=sorted(k for k in paths.keys() & self.paths.keys() if paths[k] != self.paths[k]),
                    no_proof=sorted(self.priority - proofs.keys()),
                    unsafe=sorted(proofs.keys() - self.priority),
                    wrong_proof=sorted(h for h, proof in proofs.items()
                                       if not any(k[0] == h and k not in self.contextual and (k[3], *v) == proof
                                                  for k, v in self.paths.items())))

    def check_field(self, link):
        roles = {e["reason"] for e in link["evidence"] if not e["recovered"]}
        return (link["level"] == "lead") == bool(roles & self.priority)


def expected(doc, conflicts=()):
    """Trace from raw references through the original bidirectional responses, not from cards."""
    src, g = doc["provenance"], doc["groups"]
    facts, product = g["facts"]["value"], g["product"]["value"]
    passages, slots = doc["passages"], facts["source_slots"]
    held, denied, fields = set(src["pending"]), set(), set()
    unknown = any(not re.fullmatch(r"position|[RSH][0-9]+", k) for k in held)
    for pair in src["source_conflicts"]:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            unknown = True
            continue
        ref, field = pair
        if ref not in passages or field not in facts["parameters"]:
            unknown = True
            continue
        denied.add(passages[ref][0])
        fields.add(field)
    for row in conflicts:
        slot = row.get("slot")
        if (slot not in slots or slots[slot].get("evidence_id") != row.get("evidence_id")
                or row.get("field") not in facts["parameters"]):
            unknown = True
            continue
        denied.add(slot)
        fields.add(row["field"])
    for key, issue in src["unresolved"].items():
        point = issue.get("point")
        if point in product["points"] and key == "reverse/" + point:
            held.add(point)
        else:
            unknown = True

    def clean(refs):
        return all(r in passages and passages[r][0] in slots and passages[r][0] not in denied for r in refs)

    points = product["points"]
    for p, row in points.items():
        if fields.intersection(row["parameters"]) or not all(
                clean(row[f]) for f in ("basis", "technology", "function", "performance")):
            held.add(p)
    links = g["links"]["value"]
    result = {}
    contextual = set()
    primary, complete = set(), set()
    group = g["reasons"]
    view = group["view"]
    for h, why in group["value"]["whole"].items():
        members = set(why["points"]) - set(src["removed_support"].get(h, ()))
        if unknown or h in held or held & members or not members <= points.keys():
            continue
        supported = set()
        for q in why["standards"]:
            question = g["demand"]["value"]["directions"].get(q)
            if not question or not question["question"] or q in held:
                continue
            for p, edge in links["rows"].get(q, {}).get("edges", {}).items():
                if p not in members or q + "/" + p in links["held"] or edge["role"] != "直接回应":
                    continue
                for ref in set(why["sources"]).intersection(points[p]["basis"], edge["anchors"]):
                    slot, text = passages[ref]
                    row = slots[slot]
                    if (row["kind"] == "selling_point" and ref.startswith(slot + ".") and text.strip()
                            and row.get("evidence_id") and any(text in (row.get(k) or "")
                                                              for k in ("title", "description"))):
                        # Background is not a direct premise. A second, explicit question
                        # citation can stand alone for comparison, never for priority.
                        intact = clean(question["refs"]) and clean(points[p]["lead"])
                        if intact or ref in question["refs"]:
                            result[h, q, p, ref] = row["evidence_id"], text
                        if intact:
                            supported.add(p)
                        elif ref in question["refs"]:
                            contextual.add((h, q, p, ref))
        if (supported and supported == members
                and not view.get("priority_undetermined") and h not in view["disagreements"]):
            complete.add(h)
            if why["role"] == "核心":
                primary.add(h)
    return Expected(doc["identity"]["sku"], doc["source_sha256"], result, frozenset(primary),
                    frozenset(fields), unknown, frozenset(contextual), frozenset(complete))


def observations(sku, sources, context, proofs):
    """Use only the reader's public output. Never recover missing rows on its behalf."""
    paths = {}
    for source in sources:
        if source.kind != "claim":
            continue
        eid, ref = source.evidence_id.rsplit("/", 1)
        for link in source.links:
            prefix, q = link.standard.split("/", 1)
            if prefix != sku:
                raise ValueError("跨款标准")
            for h in link.reasons:
                key = h, q, link.point, ref
                if key in paths:
                    raise ValueError("重复引用")
                paths[key] = (eid, source.value)
    uses = {(h, q, eid + "/" + ref) for (h, q, _, ref), (eid, _) in paths.items()}
    actual = {(h, u.standard.removeprefix(sku + "/"), eid)
              for h, obj in (context.reasons.items() if context else ())
              for u in obj.uses for eid in u.evidence}
    if actual != uses or (context and context.sku != sku):
        raise ValueError("经营输入与购买理由引用不符")
    selected = {p.code: (p.ref, p.evidence_id, p.quote) for p in proofs}
    if len(selected) != len(proofs):
        raise ValueError("核心证明重复")
    return paths, selected
