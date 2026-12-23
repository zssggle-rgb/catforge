"""Independent contract check against the original documents and approved directed edges."""
from __future__ import annotations

import re

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.sources import parse_week, require

from .change_plan import QUANTITY
from .material_changes import clean

# Allowed business work per outcome, independent of the producer's dependency resolver.
_TASKS = {
    "reuse": set(),
    "local_evidence": {"configuration", "segment_eligibility", "profile_links", "evidence", "comparisons"},
    "market_move": {"configuration", "segment_eligibility", "profile_links", "evidence", "markets", "battlefields",
                    "comparisons", "roles"},
    "first_profile": {"five_groups", "markets", "battlefields", "comparisons", "roles"},
    "review": {"review"},
}


def _documents(case, row):
    before, after = case.before, case.after
    require(row["document"] == [after["period"], after["row_id"]] and
            row["previous_document"] == ([before["period"], before["row_id"]] if before else None),
            "Wrong document reference")
    old = before or {}
    a, b = old.get("attributes", {}), after["attributes"]
    fields = {name: [a.get(name), b.get(name)] for name in set(a) | set(b)
              if name not in a or name not in b or canonical(a[name]) != canonical(b[name])}
    require(canonical(row["fields"]) == canonical(fields) and
            row["boundaries"] == {k: case.dictionary.get(k) for k in fields}, "Incomplete field evidence")
    clarified = {name for name, info in row["boundaries"].items() if info and
                 info.get("status") in ("已确认", "有据可释") and clean(fields[name][1])}
    require(row["field_review"] == sorted(set(fields) - clarified), "Unresolved parameter promoted")
    left = {x["slot"]: x for x in old.get("claims", [])}
    right = {x["slot"]: x for x in after["claims"]}
    changed = sorted(k for k in set(left) | set(right) if left.get(k) != right.get(k))
    require(len(left) == len(old.get("claims", [])) and len(right) == len(after["claims"]) and
            row["slots"] == changed and right, "Missing or duplicate claims")
    if row["action"] == "review":
        return
    require(case.market, "Unclassified market")
    if not before:
        require(row["action"] == "first_profile" and not case.previous_market and not case.previous_pairs
                and "eligibility" in case.changes, "Not a first profile")
        return
    require(case.restored and before["period"] == after["period"] and case.previous_market,
            "Unexplained historical change")
    changed_sources = {src for src, delta in (("manufacturer", changed), ("attributes", fields)) if delta}
    require(changed_sources and changed_sources == set(case.changes), "Missing source change")
    for i in changed:
        require(i in left and i in right and not clean(left[i]["tag"]) and clean(right[i]["tag"]) and
                (left[i]["title"], left[i]["description"]) == (right[i]["title"], right[i]["description"]),
                "Changed claim presented as metadata")
        original = " ".join(clean(left[i][k]) for k in ("title", "description"))
        tag = clean(right[i]["tag"]).casefold()
        require(any(tag[j:j + 2] in original.casefold() for j in range(len(tag) - 1)),
                "Label has no source anchor")
        numbers = [re.sub(r"\s+", "", n.lower()) for n in QUANTITY.findall(original)]
        require(all(re.sub(r"\s+", "", n.lower()) in numbers for n in QUANTITY.findall(right[i]["tag"])),
                "New quantity in label")
    require((row["action"] == "reuse") == (not fields) and
            (row["action"] == "market_move") == (case.previous_market != case.market) and
            row["action"] != "first_profile", "Wrong business scope")


def _scope(case, row, period):
    action = row["action"]
    moving = action in ("market_move", "first_profile")
    markets = {case.market, case.previous_market} - {None} if moving else set()
    require(row["market_review"] == sorted(markets), "Wrong market scope")
    previous = case.previous_pairs if action in ("market_move", "local_evidence", "review") else []
    require(row["existing_directions"] == previous, "Lost or invented directed comparison")
    topics = {v["name"] for v in case.memberships if v["kind"] == "battlefield"}
    screening = {} if action == "reuse" else case.screening
    require(row["previous_topics"] == sorted(topics) and row["screen_only"] == screening,
            "Screening is not membership evidence")
    info = case.availability
    _, end = parse_week(period)
    require(info == row["availability"] and info["through"] == period and
            set(info["positive"]) <= set(info["observed"]) <= set(range(1, end + 1)),
            "Wrong weekly evidence")
    signal = "unobserved"
    if end in info["observed"]:
        signal = "positive" if end in info["positive"] else "observed"
    require(signal == row["sales_signal"], "Unknown week converted to sales evidence")
    possible = set()
    if moving and signal == "positive":
        for edge in case.candidates:
            require(edge["market"] == case.market and case.sku in (edge["anchor"], edge["peer"]) and
                    edge["confidence"] == "candidate" and edge["evidence_id"] == hash_of(edge["controls"]),
                    "Unverified neighbour")
            possible.add((edge["anchor"], edge["peer"], edge["channel"], edge["evidence_id"]))
    require(row["possible_directions"] == [list(p) for p in sorted(possible)], "Invalid comparison scope")
    require(row["tasks"] == sorted({"provenance"} | _TASKS[action] | ({"peer_ranks"} if possible else set())),
            "Overreach or incomplete downstream work")
    limits = set()
    if screening:
        limits.add("no_membership_from_screen")
    if case.before and row["slots"]:
        limits.add("no_new_claim_from_label")
    if row["fields"]:
        limits.add("keep_parameter_scope")
    if case.before and any(not clean(pair[1]) for pair in row["fields"].values()):
        limits.add("missing_is_unknown")
    if moving and not possible:
        limits.add("no_current_comparison")
    actual = set(row["limits"])
    require(limits <= actual and (actual == limits if action != "review" else len(actual - limits) == 1),
            "Missing evidence restrictions")


def check(proof, cases, rows):
    keys = {"sku", "document", "previous_document", "availability", "boundaries", "evidence_id", "action",
            "changes", "fields", "field_review", "slots", "limits", "review_status", "tasks", "market_review",
            "existing_directions", "possible_directions", "previous_topics", "screen_only", "sales_signal"}
    require([r["sku"] for r in rows] == [c.sku for c in cases] and len({c.sku for c in cases}) == len(cases),
            "Missing, reordered or duplicated product")
    for c, row in zip(cases, rows):
        require(set(row) == keys and row["action"] in _TASKS and row["review_status"] == "pending"
                and row["changes"] == c.changes, "Unexpected decision or approval")
        require(row["evidence_id"] == hash_of([c.sku, c.before or {}, c.product, c.memberships, c.availability]),
                "Unbound evidence")
        _documents(c, row)
        _scope(c, row, proof["period"])
