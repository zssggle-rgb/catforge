"""Independent business review of pinned decisions. Never rewrite or re-vote a plan."""
import argparse
from collections import Counter
from difflib import SequenceMatcher
from itertools import groupby
import json
from operator import itemgetter
import re
from typing import TypedDict

from check_operating_decisions import require
from check_portfolio_decisions import digest, distinct
from check_portfolio_questions import audit_questions
from check_portfolio_value import audit_value, pinned


class Finding(TypedDict):
    scope: str
    code: str
    evidence: dict


def _finding(scope, code, **facts) -> Finding:
    return dict(scope=scope, code=code, evidence=facts)


def _robust(change, sign):
    """A crossing or a missing denominator cannot establish a two-base claim."""
    return bool(change and change["reported"] and all(
        d is not None and d * sign > 0 for key in ("fixed", "reported") for d in change[key]))


def _choices(products, focus, cheaper):
    """Contrast observed values, without assigning preference to any field."""
    def fields(sku):
        rows = products[sku]["parameters"]
        counts = Counter(r["field"] for r in rows)
        return {r["field"]: r for r in rows if counts[r["field"]] == 1}

    own = fields(focus)
    choices = {d["id"]: fields(d["other"]) for d in cheaper}
    for key, row in own.items():
        known = {code: data[key] for code, data in choices.items() if key in data}
        matching = [code for code, item in known.items() if item["value"] == row["value"]]
        if matching and len(matching) < len(known):
            yield dict(field=key, owner=row["id"], same=matching,
                       different=sorted(set(known)-set(matching)), receipts={k: v["id"] for k, v in known.items()})


def _priority(book, members, focus, main, products):
    """Ask for a choice only when the alternative changes the business question."""
    chosen = members[focus]
    if chosen["kind"] == "check-scope":
        yield _finding("basis", "conflicting-coverage", sku=focus)
    if chosen["alert"] and chosen["kind"] != "pressure":
        alternatives = [s for s, v in members.items() if v["kind"] == "pressure" and
                        v["trend"]["position"] == "below" and v["basis"] == "both"]
        if alternatives:
            yield _finding("priority", "last-week-vs-persistent", focus=focus, alternatives=alternatives,
                           recent=chosen["trend"]["market"]["recent"], last=chosen["trend"]["last"])
    if chosen["kind"] != "pressure":
        return
    question = next(q for q in book["questions"] if q["sku"] == focus)
    own = [d for d in book["directions"] if d["owner"] == focus]
    if main and main["source"] != "peer" and question["externalGains"] and _robust(main["joint"], -1):
        yield _finding("priority", "shared-loss-vs-external", pair=main["id"], joint=main["joint"],
                       external=question["externalGains"], portfolio=book["aggregate"])
    # Late vs. last are distinct decisions. Report the timing counterexample
    # even when the original author did not try to assert causation.
    for d in own:
        if d["source"] == "peer":
            continue
        prev, last = d["gap"][-2:]
        early, later = chosen["trend"]["market"]["recent"]["weekly"][1:3]
        if None not in (prev, last, early, later) and prev <= 0 < last and later < early:
            yield _finding("basis", "decline-before-price-crossing", via=d["id"],
                           shares=[early, later], priorGap=prev, lastGap=last)
    cheaper = [d for d in own if d["source"] != "peer" and
               all(d["gap"][i] is not None and d["gap"][i] > 0 for i in (1, -1))]
    if len(cheaper) > 1 and _robust(book["aggregate"], 1):
        yield _finding("choice", "multiple-lower-price-options", via=[d["id"] for d in cheaper],
                       growing=[d["id"] for d in cheaper if _robust(d["counterpart"], 1)],
                       contrasts=list(_choices(products, focus, cheaper)))
    for d in own:
        if "external-gain" in d["roles"]:
            shift = d["counterpart"]["fixed"]
            # Give the reviewer a leave-last-out observation. No arbitrary
            # threshold for declaring a spike or a new market leader.
            yield _finding("basis", "external-without-last", via=d["id"], full=shift[0],
                           withoutLast=shift[-1], joint=d["joint"]["fixed"])


def _matches(amount, value):
    precision = len(amount.partition(".")[2])
    return value is not None and abs(float(amount)-abs(value)) <= .5 * 10**(-precision)+1e-8


def _legacy_numbers(book, candidate, plan, focus, main, refs):
    """Legacy prose is untyped. Surface unique conflicts; do not infer a match by proximity."""
    party = (main["owner"] if main["other"] == focus else main["other"]) if main else None
    others = [d for d in book["directions"] if d["owner"] == focus and d["other"] != party]
    for clause in re.split(r"[，,；;。\n]", plan["why"]+"。"+(plan["tradeoff"] or "")):
        hit = re.search(r"(?:差|贵|高|低|便宜)\s*约?\s*(\d+(?:\.\d+)?)\s*元", clause)
        if not main or not hit:
            continue
        amount = hit[1]
        if _matches(amount, main["gap"][-1]):
            if (re.search(r"(?:后|近|最近)[两二2]周", clause) and
                    main["gap"][1] is not None and not _matches(amount, main["gap"][1]) and
                    not any(_matches(amount, d["gap"][1]) for d in others)):
                yield _finding("basis", "last-as-pooled", quote=clause, via=main["id"],
                               last=main["gap"][-1], late=main["gap"][1], weeks=book["windows"][1])
            continue
        if (party in refs or not plan["tradeoff"] or clause not in plan["tradeoff"]
                or re.search(r"(?:后|前|近)[两二2]周", clause)):
            continue
        linked = [d for d in others if d["other"] in refs and _matches(amount, d["gap"][-1])]
        if len(linked) == 1 and not any(_matches(amount, g) for g in main["gap"]):
            yield _finding("basis", "comparison-needs-rebinding", quote=clause, main=main["id"],
                           cited=linked[0]["id"], mainOwner=main["owner"], mainGap=main["gap"][-1],
                           citedOwner=focus, citedGap=linked[0]["gap"][-1])
    aggregate = candidate["aggregate"]
    if aggregate:
        prior = aggregate["market"]["prior"]
        recent = aggregate["market"]["recent"]
        for match in re.finditer(r"组合[^，。；%\d]{0,10}(\d+(?:\.\d+)?)%?(?:升至|降至|到|→)(\d+(?:\.\d+)?)", plan["why"]):
            if re.search(r"历史|此前|四周|4周", match[0]):
                continue
            if (_matches(match[1], prior) and not _matches(match[1], recent["early"]) and
                    _matches(match[2], recent["late"])):
                yield _finding("basis", "baseline-window", quote=match[0], prior=prior,
                               early=recent["early"], late=recent["late"])


def _claim_checks(products, question, dirs, refs):
    """Retrieve supporting and opposing receipts per cited reason, not per product."""
    focus = question["sku"]
    links = [l for l in products[focus]["links"] if (focus, l["reason"]) in refs]
    via = {x["driver"]: x["via"] for x in question["counterexamples"]}
    for key, group in groupby(sorted(links, key=itemgetter("id")), itemgetter("id")):
        if key not in via:
            continue
        counter = []
        for code in via[key]:
            other = dirs[code]["other"]
            evidence = [l for l in products[other]["links"] if l["id"] == key]
            counter.append(dict(via=code, sku=other, refs=sorted({l["ref"] for l in evidence}),
                                cited=any((other, l["reason"]) in refs for l in evidence)))
        yield dict(driver=key, support=list(group), counter=counter)


def _overlap(left, right):
    block = SequenceMatcher(None, left, right, autojunk=False).find_longest_match()
    return left[block.a:block.a+block.size]


def _wording_checks(products, directions, plan, focus, refs):
    """Secondary retrieval only. Shared wording across driver boundaries is not equivalence."""
    tradeoff = plan["tradeoff"] or ""
    selected = [l for l in products[focus]["links"] if (focus, l["reason"]) in refs and l["name"]]
    names = {l["id"]: l["name"] for l in selected}
    own = {q["id"]: q["value"] for q in products[focus]["quotes"]}
    for d in directions:
        if d["owner"] != focus:
            continue
        other = products[d["other"]]
        quotes = {q["id"]: q["value"] for q in other["quotes"]}
        # A different driver may describe the same claim. Require an
        # independent literal anchor on a shared, cited evidence path.
        anchors = {}
        for link in other["links"]:
            for left in selected:
                if link["id"] != left["id"]:
                    continue
                overlap = _overlap(own[left["ref"]], quotes[link["ref"]])
                if len(overlap) >= 3:
                    anchors[link["ref"]] = (left["ref"], overlap)
        for axis, name in names.items():
            if axis in d["shared"]:
                continue
            phrase = _overlap(name, tradeoff)
            if len(phrase) < 2:
                continue
            for ref, (left, anchor) in anchors.items():
                if phrase in quotes[ref] and phrase not in anchor and anchor not in phrase:
                    yield dict(driver=axis, via=d["id"], fragment=phrase, anchor=anchor,
                               ownerRef=left, otherRef=ref)


def review_plan(book, candidate, plan):
    """Read the final plan alone. This stage cannot see either proposal or the old audit."""
    require(book["input"] == candidate["input"] and book["scope"] == candidate["scope"], "问题与候选错位")
    if not plan:
        return dict(focus=None, checks=[], claims=[], wording=[], monitor=None)
    aliases = {f"M{i}": s for i, s in enumerate(book["scope"]["roster"], 1)}
    focus = aliases[plan["focus"]]
    members = distinct(candidate["issues"], itemgetter("sku"))
    products = distinct(candidate["products"], itemgetter("sku"))
    dirs = distinct(book["directions"], itemgetter("id"))
    main = dirs.get(plan["edge"])
    require(plan["edge"] is None or main and focus in (main["owner"], main["other"]), "主对照不属于本款")
    refs = {(aliases.get(s, s), k) for s, k in plan["refs"]}
    cited = {s for s, _ in refs}
    q = next(q for q in book["questions"] if q["sku"] == focus)
    checks = list(_priority(book, members, focus, main, products))
    checks.extend(_legacy_numbers(book, candidate, plan, focus, main, cited))
    claims = list(_claim_checks(products, q, dirs, refs))
    wording = list(_wording_checks(products, dirs.values(), plan, focus, refs))
    # Free prose carries no executable predicate or approved threshold. Do
    # not schedule it or infer that a mentioned number is a business target.
    followup = plan.get("switchWhen")
    monitor = dict(status="unbound", text=followup) if followup else None
    return dict(focus=focus, checks=checks, claims=claims, wording=wording, monitor=monitor)


def review_batch(inputs, agenda, candidates, books, results, goal="销量及市场份额"):
    """Validate provenance before reviewing semantics. Never publish these internal findings."""
    audit_questions(inputs, agenda, candidates, books, goal)
    audit_value(inputs, agenda, results)
    indexed = distinct(candidates, itemgetter("input"))
    originals = distinct([v["result"] for v in results], itemgetter("input"))
    for book in sorted(books, key=itemgetter("input")):
        key = book["input"]
        result = originals[key]
        plan = result["plan"]
        review = review_plan(book, indexed[key], plan)
        # Cross-round diagnostics are isolated from the independent review.
        proposals = [result[k] for k in ("initial", "challenge")]
        changed = bool(plan and all(p["move"] != plan["move"] for p in proposals))
        yield dict(method="portfolio-question-review-v1", input=key, scope=book["scope"], original=result["id"],
                   index=digest(book), status=result["status"], review_status="internal", confidence="conditional",
                   review=review, newMove=changed)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "agenda", "candidates", "questions", "results"):
        parser.add_argument("--"+name, nargs=2, required=True, metavar=("FILE", "SHA256"))
    parser.add_argument("--goal", default="销量及市场份额")
    args = parser.parse_args()
    inputs = [v["data"] for v in pinned(*args.inputs)]
    verified = list(review_batch(inputs, pinned(*args.agenda), pinned(*args.candidates),
                                 pinned(*args.questions), pinned(*args.results), args.goal))
    for row in verified:
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    main()
