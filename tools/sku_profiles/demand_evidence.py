"""Source-local evidence for reviewed demand directions. Never infer from product vocabulary."""

from analysis import require
from product_material import fingerprint


def occurrences(pairs, paths):
    return [[item["questions"][uid.split(".")[0]]["standards"][uid] for uid in ids]
            for (item, _), ids in zip(pairs, paths)]


def context(src, test, readings):
    """Keep common quotes separate from the complete, independently addressed source."""
    passages = src.passages()
    sets = [{ref for standard in run for ref in standard["refs"]} for run in readings]
    shared = set.intersection(*sets)
    slots = {passages[k][0] for k in test["refs"]}
    require(all(src.source["source_slots"][s]["kind"] == "selling_point" for s in slots),
            "独立需求须回到本款商详")
    scope = {ref: quote for ref, (slot, quote) in passages.items() if slot in slots}
    require(scope.keys() == set(test["refs"]), "独立查漏没有覆盖原栏")
    return dict(shared=sorted(shared), by_reading=[sorted(refs) for refs in sets],
                slots=sorted(slots), source=scope,
                additional=sorted((set.union(*sets) - shared) & scope.keys()))


def witness(blind, key, paths, pairs, proof, product, approval, reference):
    """A unique, corroborated outcome can survive a rejected summary. Do not revive its text."""
    refs = set(proof["source"])
    if len(proof["slots"]) != 1 or not refs or len(paths) < 2:
        return None
    if any(refs.intersection(test["refs"]) for k, test in blind["tests"].items() if k != key):
        return None
    # Multiple contexts or multiple leaf comparisons cannot be collapsed into a single question.
    for (item, _), ids in zip(pairs, paths):
        if len(ids) != 1 or item["questions"][ids[0].split(".")[0]].get("scene"):
            return None
    owners = {sid: refs.intersection(point["basis"]) for sid, point in product["points"].items()
              if refs.intersection(point["basis"])}
    if len(owners) != 1:
        return None
    sid, basis = next(iter(owners.items()))
    needs = {rid: need for rid, need in reference["needs"].items() if refs.intersection(need["refs"])}
    if len(needs) != 1:
        return None
    rid, need = next(iter(needs.items()))
    if approval["coverage"].get(rid) != [sid]:
        return None
    anchors = [sorted(basis.intersection(row)) for row in proof["by_reading"]]
    if not all(anchors):
        return None
    # Do not make a method or effect from a single reading part of the common outcome.
    common = set.intersection(*(set(row) for row in anchors))
    selected = common or set.union(*(set(row) for row in anchors))
    if not selected.intersection(need["refs"]):
        return None
    extra = basis.intersection(need["refs"], proof["additional"]) - selected
    return dict(point=sid, product_need=rid, anchors=sorted(selected), by_reading=anchors,
                context_only=sorted(extra))


def reconcile(src, blind, pairs, matches, view, product, approval, reference):
    """Preserve accepted summaries. Review only citation differences and local holds."""
    require(approval["candidate"] == fingerprint(product) and approval["passed"]
            and not approval["pending"] and not approval["changes"]
            and approval["blind"] == fingerprint(reference) and reference["evidence"] == src.checksum
            and product["identity"] == src.source["identity"] and product["evidence_sha256"] == src.checksum
            and all(item["product_reading"] == fingerprint(product) for item, _ in pairs),
            "产品反查与单款证据不符")
    directions, pending = dict(view["directions"]), dict(view["pending"])
    audit, recovered = {}, {}
    for key, paths in matches.items():
        test = blind["tests"][key]
        readings = occurrences(pairs, paths)
        evidence = context(src, test, readings)
        if key not in pending and all(r == evidence["shared"] for r in evidence["by_reading"]):
            continue
        audit[key] = evidence
        if key not in pending:
            continue
        rejected = pending[key]
        # A missing reviewer explanation or a missing joint reading remains a hold.
        if not rejected["tentative"] or rejected["reason"] == "HOLD 未说明原因，保留待核":
            continue
        question = test["meaning"].strip()
        if not question or question in rejected["tentative"]:
            continue
        support = witness(blind, key, paths, pairs, evidence, product, approval, reference)
        if support is None:
            continue
        # Use a reviewed buying question, not the rejected assessment or any product promise.
        # Comparison remains qualitative. No new audience, scenario or measured performance.
        directions[key] = dict(question=question, compare=question, concern=None, task=None, scene=None,
                               audience=[], links=paths, refs=support["anchors"])
        recovered[key] = dict(original=pending.pop(key), support=support)
    if not audit:
        return view
    return dict(view, directions=directions, pending=pending, evidence_review=audit,
                narrowed=recovered, product_reference=reference)
