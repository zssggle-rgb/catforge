"""Offline decision review. Keep the evidence, today's decision and optional work separate."""
from operator import itemgetter
from typing import TypedDict

from check_operating_decisions import require
from check_portfolio_decisions import distinct
from review_portfolio_questions import review_batch


class Scope(TypedDict):
    facts: list
    claims: list
    paired: list
    priority: list
    work: list


def _paired_claims(book, candidate, plan):
    """An authorised comparison can be read both ways without creating a reverse edge."""
    pair = next((d for d in book["directions"] if d["id"] == plan["edge"]), None)
    if not pair or not plan["refs"]:
        return
    aliases = {f"M{i}": sku for i, sku in enumerate(book["scope"]["roster"], 1)}
    cited = {(aliases.get(s, s), r) for s, r in plan["refs"]}
    products = distinct(candidate["products"], itemgetter("sku"))
    for driver in pair["shared"]:
        sides = []
        for sku in (pair["owner"], pair["other"]):
            links = [t for t in products[sku]["links"] if t["id"] == driver]
            sides.append(dict(sku=sku, cited=any((sku, t["reason"]) in cited for t in links),
                              refs=sorted({t["ref"] for t in links})))
        if sides[0]["cited"] != sides[1]["cited"]:
            yield dict(via=pair["id"], driver=driver, sides=sides)


def _competing_evidence(book, issues, focus, plan, priority):
    """Surface competing readings, even when neither proposal nominated the weak member."""
    windows = ["full", *(w[0] for w in book["windows"][2:])]
    pair = next((d for d in book["directions"] if d["id"] == plan["edge"]), None)
    for q in book["questions"]:
        key = q["sku"]
        v = issues[key]
        if key == focus or v["kind"] != "pressure" or v["basis"] != "both":
            continue
        if (v["trend"] or {}).get("position") != "below":
            continue
        if any(key in f["evidence"]["alternatives"] for f in priority
               if f["code"] == "last-week-vs-persistent"):
            continue
        # Free text may address this member. Its absence from the main pair is
        # a question for review, never a finding that the prose is wrong.
        if not pair or key not in (pair["owner"], pair["other"]):
            yield dict(scope="priority", code="pressure-outside-pair",
                       evidence=dict(member=key, changes=q["changes"], portfolio=book["aggregate"]))
    for d in book["directions"]:
        if d["owner"] != focus or "external-gain" not in d["roles"]:
            continue
        for basis, solo in d["counterpart"].items():
            joint = d["joint"][basis]
            if not solo or not joint:
                continue
            conflicts = [[w, a, b] for w, a, b in zip(windows, solo, joint)
                         if a is not None and b is not None and a*b < 0]
            if conflicts:
                yield dict(scope="basis", code="peer-vs-joint",
                           evidence=dict(via=d["id"], basis=basis, window_peer_joint=conflicts))


def review_scope(book, candidate, review, plan) -> Scope:
    """Review the final answer alone. Challenges ask for a tradeoff; they are not vetoes."""
    result = Scope(facts=[], claims=[], paired=[], priority=[], work=[])
    if plan is None:
        return result
    focus = review["focus"]
    issues = distinct(candidate["issues"], itemgetter("sku"))
    require(focus in issues and book["input"] == candidate["input"], "经营判断范围错位")
    result["paired"].extend(_paired_claims(book, candidate, plan))
    for item in review["checks"]:
        dest = "priority" if item["scope"] in ("priority", "choice") else "facts"
        result[dest].append(item)
    for item in _competing_evidence(book, issues, focus, plan, result["priority"]):
        result["priority" if item["scope"] == "priority" else "facts"].append(item)
    for claim in review["claims"]:
        other = [q["via"] for q in claim["counter"] if not q["cited"]]
        if other:
            result["claims"].append(dict(driver=claim["driver"], via=other))
    # A comparison is strongest where the conclusion changes with the window.
    # Record the sensitivity even if no particular SKU was named in the old prose.
    question = next(q for q in book["questions"] if q["sku"] == focus)
    changes = question["changes"]
    if changes:
        for basis, series in changes.items():
            if not series or not series[0]:
                continue
            flip = [book["windows"][i+2][0] for i, v in enumerate(series[1:])
                    if v is not None and series[0]*v <= 0]
            if flip:
                result["facts"].append(dict(code="window-sensitive", basis=basis, omit=flip))
    if issues[focus]["kind"] == "pressure":
        for pair in book["directions"]:
            if pair["owner"] != focus or pair["source"] == "peer":
                continue
            first, last = pair["gap"][:2]
            if first is not None and last is not None and first*last < 0:
                result["facts"].append(dict(code="price-order", via=pair["id"], early=first, late=last))
    if not plan.get("defer"):
        result["work"].append("alternative-not-bound")
    if plan.get("work") and not plan.get("use"):
        result["work"].append("work-without-use")
    if plan.get("action") and "decision" not in plan:
        result["work"].append("legacy-action-unsplit")
    if review["monitor"] and not isinstance(plan.get("switchWhen"), dict):
        result["work"].append("unbound-followup")
    return result


def disposition(plan, omit, hold):
    """A confirmed local objection removes just its dependent output, not the whole answer."""
    allowed = {"tradeoff", "work", "switchWhen"}
    require(type(hold) is bool and isinstance(omit, list) and
            all(isinstance(k, str) and k in allowed and plan.get(k) for k in omit), "撤回范围无效")
    if hold:
        return None
    active = dict(plan)
    for field in omit:
        active[field] = None
        if field == "tradeoff":
            active["refs"] = []
        if field == "work":
            active["use"] = None
    return active


def review_sealed(inputs, agenda, candidates, books, results, reviews):
    """The old trace is checked before any diagnostic. It is never passed to a new judge."""
    checked = list(review_batch(inputs, agenda, candidates, books, results))
    index = distinct(reviews, itemgetter("input"))
    raw = distinct([x["result"] for x in results], itemgetter("input"))
    scope = distinct(books, itemgetter("input"))
    dossiers = distinct(candidates, itemgetter("input"))
    rows = []
    for record in checked:
        key = record["input"]
        require(index.pop(key, None) == record, "封存复核不匹配")
        plan = raw[key]["plan"]
        findings = review_scope(scope[key], dossiers[key], record["review"], plan)
        rows.append(dict(input=key, original=record["original"], status=record["status"],
                         findings=findings, newMove=record["newMove"]))
    require(not index, "多余的复核")
    return rows
