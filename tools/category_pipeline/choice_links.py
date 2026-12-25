"""Additional reading paths. Only a separately checked common purpose may be shown."""
from collections import defaultdict
from typing import NamedTuple, TypedDict

import evidence_scope
from intake import require
from run import fingerprint


class Source(NamedTuple):
    reason: str
    question: str
    point: str
    ref: str
    source: str
    text: str
    priority_supported: bool


class Evidence(TypedDict):
    s: str
    t: str
    code: str
    question: str
    topics: list[str]
    left: list[dict]
    right: list[dict]


def _by_question(s, profile, doc, needs):
    scope = evidence_scope.resolve(doc, profile["conflicts"])
    require(s == scope["sku"] and profile["source_sha256"] == scope["source"], "单款资料错版")
    active = defaultdict(set)
    for topic, field in profile["fields"].items():
        for h in field["active"]:
            active[h].add(topic)
    index = defaultdict(set)
    for local, points in scope["paths"].items():
        rid = s + "/" + local
        standard = profile["standards"][rid]
        item = needs["questions"][rid]
        require(item["source"]["compare"] == standard["compare"], "选择标准串款")
        for p, anchors in points.items():
            for ref, reasons in anchors.items():
                if ref not in standard["refs"]:
                    continue
                row = profile["passages"][ref]
                for h in reasons:
                    if rid not in profile["reasons"][h]["standards"]:
                        continue
                    witness = Source(h, rid, p, ref, row["evidence_id"], row["text"], h in scope["priority"])
                    for topic in active[h]:
                        for code in item["codes"]["standards"]:
                            index[topic, code].add(witness)
    return index


def _allowed(pair, profile, left, right):
    # Respect the direction-specific exclusion, including siblings of a withdrawn quote.
    excluded = {r for w in left for r in pair["readings"][w.reason]["review"]}
    slots = {profile["passages"][r]["slot"] for h, row in pair["reasons"].items()
             if row["inherited"] == "撤回" for r in pair["readings"][h]["review"]}
    return [w for w in right if w.ref not in excluded and profile["passages"][w.ref]["slot"] not in slots]


def candidates(graph, docs, needs) -> dict[str, Evidence]:
    require(graph["scope"] == needs["scope"], "共同标准跨批次")
    nodes = graph["profiles"]
    index = {s: _by_question(s, profile, docs[s], needs) for s, profile in nodes.items()}
    result = {}
    for s, peers in graph["comparisons"].items():
        for t, pair in peers.items():
            if pair["relation"]["rank"] != 1 or any(v["routes"] for v in pair["reasons"].values()):
                continue
            for topic, code in sorted(index[s].keys() & index[t].keys()):
                left = [w for w in index[s][topic, code] if nodes[s]["reasons"][w.reason]["role"] == "核心"]
                if not left:
                    continue
                right = _allowed(pair, nodes[t], left, index[t][topic, code])
                question = needs["catalogue"]["standards"][code]["name"]
                row = Evidence(s=s, t=t, code=code, question=question, topics=[],
                               left=[w._asdict() for w in sorted(left)], right=[w._asdict() for w in sorted(right)])
                # A field locates the evidence. It does not multiply its business weight.
                key = fingerprint([graph["scope"], nodes[s]["source_sha256"], nodes[t]["source_sha256"], row])
                result.setdefault(key, row)["topics"].append(topic)
    return result


def decision(row, vote):
    """Commonality is a relationship between two excerpts, never a generated assertion."""
    if not row["right"]:
        return "U", {}, "held"
    if not vote:
        return "U", {}, "unreviewed"
    initial, a, b, check = vote
    if initial == "S":
        return "S", {}, "separate"
    if initial not in ("D", "P"):
        return "U", {}, "unknown"
    if check not in ("D", "P"):
        return "U", {}, "unsupported"
    common = {}
    for side, quote in (("left", a), ("right", b)):
        refs = sorted({w["ref"] for w in row[side]})
        marks = sorted({w["ref"] for w in row[side] if quote and quote in w["text"]})
        require(not quote or (marks and 2 <= len(quote.strip()) <= 32), "选词串款")
        common[side] = dict(quote=quote, highlighted=marks, refs=refs)
    return ("D" if initial == check == "D" else "P"), common, "supported"


def attach(graph, docs, needs, reviews):
    rows = candidates(graph, docs, needs)
    if graph["comparisons"].keys() == docs.keys():
        require(reviews.keys() <= rows.keys(), "复核意见不属于本版证据")
    for key, row in rows.items():
        label, common, state = decision(row, reviews.get(key))
        pair = graph["comparisons"][row["s"]][row["t"]]
        pair.setdefault("choices", {})[key] = dict(row, label=label, common=common, state=state,
                                                 use="comparison_only", review_status="candidate")
    return graph
