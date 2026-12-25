"""Context for an internal comparison, restricted to the approved claim paths."""
from collections import defaultdict
from typing import Literal

from .catalog import Record, Text, known, require
from .decision_evidence import ValueSource
from .evidence_scope import available, bind, permitted, scope_for


class IntendedUse(Record):
    standard: Text
    question: Text
    task: Text | None
    scene: Text | None
    criterion: Text | None
    evidence: tuple[Text, ...]


class PurchaseReason(Record):
    benefit: Text
    role: Literal["核心", "重要", "辅助", "待核"]
    uses: tuple[IntendedUse, ...]


class PurchaseContext(Record):
    sku: Text
    position: Text | None
    position_refs: tuple[Text, ...]
    audience: dict[Text, Text]
    headings: dict[Text, Text]
    reasons: dict[Text, PurchaseReason]
    review_status: Literal["internal"] = "internal"


def _position(profile, excluded):
    pos = profile.get("position") or {}
    refs = []
    for ref in pos.get("refs", ()):
        passage = profile["passages"].get(ref, {})
        slot = passage.get("slot")
        source = profile["sources"].get(slot, {})
        quote = known(passage.get("text"))
        key = source.get("evidence_id")
        if (not key or key in excluded or source.get("kind") != "positioning" or not quote
                or not ref.startswith(f"{slot}.") or key != passage.get("evidence_id")
                or not any(quote in (source.get(k) or "") for k in ("description", "title"))):
            return None, ()
        refs.append(f"{key}/{ref}")
    return (known(pos.get("text")), tuple(refs)) if refs else (None, ())


def purchase_context(sku, profile, meta, sources: tuple[ValueSource, ...]) -> PurchaseContext | None:
    require(profile["identity"]["sku"] == sku and profile["source_sha256"] == meta["source"],
            "购买理由与产品或版本不符")
    if not available(meta):
        return None
    scope = scope_for(meta)
    profile = bind(profile, meta)
    excluded = {r.get("evidence_id") for r in profile.get("conflicts", ())}
    if scope:
        excluded.update(profile["sources"][s]["evidence_id"] for s in scope["slots"] if s in profile["sources"])
    held = set(meta.get("decision_holds", ()))
    paths = defaultdict(set)
    for source in sources:
        parent, _, ref = source.evidence_id.rpartition("/")
        if source.kind != "claim" or parent in excluded or source.evidence_id in excluded:
            continue
        for link in source.links:
            code = link.standard
            require(code.startswith(sku + "/"), "购买问题跨款")
            if code.split("/")[-1] in held or link.point in held:
                continue
            if scope:
                passage = profile["passages"].get(ref, {})
                require(passage.get("evidence_id") == parent and source.value == passage.get("text")
                        and set(permitted(profile, code, link.point, ref, link.reasons)) == set(link.reasons),
                        "经营引用超出本题原文范围")
            for h in set(link.reasons) - held:
                reason = profile["reasons"][h]
                require(code in reason["standards"] and source.evidence_id.rsplit("/", 1)[-1] in reason["refs"],
                        "购买理由与原句不符")
                paths[h, code].add(source.evidence_id)
    uses = defaultdict(list)
    for (h, code), refs in sorted(paths.items()):
        need = profile["demand"][code].get("need") or {}
        std = profile["standards"][code]
        question = known(std.get("question")) or known(need.get("question"))
        if question:
            uses[h].append(IntendedUse(standard=code, question=question, task=known(need.get("task")),
                                       scene=known(need.get("scene")), criterion=known(std.get("compare")),
                                       evidence=sorted(refs)))
    reasons = {}
    for h, items in uses.items():
        row = profile["reasons"][h]
        if known(row.get("text")):
            role = row.get("role")
            if scope and h in scope["compare_only"]:
                role = "待核"
            reasons[h] = PurchaseReason(benefit=row["text"], uses=items,
                                        role=role if role in {"核心", "重要", "辅助"} else "待核")
    if not reasons:
        return None
    position, refs = (None, ()) if "position" in held else _position(profile, excluded)
    audience = {v["evidence_id"]: v["description"] for v in profile.get("audiences", {}).values()
                if v.get("kind") == "audience_text" and v.get("evidence_id") and
                v["evidence_id"] not in excluded and known(v.get("description"))}
    # Preserve the heading of an already approved passage for counter-evidence only.
    # A shorter extract can omit a condition which both manufacturers explicitly name.
    parents = {key.rsplit("/", 1)[0] for reason in reasons.values()
               for use in reason.uses for key in use.evidence}
    headings = {v["evidence_id"]: v["title"] for v in profile["sources"].values()
                if v.get("kind") == "selling_point" and v.get("evidence_id") in parents - excluded
                and known(v.get("title"))}
    return PurchaseContext(sku=sku, position=position, position_refs=refs, audience=audience,
                           headings=headings, reasons=reasons)
