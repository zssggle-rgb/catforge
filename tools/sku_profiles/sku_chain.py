"""Single SKU candidate chain. No category inference, publication or graph mutation."""

from analysis import digest, packed, require
import demand_profile
import demand_review
import demand_view
import evidence_check
from link_inputs import validate_inputs
import link_review
import product_definition
from product_material import ProductMaterial, fingerprint
import product_review
import profile_links
from reason_inputs import Case
import sku_evidence
import whole_reasons
import whole_review
import whole_view


class ReviewNeeded(Exception):
    """Stop only this SKU. Preserve the decisions and earlier groups."""


class InvalidProposal(Exception):
    """A model proposal exhausted format validation. No approval can be inferred."""


def facts(raw, step):
    candidate = step("generate", lambda ask: sku_evidence.generate(raw))
    verdict = step("check", lambda ask: evidence_check.inspect_candidate(raw, candidate))
    if verdict["changes"]:
        candidate = step("correct", lambda ask: evidence_check.repair(raw, candidate))
        verdict = step("recheck", lambda ask: evidence_check.inspect_candidate(raw, candidate))
    if verdict["status"] != "verified":
        raise ReviewNeeded("原件复验不符")
    return ProductMaterial(candidate, raw.fields, digest((packed(candidate) + "\n").encode()))


def _reviewed(src, blind, step, tag, generate, reviewer, revise, accept, *, product=False):
    """Each replacement needs a new decision. Never change protected points or questions."""
    candidate = step(tag + ".generate", generate)
    def check(ask):
        return reviewer(src, candidate, blind, ask)

    decision = step(tag + ".check", check)
    for turn in range(2):
        if decision["passed"]:
            return candidate, decision
        pending = decision["pending"]
        if product and pending and not pending.keys() <= candidate["bindings"].keys():
            break
        if not product and not demand_profile.can_revise(decision):
            break
        if not (pending or decision["changes"]):
            break
        prev = candidate
        try:
            candidate = step(f"{tag}.correct{turn}", lambda ask: revise(src, prev, decision, ask))
        except InvalidProposal:
            break
        if candidate == prev:
            break
        if product:
            product_review.verify_delta(prev, candidate, decision)
        else:
            for key in prev["questions"].keys() - decision["changes"].keys():
                require(candidate["questions"].get(key) == prev["questions"][key], "超范围修订")
        second = step(f"{tag}.recheck{turn}", check)
        if second["passed"]:
            return accept(prev, candidate, decision, second), second
        unchanged = second["changes"] == decision["changes"] and second["pending"] == pending
        decision = second
        if unchanged:
            break
    if product:
        return _product_subset(src, blind, candidate, decision, step, tag)
    return candidate, decision


def _product_subset(src, blind, candidate, decision, step, tag):
    """Isolate accessory disputes only. Recheck all remaining claims and the entire position."""
    require(decision["candidate"] == fingerprint(candidate) and decision["blind"] == fingerprint(blind),
            "隔离前原件已变更")
    held = set(decision["changes"])
    points = candidate["points"]
    if (decision["pending"] or not held or not held < points.keys()
            or any(points[k]["lead"] or points[k]["links"] for k in held)):
        return None
    excluded = {k for k, ids in decision["coverage"].items() if held.intersection(ids)}
    if any(blind["needs"][k]["rank"] == "主" for k in excluded):
        return None
    needs = {k: v for k, v in blind["needs"].items() if k not in excluded}
    if not needs:
        return None
    subset = dict(blind, needs=needs)
    kept = {k: pt for k, pt in points.items() if k not in held}
    isolated = dict(decision=fingerprint(decision), points=sorted(held), references=sorted(excluded))
    reduced = dict(candidate, points=kept, isolated=isolated)
    reduced.update(product_definition.project(src, reduced["position"], kept, reduced["bindings"]))
    try:
        product_review.structural_check(src, reduced)
    except ValueError:
        return None
    step(tag + ".isolate", lambda ask: dict(product=reduced, reference=subset))
    verified = step(tag + ".verify_subset", lambda ask: product_review.review(src, reduced, subset, ask))
    return (reduced, verified) if verified["passed"] else None


def profiles(src, catalogue, step):
    blind = step("reference", lambda ask: product_review.blind_review(src, catalogue, ask))
    for i in range(2):
        try:
            pair = _reviewed(src, blind, step, f"p{i}", lambda ask: product_definition.generate(src, ask),
                             product_review.review, product_definition.revise, product_review.accept_revision,
                             product=True)
        except InvalidProposal:
            continue
        if pair:
            product_review.structural_check(src, pair[0])
            return (*pair, blind)
    raise ReviewNeeded("产品定义未通过同源核验")


def demands(src, product, approval, product_blind, step):
    def repair(source, candidate, verdict, ask):
        return demand_profile.revise(source, candidate, verdict, ask, independent=True)

    blind = step("reference", lambda ask: demand_review.reference(src, ask))
    pairs = []
    for i in range(3):
        try:
            pair = _reviewed(src, blind, step, f"d{i}", lambda ask: demand_profile.generate(src, product, approval, ask),
                             demand_review.review, repair, demand_review.accept)
        except InvalidProposal:
            continue
        if pair:
            pairs.append(pair)
        if len(pairs) == 2:
            if not demand_review.common_subset(src, blind, pairs):
                break
            view = step("view", lambda ask: demand_view.build(
                src, blind, pairs, ask, partial=True, product_review=(product, approval, product_blind)))
            if view["directions"]:
                return validate_inputs(src, product, approval, view, blind, pairs, partial=True), pairs
            break
    raise ReviewNeeded("缺两份合格需求或共同原文")


def links(data, step):
    ref = step("reference", lambda ask: link_review.reference(data, ask))
    proposals = []
    for i in range(2):
        tag = f"l{i}."
        candidate = step(tag + "generate", lambda ask: profile_links.generate(data, ask))
        decision = step(tag + "check", lambda ask: link_review.review(data, candidate, ref))
        if decision["edits"] and not decision["pending"]:
            changed = step(tag + "correct", lambda ask: profile_links.correct(data, candidate, decision))
            second = step(tag + "recheck", lambda ask: link_review.review(data, changed, ref))
            if second["passed"]:
                candidate = link_review.accept(candidate, changed, decision, second)
        proposals.append(candidate)
    try:
        verified = step("subset", lambda ask: link_review.confirmed_subset(data, proposals, ref))
    except ValueError as exc:
        raise ReviewNeeded(str(exc)) from exc
    return Case(data, verified), proposals


def _restore_core(reading, result, step):
    """Only re-submit omitted, already verified core details, never a rejected summary."""
    covered = {k for row in result["whole"].values() for k in row["details"]}
    missing = {k: row for k, row in result["reasons"].items() if k not in covered and row["role"] == "核心"}
    if not missing:
        return result
    patch = step("correct", lambda ask: {"restore-" + k: dict(text=row["text"], role=row["role"], sources=[k])
                                         for k, row in missing.items()})
    fresh = step("recheck", lambda ask: whole_review.verify_summary(reading, result["reasons"], patch, ask))
    updated = dict(result)
    for field in ("whole", "summary_pending", "summary_checks"):
        updated[field] = {**result[field], **fresh[field]}
    if any(item["role"] == "核心" for item in updated["whole"].values()):
        updated["summary_pending"].pop("coverage", None)
    updated["passed"] = not (updated["summary_pending"] or updated["pending"])
    return updated


def reasons(case, step):
    spec = dict(omit=[], shuffle_seed=None)
    result = step("whole", lambda ask: whole_reasons.run_whole(case, spec, ask))
    result = _restore_core(whole_reasons.prepare(case, spec), result, step)
    view = step("view", lambda ask: whole_view.project(result))
    if not view["primary"]:
        raise ReviewNeeded("没有合格主线")
    return result, view


def build(raw, catalogue, book, expected):
    """An accepted subset can advance. A held group blocks its dependents only."""
    package = dict(identity=raw.identity, review_status="candidate", groups={})
    groups = package["groups"]
    try:
        src = facts(raw, book.begin("facts"))
        require(expected is None or src.checksum == expected, "原始证据与登记版本不符")
        groups["facts"] = dict(value=src.source, sha256=src.checksum, unknown=src.source["unknown"])
        product, approval, product_blind = profiles(src, catalogue, book.begin("product"))
        groups["product"] = dict(value=product, approval=approval, withheld=product.get("withheld", {}),
                                 unconfirmed_rank=approval.get("unconfirmed_rank", []))
        data, pairs = demands(src, product, approval, product_blind, book.begin("demand"))
        groups["demand"] = dict(value=data.view, pairs=pairs, pending=data.view["pending"])
        case, proposals = links(data, book.begin("links"))
        groups["links"] = dict(value=case.links, proposals=proposals, held=case.links["held"])
        result, view = reasons(case, book.begin("reasons"))
        groups["reasons"] = dict(value=result, view=view)
    except (ReviewNeeded, InvalidProposal) as error:
        return dict(package, state="review", blocked=book.group, reason=str(error))
    partial = (data.view.get("narrowed") or product.get("withheld") or product.get("isolated") or approval.get("unconfirmed_rank")
               or any(not v["cited"] for v in approval.get("positioning", {}).values()) or data.view["pending"]
               or any(not v["passed"] for _, v in pairs) or case.links["held"] or not view["complete"])
    return dict(package, state="partial" if partial else "complete")
