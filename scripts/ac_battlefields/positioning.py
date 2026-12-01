"""Match SKU evidence to the reviewed AC buying contexts and claim rules."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

SLOTS = [
    "核心定位",
    "差异化定位",
    "目标人群",
    *(f"商详TOP{i}" for i in range(1, 6)),
    *(f"其余卖点槽位{i}" for i in range(9, 14)),
]
ANY = "不限形态与匹数（分规格比较）"
EXCLUDE_OPTION = re.compile(
    r"(?<!无须)(?<!无需)(?<!不用)选配|(?<!无)(?<!不)需(?:要)?(?:另购|加购)|"
    r"(?:不支持|不具备|未配备)(?:该功能|新风|换气|净化|远程|语音|防直吹)"
)
DIRECT = "原文直接支持"
FIELD = re.compile(r"model_point_comparison:(\d+):slot(\d+)")


def hit(pattern, text):
    return bool(pattern and re.search(pattern, text, re.I))


def excerpts(text):
    return [s.strip() for s in re.split(r"[；;。！？\n]", text) if s.strip()]


@dataclass(frozen=True)
class Slot:
    n: int
    eid: str
    title: str
    body: str
    topics: frozenset[str]


@dataclass(frozen=True)
class Edge:
    node: str
    fine: str
    level: str
    slots: frozenset[int]


@dataclass
class Sku:
    key: str
    model: str
    row: str
    form: str
    hp: str
    watts: int
    offers: dict[str, Decimal]
    audience: set[str]
    edges: list[Edge]
    slots: list[Slot]
    mixed_claims: bool = False


@dataclass(frozen=True)
class Profile:
    code: str
    name: str
    audience: list[str]
    scenes: list[str]
    tasks: list[str]
    concerns: list[str]
    routes: list[str]
    context: str
    forms_hp: str
    price: dict
    exclusion: str


def in_price(value, limits):
    if value is None:
        return None if limits else True
    if value < limits.get("min", 0):
        return False
    high = limits.get("max")
    return high is None or value < high or (value == high and limits.get("inclusive", False))


SHAPES = {
    ANY: (set(), set()),
    "1或1.5匹挂机": ({"挂式"}, {"1", "1.5"}),
    "1匹挂机": ({"挂式"}, {"1"}),
    "1.5匹挂机": ({"挂式"}, {"1.5"}),
    "卧室挂机至约2匹": ({"挂式"}, {"1", "1.5", "2"}),
    "约2或3匹挂机": ({"挂式"}, {"2", "3"}),
    "约2匹柜机": ({"柜式"}, {"2"}),
    "约3匹柜机": ({"柜式"}, {"3"}),
    "约2匹及以上": (set(), {"2", "3", "4+"}),
}


def physical(sku, profile, price):
    if in_price(price, profile.price) is False:
        return "范围外", "该渠道均价超出预算"
    forms, sizes = SHAPES[profile.forms_hp]
    if forms and sku.form in {"柜式", "挂式"} and sku.form not in forms:
        return "范围外", "机型不符"
    if sizes and sku.hp != "未知" and sku.hp not in sizes:
        return "范围外", "匹数不符"
    if (
        (sizes and sku.hp == "未知")
        or (forms and sku.form not in {"柜式", "挂式"})
        or in_price(price, profile.price) is None
    ):
        return "待核", "必要价格、机型或冷量未定"
    return "", ""


def context_evidence(sku, spec, allowed_nodes):
    audience_context = sorted(sku.audience.intersection(spec.get("audience_context", [])))
    if audience_context:
        return "目标客群 " + "、".join(audience_context), [3]
    for e in sku.edges:
        if e.node in allowed_nodes and e.fine in spec["nodes"] and e.level == DIRECT and e.slots:
            if spec.get("require_person_context") and not any(
                hit(spec["words"], sku.slots[n - 1].title + sku.slots[n - 1].body) for n in e.slots
            ):
                continue
            if e.node == "scene-business-space" and not any(
                hit(spec["words"], sku.slots[n - 1].title + sku.slots[n - 1].body) for n in e.slots
            ):
                continue
            return f"{e.node}/{e.fine}", sorted(e.slots)
    for s in [sku.slots[2], *(x for x in sku.slots if x.n != 3)]:
        for phrase in excerpts(s.title) + excerpts(s.body):
            if hit(spec["words"], phrase) and not hit(r"办公(?:室)?般|图书馆般", phrase):
                return phrase[:95], [s.n]
    return "", []


def admissible(phrase, rule):
    if EXCLUDE_OPTION.search(phrase):
        return False
    return not (hit(rule.get("deny"), phrase) and not hit(rule.get("allow"), phrase))


def route_proof(slot, rule, edges, task_nodes, indoor_anchor=None):
    if not slot.topics.intersection(rule["topics"]) or slot.n == 3:
        return None
    if rule.get("leading") and slot.n not in (1, 2, 4, 5, 6):
        return None
    if (
        rule.get("leading")
        and not indoor_anchor
        and not hit(r"室内|全屋|循环净化|空净一体|空气净化器|独立净化|房间空气", slot.title + slot.body)
    ):
        return None
    linked = [
        e
        for e in edges
        if e.level == DIRECT
        and slot.n in e.slots
        and e.node in task_nodes
        and e.node in {"task-" + key for key in rule["task_nodes"]}
        and (not rule.get("fine") or e.fine in rule["fine"])
    ]
    title_hit = hit(rule["pattern"], slot.title) and admissible(slot.title, rule)
    for phrase in excerpts(slot.title) + excerpts(slot.body):
        if not hit(rule["pattern"], phrase) or not admissible(phrase, rule):
            continue
        # 需求图谱直接证明同一槽位的具体细任务时，可补全该句简写的场景。
        if rule.get("needs") and not hit(rule["needs"], phrase) and not (rule.get("fine") and linked):
            continue
        if rule.get("leading") and not (
            title_hit or (slot.n in (1, 2, 4, 5) and hit(r"净化|空净|空气治理", slot.title))
        ):
            continue
        return phrase, title_hit, sorted({e.node + "/" + e.fine for e in linked})
    return None


def purchase_routes(code, configured):
    return list(dict.fromkeys([*configured, *(["care_use"] if code in ("S13", "S14") else [])]))


def match_content(sku, p, conf, *, purchase_evidence=False, entry_context=None):
    if sku.mixed_claims:
        return {"status": "待核", "reason": "同款商详混用，需核实宣传版本"}
    task_nodes = {"task-" + x for x in p.tasks}
    relevant_nodes = task_nodes | {"scene-" + x for x in p.scenes} | {"concern-" + x for x in p.concerns}
    context, ctxslots = context_evidence(sku, conf["contexts"][p.context], relevant_nodes)
    if not context and entry_context:
        context, ctxslots = entry_context
    if p.code == "S09" and not context:
        for s in sku.slots:
            if hit(r"(?:[2-9]\d)\s*[-–~至到]\s*[2-9]\d\s*(?:㎡|平米|平方米)", s.body):
                context, ctxslots = s.body[:95], [s.n]
                break
    if p.code == "S15" and not context and sku.hp == "4+":
        context, ctxslots = context_evidence(sku, conf["contexts"]["largehome"], relevant_nodes)
    audiences = sku.audience.intersection(p.audience)
    if not context:
        return {"status": "未匹配", "reason": "未见画像所需的购买情境"}
    candidates = []
    indoor_anchor = next(
        (
            s
            for s in sku.slots
            if s.n in (1, 2, 4, 5, 6) and hit("空净一体|空气净化器|独立净化|室内空气净化", s.title)
        ),
        None,
    )
    routes = purchase_routes(p.code, p.routes) if purchase_evidence else p.routes
    for rid in routes:
        rule = conf["routes"][rid]
        if purchase_evidence and rid == "remote":
            rule = {
                **rule,
                "pattern": rule["pattern"] + "|远程智控",
                "needs": rule.get("needs", "") + "|远程操控|远程控制|远程智控",
            }
        relevant_audience = set(audiences).intersection(rule["audience"])
        for slot in sku.slots:
            found = route_proof(slot, rule, sku.edges, task_nodes, indoor_anchor)
            if not found:
                continue
            phrase, title_hit, linked = found
            # 不能把随附的一项家庭日常卖点升格成大空间、营业配机等主定位。
            if p.context in {"living", "largewall", "open", "shop", "budget"}:
                prominent_context = hit(conf["contexts"][p.context]["words"], slot.title)
                same_context = slot.n in ctxslots or hit(conf["contexts"][p.context]["words"], slot.body)
                if (
                    p.context in {"largewall", "open"}
                    and rid == "reach"
                    and not (
                        same_context
                        or (
                            rid == "reach"
                            and hit(r"远距|远送|柜机级|覆盖|大风量|循环风量|分区|双翼|大空间", phrase)
                        )
                    )
                ):
                    continue
                title_hit = title_hit and (
                    prominent_context
                    or (same_context and bool(audiences))
                    or (rid == "buy" and bool(audiences))
                )
            level = (
                2 if title_hit and (slot.n in (1, 2, 4) or (slot.n in (5, 6) and relevant_audience)) else 1
            )
            candidates.append((level, bool(linked), title_hit, -slot.n, rid, slot, phrase))
    if not candidates:
        context_fields = {
            "context": context,
            "context_sources": tuple(sku.slots[n - 1].eid for n in ctxslots),
        }
        missing = not any(s.n != 3 and s.title.strip() for s in sku.slots)
        topics = {t for rid in p.routes for t in conf["routes"][rid]["topics"]}
        partial = any(
            e.node in task_nodes
            and e.level == DIRECT
            and any(n != 3 and topics.intersection(sku.slots[n - 1].topics) for n in e.slots)
            for e in sku.edges
        )
        if missing or partial:
            return {
                "status": "待核",
                "reason": "商详缺失" if missing else "图谱任务与卖点同槽，宣传语义未能确定",
                **context_fields,
            }
        return {"status": "未匹配", "reason": "有情境但未找到对应的宣传卖点", **context_fields}
    best = max(candidates, key=lambda candidate: candidate[:5])
    # 睡眠客群与靠前标题同时支持同项收益时，选取解释其夜用作用的原句。
    if p.context == "sleep" and "SLEEP" in audiences and best[0] == 1:
        for candidate in candidates:
            rule = conf["routes"][candidate[4]]
            if any(
                s.n in (1, 2, 4, 5, 6)
                and s.topics.intersection(rule["topics"])
                and hit(rule["pattern"], s.title)
                and admissible(s.title, rule)
                and not hit("外机|室外|化霜|融霜", s.title)
                for s in sku.slots
            ):
                best = candidate
                break
    return {
        "status": "入围",
        "evidence_id": best[5].eid,
        "quote": best[6][:220],
        "candidates": candidates if purchase_evidence else [],
        "context": context,
        "context_sources": tuple(sku.slots[n - 1].eid for n in ctxslots),
    }


def validate_config(config, profiles, labels):
    seen = set()
    for spec in config["contexts"].values():
        re.compile(spec["words"], re.I)
        if not set(spec.get("audience_context", [])) <= labels.keys():
            raise ValueError("情境引用了未知客群")
    for p in profiles:
        if p.code in seen or p.forms_hp not in SHAPES or p.context not in config["contexts"]:
            raise ValueError(f"画像条件错误: {p.code}")
        seen.add(p.code)
        if any(not values for values in (p.audience, p.scenes, p.tasks, p.concerns, p.routes)):
            raise ValueError(f"{p.code}: 画像维度缺失")
        if set(p.price) - {"min", "max", "inclusive"} or (
            "min" in p.price and "max" in p.price and p.price["max"] <= p.price["min"]
        ):
            raise ValueError(f"{p.code}: 价格区间无效")
        for name in (
            p.audience
            + ["scene-" + s for s in p.scenes]
            + ["task-" + s for s in p.tasks]
            + ["concern-" + s for s in p.concerns]
        ):
            if name not in labels:
                raise ValueError(f"{p.code}: 未知图谱节点 {name}")
        for rid in p.routes:
            if rid not in config["routes"]:
                raise ValueError(f"{p.code}: 未知卖点规则 {rid}")
            rule = config["routes"][rid]
            if any("sell-" + x not in labels for x in rule["topics"]):
                raise ValueError(f"{rid}: 未知卖点图谱节点")
            if not set(rule["audience"]) <= labels.keys() or any(
                "task-" + x not in labels for x in rule["task_nodes"]
            ):
                raise ValueError(f"{rid}: 未知客群或任务")
            for field in ("pattern", "needs", "deny", "allow"):
                if rule.get(field):
                    re.compile(rule[field], re.I)
    if seen != {f"S{i:02}" for i in range(1, 20)}:
        raise ValueError("战场范围与19个定义不一致")
