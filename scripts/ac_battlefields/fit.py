"""Compile the market before looking at members, then test one evidenced purpose at a time."""

from collections import defaultdict
from dataclasses import dataclass

from . import focused
from .positioning import DIRECT, FIELD, Slot, admissible, excerpts, hit
from .purchases import CLEANING, purchase_profiles, supported_tasks


PREFIX = {
    "卖点": "sell-",
    "用户任务": "task-",
    "目标客群": "",
    "场景": "scene-",
    "关注点": "concern-",
}
SLUG = {
    "卖点": "ac-claim-topic-",
    "用户任务": "ac-demand-task-",
    "目标客群": "ac-audience-",
    "场景": "ac-demand-scene-",
    "关注点": "ac-demand-concern-",
}
REVIEWED = {DIRECT, "本款联合推导"}
BUYER_REVIEW = {
    "draft": focused.WIND_USER,
    "sleepnoise": focused.SLEEP,
    "sleeptemp": focused.SLEEP,
    **dict.fromkeys(("platform", "remote", "voice", "automanage"), focused.SMART_USER),
}


def compile_profiles(conf, labels, policy):
    weights = policy["weights"]
    numerator, denominator = policy["minimum_fraction"]
    for weights in (weights, policy["scene_weights"]):
        if set(weights) != set(PREFIX) or not all(type(v) is int and v > 0 for v in weights.values()):
            raise ValueError("画像比较的维度或权重无效")
    if not 0 < numerator <= denominator:
        raise ValueError("画像相似度门槛无效")
    catalog = purchase_profiles(conf, labels)
    for p in catalog.values():
        directions = {}
        for rid in p["routes"]:
            rule = conf["routes"][rid]
            variants = (
                [(code, tasks) for code, _, _, tasks in CLEANING]
                if rid == "care_use"
                else [(rid, rule["task_nodes"])]
            )
            for code, tasks in variants:
                directions[code] = {
                    "卖点": policy["specific_topics"].get(code, rule["topics"]),
                    "用户任务": list(tasks),
                    "目标客群": rule["audience"],
                    "场景": sorted(set(p["scenes"]) | set(policy["direction_scenes"].get(code, []))),
                    "关注点": policy["direction_concerns"][code],
                }
        if p["code"] == "S01":
            directions["room_fit"] = {
                "卖点": [],
                "用户任务": [],
                "目标客群": ["RENT", "VALUE"],
                "场景": ["residence", "installation"],
                "关注点": ["price"],
            }
        for kind, field in (
            ("用户任务", "tasks"),
            ("目标客群", "audience"),
            ("关注点", "concerns"),
            ("场景", "scenes"),
            ("卖点", "topics"),
        ):
            codes = sorted(set(p.get(field, [])) | {n for scope in directions.values() for n in scope[kind]})
            for n in codes:
                if PREFIX[kind] + n not in labels:
                    raise ValueError(f"{p['code']} {kind} 引用未知图谱节点 {n}")
            p[field] = codes
            p["dimensions"][kind] = [
                {
                    "name": labels[PREFIX[kind] + n],
                    "slug": "wiki/concepts/" + SLUG[kind] + n.lower(),
                }
                for n in codes
            ]
        p["directions"] = directions
        scene_leaves = policy["defining_scenes"].get(p["code"], [])
        required = policy["required_any"].get(p["code"], [])
        for kind, node, *_ in required:
            if not any(
                x["slug"] == "wiki/concepts/" + SLUG[kind] + node.lower() for x in p["dimensions"][kind]
            ):
                raise ValueError(f"{p['code']} 必要条件 {node} 未进入画像")
        p["fit_policy"] = {
            "version": policy["version"],
            "minimum_fraction": policy["minimum_fraction"],
            "weights": policy["scene_weights"] if scene_leaves else policy["weights"],
            "scene_leaves": scene_leaves,
            "required_any": required,
        }
    return catalog


@dataclass
class GraphFacts:
    # The original row/slot identity is retained even when several graph edges cite the same text.
    refs: dict
    leaves: dict
    buyer: Slot

    @classmethod
    def from_sku(cls, sku):
        refs = {kind: defaultdict(set) for kind in PREFIX}
        leaves = defaultdict(set)
        for code in sku.audience:
            refs["目标客群"][code].add(sku.slots[2].eid)
        for slot in sku.slots:
            if slot.n != 3:
                for code in slot.topics:
                    refs["卖点"][code].add(slot.eid)
        kinds = {"scene": "场景", "task": "用户任务", "concern": "关注点"}
        for edge in sku.edges:
            if edge.level not in REVIEWED or not edge.slots:
                continue
            prefix, code = edge.node.split("-", 1)
            if prefix in kinds:
                sources = {sku.slots[n - 1].eid for n in edge.slots}
                refs[kinds[prefix]][code].update(sources)
                leaves[edge.node, edge.fine].update(sources)
        return cls(refs, leaves, sku.slots[2])


def assess_direction(facts, scope, proofs, policy):
    hits = {}
    states = {}
    earned = possible = unknown = 0
    for kind, codes in scope.items():
        if not codes:
            states[kind] = "不适用"
            continue
        weight = policy["weights"][kind]
        possible += weight
        available = facts.refs[kind]
        matching = {code: available[code] for code in codes if code in available}
        if kind == "卖点":
            # A broad topic elsewhere in the catalogue cannot prove this particular use.
            matching = {
                code: {
                    m.group()
                    for p in proofs
                    if code in p["topics"]
                    for m in FIELD.finditer(p["source"])
                    if m.group() in refs
                }
                for code, refs in matching.items()
            }
        if kind == "用户任务":
            leaves = {leaf for p in proofs for leaf in p["tasks"]}
            matching = {
                code: sorted({ref for leaf in leaves for ref in facts.leaves.get(("task-" + code, leaf), ())})
                for code in matching
            }
        if kind == "场景" and policy["scene_leaves"]:
            matching = {
                code: sorted(
                    {
                        ref
                        for leaf in policy["scene_leaves"]
                        for ref in facts.leaves.get(("scene-" + code, leaf), ())
                    }
                )
                for code in matching
            }
        matching = {code: sorted(refs) for code, refs in matching.items() if refs}
        hits[kind] = matching
        if matching:
            earned += weight
            states[kind] = "命中"
        elif available:
            states[kind] = "未命中"
        else:
            unknown += weight
            states[kind] = "缺证"
    if scope["卖点"]:
        core = bool(hits["卖点"] or hits.get("用户任务"))
    else:
        core = bool(hits.get("目标客群") and hits.get("关注点"))
    num, den = policy["minimum_fraction"]
    passed = bool(proofs) and core and earned * den >= possible * num
    refs = sorted({ref for group in hits.values() for values in group.values() for ref in values})
    return {
        "points": earned,
        "possible": possible,
        "unknown": unknown,
        "core": core,
        "sources": refs,
        "passed": passed,
        "hits": hits,
        "states": states,
    }


def assess(facts, profile, purchases):
    by_code = defaultdict(list)
    for proof in purchases:
        by_code[proof["code"]].append(proof)
    matches = {
        code: assess_direction(facts, scope, by_code[code], profile["fit_policy"])
        for code, scope in profile["directions"].items()
    }
    required = profile["fit_policy"]["required_any"]
    anchors = {}
    for kind, code, *leaf in required:
        refs = facts.leaves.get((PREFIX[kind] + code, leaf[0])) if leaf else facts.refs[kind].get(code)
        if refs:
            anchors[PREFIX[kind] + code] = sorted(refs)
    if required and not anchors:
        for m in matches.values():
            m["passed"] = False

    def priority(code):
        m = matches[code]
        return (
            m["passed"],
            bool(by_code[code]),
            m["core"],
            m["points"] / m["possible"],
            bool(m["hits"].get("用户任务")),
            any(p["prominence"] == "主打" for p in by_code[code]),
        )

    best = max(matches, key=priority)
    accepted = [c for c, m in matches.items() if m["passed"]]
    scores = {c: [m["points"], m["possible"], m["unknown"]] for c, m in matches.items()}
    qualified = [{**p, "graph_hits": matches[p["code"]]["hits"]} for p in purchases if p["code"] in accepted]
    qualified.sort(
        key=lambda p: (
            p["code"] != best,
            not p["topics"] and not p["tasks"],
            p["prominence"] != "主打",
        )
    )
    gaps = []
    for code, m in matches.items():
        buyer_quote = next((text for text in (facts.buyer.title, facts.buyer.body)
                            if hit(BUYER_REVIEW.get(code), text)), "")
        if (
            by_code[code]
            and m["core"]
            and not m["hits"].get("关注点")
            and not m["hits"].get("目标客群")
            and buyer_quote
        ):
            gaps.append(
                {
                    "direction": code,
                    "source": facts.buyer.eid,
                    "quote": buyer_quote,
                }
            )
    return {
        "direction": best,
        **matches[best],
        "accepted": accepted,
        "scores": scores,
        "anchors": anchors,
        "graph_review": gaps,
        "evidenced": sorted({p["code"] for p in purchases} & matches.keys()),
    }, qualified


def graph_candidates(sku, profile, conf, match):
    """A reviewed task and claim attached to the same SKU slot can supply an alternative to keyword recall."""
    if not match.get("context") or sku.mixed_claims or profile.context not in {"home", "living"}:
        return []
    candidates = []
    existing = {(row[4], row[5].n) for row in match.get("candidates", [])}
    for rid in profile.routes:
        rule = conf["routes"][rid]
        tasks = set(supported_tasks(sku, rid, rule, rule["task_nodes"]))
        slots = {n for e in sku.edges if e.fine in tasks and e.level == DIRECT for n in e.slots}
        for slot in sku.slots:
            if slot.n == 3 or slot.n not in slots or (rid, slot.n) in existing:
                continue
            if len(slot.topics) != 1 or not slot.topics.intersection(rule["topics"]):
                continue
            # With no lexical hit, only a single unambiguous source sentence may be cited.
            phrases = set(excerpts(slot.title) + excerpts(slot.body))
            if len(phrases) != 1:
                continue
            quote = phrases.pop()
            if not admissible(quote, rule) or (rule.get("needs") and not hit(rule["needs"], quote)):
                continue
            candidates.append((1, True, False, -slot.n, rid, slot, quote))
    return candidates
