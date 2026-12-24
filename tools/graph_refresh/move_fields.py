"""Bridge purchase questions to the target catalogue without reinterpreting any claim."""
from __future__ import annotations

import re
from collections import defaultdict
from typing import TypedDict

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require


class Decision(TypedDict):
    question: str
    code: str
    status: str
    screened: list[int]
    paths: list[dict]


def match(pattern, text):
    return bool(pattern and re.search(pattern, text, re.I))


def references(product, profile):
    """Join only through an exact excerpt in an unchanged source slot of this SKU."""
    by_slot = defaultdict(lambda: defaultdict(list))
    documents = {r["slot"]: r for r in profile["claims"]}
    require(len(documents) == len(profile["claims"]), "Duplicate slot")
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


def _links(product, move, rule, conditional, index, row):
    slot = row["slot"]
    parts = index.get(slot, {})
    text = " ".join(row.get(k) or "" for k in ("title", "description"))
    if match(rule.get("exclude_point"), text):
        return
    items = product["items"]
    conflicts = [x["query"]["field"] for x in move["conflicts"] if slot in x["query"]["slots"]]
    for cid in parts.get("C", []):
        concern = items[cid]["detail"]
        if not match(rule["criterion"], concern["name"] + " " + concern["statement"]):
            continue
        for tid in parts.get("T", []):
            task = items[tid]["detail"]
            purpose = task["name"] + " " + task["statement"]
            if not match(rule["criterion"], purpose) or (rule.get("question") and not match(rule["question"], purpose)):
                continue
            for sid in parts.get("S", []):
                if len({items[k].get("binding") for k in (tid, cid, sid)}) > 1:
                    continue
                point = items[sid]["detail"]
                if not match(rule["point"], point["name"] + " " + point["statement"]):
                    continue
                yield dict(slot=slot, task=task["name"], criterion=concern["name"], point=point["name"],
                           items=[tid, cid, sid], quote=text, optional=match(conditional, text),
                           conflicts=conflicts, source=[move["profile"]["period"], move["profile"]["row_id"], slot],
                           evidence_id=hash_of([row, items[tid], items[cid], items[sid]]))


def decisions(product, move, rules) -> dict[str, Decision]:
    catalogue = next(m for m in rules["base_markets"] if m["name"] == move["market"])
    index = references(product, move["profile"])
    result = {}
    for field in catalogue["fields"]:
        name = catalogue["name"] + " · " + field["name"]
        screened, paths = set(), []
        for need in field["needs"]:
            rule = rules["needs"][need]
            for row in sorted(move["profile"]["claims"], key=lambda r: r["slot"]):
                if match(rule.get("point"), " ".join(row.get(k) or "" for k in ("title", "description"))):
                    screened.add(row["slot"])
                    for path in _links(product, move, rule, rules.get("conditional_point"), index, row):
                        paths.append(dict(path, need=need))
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
