"""Bridge purchase questions to the target catalogue without reinterpreting any claim."""
from __future__ import annotations

import re
from collections import defaultdict
from typing import TypedDict

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require
from tools.value_battlefields.demand_review import matches_need


class Decision(TypedDict):
    question: str
    code: str
    status: str
    screened: list[int]
    paths: list[dict]


def match(pattern, text):
    return bool(pattern and re.search(pattern, text, re.I))


def references(product, profile, positioning=()):
    """Join only through an exact excerpt in an unchanged source slot of this SKU."""
    by_slot = defaultdict(lambda: defaultdict(list))
    rows = [*positioning, *profile["claims"]]
    documents = {r["slot"]: r for r in rows}
    require(len(documents) == len(rows), "Duplicate slot")
    for key, node in sorted(product["items"].items()):
        item = node["detail"]
        for r in item["evidence"]:
            if not re.fullmatch(r"E\d+", r["ref"]) or not r.get("excerpt"):
                continue
            slot = int(r["ref"][1:])
            if slot in documents and any(r["excerpt"] in (documents[slot].get(k) or "")
                                         for k in ("title", "description")):
                if key not in by_slot[slot][key[0]]:
                    by_slot[slot][key[0]].append(key)
    return by_slot


def _links(product, move, rule, field, conditional, index, row):
    slot = row["slot"]
    parts = index.get(slot, {})
    text = " ".join(row.get(k) or "" for k in ("title", "description"))
    if match(rule.get("exclude_point"), text):
        return
    items = product["items"]
    conflicts = [x["query"]["field"] for x in move["conflicts"] if slot in x["query"]["slots"]]
    for cid in parts.get("C", []):
        concern = items[cid]["detail"]
        adopted = set(items[cid].get("codes", []))
        binding = items[cid].get("binding")
        if (items[cid].get("origin_market") == move["market"]
                and field["code"] not in items[cid].get("approved", [])):
            continue
        if not binding or not adopted.intersection(rule.get("codes", [])):
            continue
        standard = concern["name"] + " " + concern["statement"]
        for tid in parts.get("T", []):
            task = items[tid]["detail"]
            purpose = task["name"] + " " + task["statement"]
            if field.get("context") and not match(field["context"], purpose + " " + standard):
                continue
            for sid in parts.get("S", []):
                if not all(items[k].get("binding") == binding for k in (tid, sid)):
                    continue
                point = items[sid]["detail"]
                if not matches_need(rule, adopted, standard, point["name"], purpose):
                    continue
                yield dict(slot=slot, task=task["name"], criterion=concern["name"], point=point["name"],
                           adopted=sorted(adopted.intersection(rule["codes"])), binding=binding,
                           items=[tid, cid, sid], quote=text, optional=match(conditional, text),
                           conflicts=conflicts, source=[move["profile"]["period"], move["profile"]["row_id"], slot],
                           evidence_id=hash_of([row, items[tid], items[cid], items[sid]]))


def decisions(product, move, rules) -> dict[str, Decision]:
    catalogue = next((m for m in rules["base_markets"] if m["name"] == move["market"]), None)
    if catalogue is None:
        return {}
    positioning = move.get("positioning", [])
    index = references(product, move["profile"], positioning)
    rows = sorted([*positioning, *move["profile"]["claims"]], key=lambda r: r["slot"])
    result = {}
    for field in catalogue["fields"]:
        name = catalogue["name"] + " · " + field["name"]
        screened, paths = set(), []
        for need in field["needs"]:
            rule = rules["needs"][need]
            for row in rows:
                if match(rule.get("point"), " ".join(row.get(k) or "" for k in ("title", "description"))):
                    screened.add(row["slot"])
                    for path in _links(product, move, rule, field, rules.get("conditional_point"), index, row):
                        paths.append(dict(path, need=need))
        paths.sort(key=lambda p: (field["needs"].index(p["need"]), p["slot"], p["items"]))
        def sufficient(needs):
            return bool(needs) and (field.get("needs_match") == "any" or needs == set(field["needs"]))
        if sufficient({p["need"] for p in paths if not p["optional"]}):
            status = "supported"
        elif sufficient({p["need"] for p in paths}):
            status = "conditional"
        else:
            status = "review" if screened else "unknown"
        result[name] = Decision(question=field["outcome"], code=field["code"], status=status,
                                screened=sorted(screened), paths=paths)
    return result
