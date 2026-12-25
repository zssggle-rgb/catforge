"""Derive the expected coverage from source paths, separately from choice_links."""
from collections import Counter, defaultdict
from typing import NamedTuple

from check_evidence_scope import expected
from intake import require
from run import fingerprint


class Witness(NamedTuple):
    reason: str
    question: str
    point: str
    ref: str
    source: str
    text: str
    priority_supported: bool


def index(sku, profile, needs, evidence):
    """Preserve each anchored path. Core is the old selection criterion only."""
    proof = defaultdict(set)
    for (reason, local, point, ref), (source, text) in evidence.paths.items():
        rid = sku + "/" + local
        standard = profile["standards"][rid]
        require(needs["questions"][rid]["source"]["compare"] == standard["compare"], "单款标准错连")
        if ref not in standard["refs"]:
            continue
        passage = profile["passages"][ref]
        require((source, text) == (passage["evidence_id"], passage["text"]), "引文与原图不符")
        proof[reason, rid].add(Witness(reason, rid, point, ref, source, text, reason in evidence.priority))
    active, core = defaultdict(set), defaultdict(set)
    for topic, field in profile["fields"].items():
        for h in field["active"]:
            reason = profile["reasons"][h]
            for rid in reason["standards"]:
                paths = proof.get((h, rid))
                if not paths:
                    continue
                for code in needs["questions"][rid]["codes"]["standards"]:
                    active[topic, code].update(paths)
                    if reason["role"] == "核心":
                        core[topic, code].update(paths)
    return core, active


def _verdict(base, vote):
    if not base["right"]:
        require(vote is None, "隔离证据不允许提交判读")
        return "U", {}, "held"
    if vote is None:
        return "U", {}, "unreviewed"
    require(isinstance(vote, list) and len(vote) == 4 and all(type(v) is str for v in vote), "复核结构损坏")
    grade, a, b, check = vote
    if vote == ["S", "", "", ""]:
        return "S", {}, "separate"
    if vote == ["U", "", "", ""]:
        return "U", {}, "unknown"
    require(grade in ("D", "P") and check in ("D", "P", "S", "U"), "复核范围无效")
    quotes = {}
    for side, word in zip(("left", "right"), (a, b)):
        refs = {row["ref"] for row in base[side]}
        marks = {row["ref"] for row in base[side] if word and word in row["text"]}
        require(not word or (marks and 2 <= len(word.strip()) <= 32), "原文选词不符")
        quotes[side] = dict(quote=word, highlighted=sorted(marks), refs=sorted(refs))
    if check in ("U", "S"):
        return "U", {}, "unsupported"
    return ("P" if "P" in (grade, check) else "D"), quotes, "supported"


def verify(graph, docs, needs, reviews):
    require(graph["scope"] == needs["scope"], "需求图范围错位")
    nodes = graph["profiles"]
    agenda = {s: index(s, node, needs, expected(docs[s], node["conflicts"])) for s, node in nodes.items()}
    counts, seen = Counter(), set()
    for s, peers in graph["comparisons"].items():
        for t, pair in peers.items():
            rows = pair.get("choices", {})
            allowed = pair["relation"]["rank"] == 1 and not any(r["routes"] for r in pair["reasons"].values())
            lhs, rhs = agenda[s][0], agenda[t][1]
            targets = lhs.keys() & rhs.keys() if allowed else set()
            check = set()
            for key, item in rows.items():
                code = item["code"]
                name = needs["catalogue"]["standards"][code]["name"]
                topics = item["topics"]
                require(topics and topics == sorted(set(topics)) and key not in seen, "重复计算同一证据")
                seen.add(key)
                for topic in topics:
                    axis = topic, code
                    require(axis in targets and axis not in check, "重复、越界或非活跃标准")
                    check.add(axis)
                    left = sorted(lhs[axis])
                    denied = set()
                    for h, guide in pair["readings"].items():
                        if pair["reasons"][h]["inherited"] == "撤回":
                            slots = {nodes[t]["passages"][r]["slot"] for r in guide["review"]}
                            denied.update(w.ref for w in rhs[axis] if nodes[t]["passages"][w.ref]["slot"] in slots)
                        if h in {w.reason for w in left}:
                            denied.update(guide["review"])
                    right = [w for w in sorted(rhs[axis]) if w.ref not in denied]
                    base = dict(s=s, t=t, code=code, question=name, topics=[],
                                left=[w._asdict() for w in left], right=[w._asdict() for w in right])
                    require(key == fingerprint([graph["scope"], nodes[s]["source_sha256"],
                                                nodes[t]["source_sha256"], base]), "方向或证据版本错误")
                    label, common, state = _verdict(base, reviews.get(key))
                    require(item == dict(base, topics=topics, common=common, label=label, state=state,
                                         use="comparison_only", review_status="candidate"), "补查引文、用途或范围错误")
                counts["choice_" + item["label"]] += 1
            require(check == targets, "缺少共同问题或强加比较")
            counts["choice_axes"] += len(targets)
            counts["choice_pairs"] += bool(rows)
    if graph["comparisons"].keys() == docs.keys():
        require(reviews.keys() <= seen, "存在跨版或多余的复核")
    return dict(counts)
