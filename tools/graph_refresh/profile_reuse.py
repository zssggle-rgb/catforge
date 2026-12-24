"""Prepare immutable-base SKU overlays. Only writes JSON to stdout, never a release."""
from __future__ import annotations

import argparse
from copy import deepcopy
from pathlib import Path
from typing import TypedDict

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.sources import require

from .reuse_review import collect, readings, statements
from .reuse_source import Baseline, freeze
from .sources import read


class Candidate(TypedDict):
    sku: str
    source: dict
    baseline: str
    review_status: str
    confidence: str
    references: dict
    labels: list[dict]
    updates: dict
    comparisons: list[dict]


def _references(base):
    after = base["product"]["profile"]
    prior = base["before"]
    refs = {}
    for item in base["facts"]:
        d = item["data"]
        if "slot" not in d:
            continue
        key = f"E{d['slot']}"
        link = dict(fact=item["id"], row=d["row_id"], approved=prior["row_id"],
                    current=after["row_id"], period=d["period"], slot=d["slot"],
                    text=hash_of([d["title"], d["description"]]))
        if base["expert"]:
            profile = base["expert"]["profile"]
            link["expert"] = (profile["sources"] | profile["audiences"])[key]["evidence_id"]
        refs[key] = link
    return refs


def _updates(base, reviews):
    impact = base["impact"]
    parameters = {x["data"]["field"]: x for x in base["facts"] if x["kind"] == "parameter"}
    result = {}
    for field, (old, new) in impact["fields"].items():
        node = parameters.get(field, {}).get("id")
        edges = [x["edge"] for x in base["definitions"] if x["parameter"] == node]
        verdict = reviews.get("claims", {}).get(field)
        cited = verdict["supports"] if verdict else []
        scope = "registration"
        if (not node or not edges or field in impact["field_review"] or not verdict
                or verdict["conflict"]
                or any(x["parameter"] == node for x in base["direct"])
                or base["expert"]):
            scope = "hold"
            cited = []
        elif cited:
            scope = "corroboration"
        result[field] = dict(node=node, previous=old, value=new, scope=scope, supporting_slots=cited,
                             definitions=[hash_of(x) for x in edges], boundary=impact["boundaries"][field],
                             evidence_id=hash_of([impact["evidence_id"], field, new]))
    return result


def _comparisons(base, reviews):
    phrases = reviews.get("phrases", {})
    incomplete = phrases.keys() != base["impact"]["fields"].keys()
    for item in base["choices"]:
        matched = {(field, key, kind, phrase) for field, groups in phrases.items()
                   for kind, terms in groups.items() for phrase in terms
                   for key, text in statements(item).items() if phrase in text}
        # The model locates evidence. Only the original comparison identifies its role.
        keys = {key for _, key, kind, _ in matched if kind == "same"}
        state = ("review" if incomplete else "condition" if "required" in keys else
                 "tradeoff" if keys else "adjacent" if matched else "unchanged")
        yield dict(anchor=item["anchor"], peer=item["peer"], evidence_id=hash_of(item),
                   hits=[list(x) for x in sorted(matched)], scope=state)


def propose(base: Baseline, reviews: dict) -> Candidate:
    impact = base["impact"]
    labels = [dict(slot=x["slot"], tag=x["tag"]) for x in base["product"]["profile"]["claims"]
              if x["slot"] in impact["slots"]]
    return Candidate(sku=impact["sku"], source=base["source"], baseline=hash_of(base),
                     review_status="pending", confidence="candidate", references=_references(base),
                     labels=labels, updates=_updates(base, reviews), comparisons=list(_comparisons(base, reviews)))


def project(base: Baseline, candidate: Candidate):
    """Resolve one private candidate for inspection. History, labels and citations never float."""
    require(hash_of(base) == candidate["baseline"], "Wrong base for overlay")
    view = deepcopy(dict(profile=base["before"], facts=base["facts"], definitions=base["definitions"],
                         points=base["points"], expert=base["expert"], choices=base["choices"]))
    by_node = {x["id"]: x for x in view["facts"]}
    for field, change in candidate["updates"].items():
        if change["scope"] == "hold":
            continue
        value = change["value"]
        view["profile"]["attributes"][field] = value
        parameter = by_node[change["node"]]
        parameter["data"]["raw"] = value
        parameter["evidence"] = dict(table=parameter["evidence"]["table"], model_code=candidate["sku"],
                                     evidence_id=change["evidence_id"])
        for d in view["definitions"]:
            if d["parameter"] == change["node"]:
                for evidence in d["edge"]["evidence"]:
                    evidence["raw"] = value
    if view["profile"]["attributes"] != base["before"]["attributes"]:
        incoming = base["product"]["profile"]
        view["profile"]["attribute_digest"] = (incoming["attribute_digest"]
                                                if view["profile"]["attributes"] == incoming["attributes"] else None)
    return view


def build(snapshot, answers):
    rows = [propose(b, votes) for b, votes in zip(snapshot["products"], readings(snapshot, answers))]
    return dict(schema="profile-overlay/v1", input=hash_of(snapshot), readings=hash_of(answers),
                roots=snapshot["roots"], review_status="pending", products=rows)


def main():
    from .reuse_check import verify

    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    src = actions.add_parser("freeze")
    for k in ("site", "batch", "plan"):
        src.add_argument(k, type=Path)
    src.add_argument("--pack", nargs=2, action="append", default=[], metavar=("MANIFEST", "SHA256"))
    for name in ("review", "build", "check"):
        sub = actions.add_parser(name)
        sub.add_argument("snapshot", type=Path)
        if name == "review":
            sub.add_argument("--model", required=True)
            sub.add_argument("--reuse", nargs=2, metavar=("ANSWERS", "DIGEST"))
        else:
            sub.add_argument("--answers", type=Path)
        if name == "check":
            sub.add_argument("candidate", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        result = freeze(args.site, args.batch, read(args.plan), args.pack)
    else:
        snapshot = read(args.snapshot)
        if args.action == "review":
            import model_api
            prior = None
            if args.reuse:
                prior = read(args.reuse[0])
                require(hash_of(prior) == args.reuse[1], "Changed review receipt")
            result = collect(snapshot, args.model, model_api.deepseek, prior)
        else:
            answers = read(args.answers) if args.answers else dict(input=hash_of(snapshot), model="", readings={})
            candidate = read(args.candidate) if args.action == "check" else build(snapshot, answers)
            receipt = verify(snapshot, answers, candidate)
            result = receipt if args.action == "check" else candidate
    print(canonical(result))


if __name__ == "__main__":
    main()
