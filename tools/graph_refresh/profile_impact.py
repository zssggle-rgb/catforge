"""Classify pending profile work. The output is an advisory report, never an execution order."""
from __future__ import annotations

import argparse
import re
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal, TypedDict

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.sources import parse_week, require

from .change_plan import QUANTITY, routes
from .impact_source import Case, batches
from .material_changes import clean
from .sources import read

Action = Literal["reuse", "local_evidence", "market_move", "first_profile", "review"]


class Impact(TypedDict):
    sku: str
    document: list
    previous_document: list | None
    availability: dict
    boundaries: dict
    field_review: list[str]
    evidence_id: str
    action: Action
    changes: list[str]
    fields: dict
    slots: list[int]
    limits: list[str]
    review_status: str
    tasks: list[str]
    market_review: list[str]
    existing_directions: list[list[str]]
    possible_directions: list[list[str]]
    previous_topics: list[str]
    screen_only: dict
    sales_signal: str


def _terms(text):
    return {re.sub(r"\s", "", m.casefold()) for m in QUANTITY.findall(text)}


def _action(case, delta, slots, old, new):
    if not case.market:
        return "review", ["unresolved_market"]
    if not case.before:
        if "eligibility" not in case.changes or case.previous_market or case.previous_pairs:
            return "review", ["missing_baseline"]
        return "first_profile", []
    if not case.previous_market or not set(case.changes) <= {"attributes", "manufacturer"}:
        return "review", ["scope_or_positioning"]
    if case.before["period"] != case.after["period"] or not case.restored:
        return "review", ["document_or_history"]
    explained = ({"attributes"} if delta else set()) | ({"manufacturer"} if slots else set())
    if set(case.changes) != explained:
        return "review", ["unexplained_delta"]
    for i in slots:
        if (i not in old or i not in new or clean(old[i]["tag"]) or not clean(new[i]["tag"]) or
                dict(old[i], tag=new[i]["tag"]) != new[i]):
            return "review", ["claim_edit"]
        body = " ".join(clean(old[i][k]) for k in ("title", "description"))
        tag = clean(new[i]["tag"])
        if _terms(tag) - _terms(body):
            return "review", ["new_quantity"]
        # A lone shared character isn't an anchor. A longer match is still not
        # semantic approval: the tag stays out of every positive value assertion.
        if SequenceMatcher(None, tag.casefold(), body.casefold(), autojunk=False).find_longest_match().size < 2:
            return "review", ["unanchored_label"]
    # Reuse covers only the existing profile. Even a plausible short label does not
    # become a promise, a new citation, a comparison dimension or a performance fact.
    if case.market != case.previous_market:
        return ("market_move", []) if delta else ("review", ["market_drift"])
    if delta:
        return "local_evidence", []
    return ("reuse", []) if slots else ("review", ["unexplained_delta"])


def assess(case: Case) -> Impact:
    before = case.before or {}
    a, b = before.get("attributes", {}), case.after["attributes"]
    delta = {k: [a.get(k), b.get(k)] for k in sorted(a.keys() | b.keys())
             if not case.before or k not in a or k not in b or canonical(a[k]) != canonical(b[k])}
    old = {r["slot"]: r for r in before.get("claims", [])}
    new = {r["slot"]: r for r in case.after["claims"]}
    slots = sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    action, limits = _action(case, delta, slots, old, new)
    if slots and case.before:
        limits.append("no_new_claim_from_label")
    if case.screening and action != "reuse":
        limits.append("no_membership_from_screen")
    if delta:
        limits.append("keep_parameter_scope")
    field_review = [k for k in delta if not clean(b.get(k)) or
                    (case.dictionary.get(k) or {}).get("status") not in {"已确认", "有据可释"}]
    if case.before and any(not clean(b.get(k)) for k in delta):
        limits.append("missing_is_unknown")
    observed = case.availability
    _, end = parse_week(observed["through"])
    signal = ("positive" if end in observed["positive"] else
              "observed" if end in observed["observed"] else "unobserved")
    flags = {"refresh_sources"}
    if action == "first_profile":
        flags.add("new_sku")
    if action == "review":
        flags.add("hold")
    tasks = set(routes(flags, delta if action in ("local_evidence", "market_move") else ()))
    regroup = action in ("market_move", "first_profile")
    if regroup:
        tasks.update(("markets", "battlefields", "comparisons", "roles"))
        if signal == "positive" and case.candidates:
            tasks.add("peer_ranks")
        else:
            limits.append("no_current_comparison")
    if action in ("local_evidence", "market_move"):
        tasks.add("profile_links")
    candidates = sorted({(r["anchor"], r["peer"], r["channel"], r["evidence_id"])
                         for r in case.candidates}) if "peer_ranks" in tasks else []
    return Impact(sku=case.sku, action=action, changes=case.changes, review_status="pending",
                  document=[case.after["period"], case.after["row_id"]],
                  previous_document=[before["period"], before["row_id"]] if before else None,
                  availability=case.availability, boundaries={k: case.dictionary.get(k) for k in delta},
                  field_review=field_review,
                  evidence_id=hash_of([case.sku, before, case.product, case.memberships, observed]),
                  fields=delta, slots=slots, limits=sorted(limits), tasks=sorted(tasks),
                  market_review=sorted({case.previous_market, case.market} - {None}) if regroup else [],
                  existing_directions=case.previous_pairs if action not in ("reuse", "first_profile") else [],
                  possible_directions=[list(row) for row in candidates],
                  previous_topics=sorted({r["name"] for r in case.memberships if r["kind"] == "battlefield"}),
                  screen_only=case.screening if action != "reuse" else {}, sales_signal=signal)


def report(config, folder, supplied=None):
    from .impact_check import check

    result, counts = {}, Counter()
    for proof, cases in batches(config, folder):
        code = proof["category_code"]
        if supplied is None:
            rows = [assess(c) for c in cases]
        else:
            rows = supplied["categories"][code]["rows"]
        check(proof, cases, rows)
        counts.update(row["action"] for row in rows)
        result[code] = dict(source=proof, rows=rows)
    plan = dict(schema="profile-impact/v1", batch=folder.name, review_status="pending",
                categories=result, counts=dict(counts))
    if supplied is not None:
        require(canonical(supplied) == canonical(plan), "Changed batch, source or totals")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("batch", type=Path)
    parser.add_argument("--check", type=Path, help="Independently read back a saved report")
    args = parser.parse_args()
    original = read(args.check) if args.check else None
    if args.check:
        require(isinstance(original, dict), "Invalid report")
    plan = report(args.site, args.batch, original)
    print(canonical(dict(verified=hash_of(plan), counts=plan["counts"]) if args.check else plan))


if __name__ == "__main__":
    main()
