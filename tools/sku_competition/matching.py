"""Directed purchase substitution based on a pair of evidence-linked SKU profiles."""

import re
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal


def codes(value):
    return frozenset(filter(None, (item.strip() for item in value.split("|"))))


def unique(values):
    return "；".join(dict.fromkeys(x for x in values if x))


@dataclass(frozen=True)
class Reason:
    question: str
    priority: int
    name: str
    text: str
    criterion: str
    point: str
    claim: str
    source: str
    quote: str
    standard: str
    fields: frozenset
    tasks: frozenset
    scenes: frozenset
    audiences: frozenset
    night: bool

    def cite(self):
        return f"{self.question} {self.name} / {self.point} {self.claim}〔{self.source}〕"


@dataclass
class Product:
    sku: str
    row: dict
    by_code: dict
    core: list
    proposal: str
    drivers: str
    support: set
    attributes: dict
    area: tuple = ()
    review_source: str = ""

    def attr(self, key):
        return str(self.attributes.get("P." + key, {}).get("raw") or "未知")


def product(row, doc, evidence, tasks, scenes, audiences, cfg):
    special = cfg.get("special", {})
    task_codes, task_points, scene_codes, audience_codes = (defaultdict(set) for _ in range(4))
    for t in tasks:
        if t["本归属直接卖点"]:
            task_codes[t["任务编号"]].add(t["编码"])
            for point in re.findall(r"\bS\d+\b", t["本归属直接卖点"]):
                task_points[t["任务编号"], point].add(t["编码"])
    for r in scenes:
        scene_codes[r["问题编号"], r["卖点编号"]].add(r["编码"])
    for r in audiences:
        audience_codes[r["问题编号"], r["卖点编号"]].add(r["客群编码"])
    by_code = defaultdict(list)
    for r in evidence:
        if (not all(r[k] for k in ("厂家引文", "直接卖点", "原文依据", "卖点编号"))
                or r["去向"] == "选配或条件待核"):
            continue
        key = r["问题编号"], r["卖点编号"]
        linked = set().union(*(task_points[t, key[1]] for t in codes(r["用户任务"])))
        question_tasks = set().union(*(task_codes[t] for t in codes(r["用户任务"])))
        night = special.get("sleep_scene") in scene_codes[key] or (
            bool(question_tasks.intersection(special.get("sleep_tasks", []))) and
            bool(re.search(special.get("sleep_words", "(?!)"), r["购买问题"] + r["厂家引文"])))
        for c in sorted(codes(r["通用关注点"])):
            by_code[c].append(Reason(key[0], {"核心选购因素": 2, "重点比较因素": 1}.get(r["角色"], 0),
                                     r["因素名称"], r["购买问题"], c, key[1], r["直接卖点"], r["原文依据"],
                                     r["厂家引文"], r.get("选择标准", ""), codes(r["战场编码"]), frozenset(linked),
                                     frozenset(scene_codes[key]), frozenset(audience_codes[key]), night))
    groups = doc["产品定义画像"]["产品分组"]
    proposal = unique(g["顾客利益"] for g in groups if g["角色"] == "本款价值主张")
    benefits = unique(g["顾客利益"] for g in groups if g["角色"] != "本款价值主张")
    support = {k for k, pattern in special.get("secondary", {}).items() if re.search(pattern, benefits)}
    questions = doc["购买决策因素画像"]["购买问题"]
    core = [q["编号"] for q in questions if q["本款角色"] == "核心选购因素"]
    drivers = doc.get("候选价值驱动因素", [])
    driver_text = unique(str(x.get("名称", x.get("因素名称", ""))) for x in drivers if isinstance(x, dict))
    return Product(row["SKU"], row, by_code, core, proposal, driver_text, support, doc["parameters"])


@dataclass
class Match:
    left: Reason
    right: Reason
    outcome: str
    condition: str
    features: set
    benefit_sources: dict
    supporting: str = ""


def matches(anchor, peer, cfg, reference, cross_form=False):
    sp = cfg.get("special", {})
    found = {}
    conflicts = set()
    for criterion, reasons in anchor.by_code.items():
        other = peer.by_code.get(criterion, [])
        for a in reasons:
            if a.question not in anchor.core:
                continue
            for b in other:
                features, condition, supporting = set(), "", ""
                sources = defaultdict(set)
                outcome = criterion
                if sp and criterion == sp["vent"]:
                    fresh = peer.attr(sp["vent_attr"])
                    if fresh == "否":
                        conflicts.add("厂家换气宣传与新风属性冲突")
                    if fresh != "是":
                        continue
                    condition = "对优先换气的选择成立，净化能力另核"
                elif sp and criterion == sp["air"]:
                    if (peer.attr(sp["air_attr"]) == "否" or sp["air_task"] not in b.tasks
                            or not re.search(sp["room_air"], b.claim + b.quote, re.I) or not b.priority):
                        continue
                    condition = "对优先处理室内空气的选择成立，关窗换气能力另核"
                elif sp and criterion == sp["sound"] and a.night:
                    if not b.night or (not b.priority and not reference):
                        continue
                    related = [r for c in sp["sleep_benefits"] for r in peer.by_code.get(c, [])
                               if r.question == b.question]
                    secondary = [r for c in sorted(anchor.support) for r in peer.by_code.get(c, [])
                                 if r.priority == 2]
                    if b.priority < 2 and not (related or secondary or reference):
                        continue
                    outcome = "卧室整晚安静冷暖"
                    for r in related:
                        sources["同题/" + r.criterion].add((r.question, r.point, r.criterion))
                    supporting = unique(r.cite() for r in (related or secondary)[:1])
                    for r in secondary:
                        if r.criterion not in sp["sleep_benefits"] or r.criterion in sp.get("score_secondary_overlap", []):
                            sources["配套/" + r.criterion].add((r.question, r.point, r.criterion))
                    if sp["vent"] in anchor.by_code and re.search(sp["vent_condition"], a.text):
                        if peer.attr(sp["vent_attr"]) == "是" and re.search(sp["vent_sound"], b.claim):
                            features.add("新风开启时低噪")
                        else:
                            condition = "仅卧室安睡优先时成立，未证实新风开启时的声级"
                else:
                    if not b.priority:
                        continue
                    if not (a.tasks & b.tasks or a.fields & b.fields):
                        if not (cross_form and b.priority == 2 and a.scenes & b.scenes and a.audiences & b.audiences):
                            continue
                        condition = "两款的直接卖点在同一使用场景回应同一客群的核心选择标准"
                    if a.scenes and b.scenes and not a.scenes & b.scenes and not a.tasks & b.tasks:
                        continue
                features.add(outcome)
                sources[outcome].add((b.question, b.point, b.criterion))
                if b.priority == 2 and criterion not in {sp.get("vent"), sp.get("air")}:
                    features.add("对方核心/" + outcome)
                key = (a.question, outcome)
                m = Match(a, b, outcome, condition, features, sources, supporting)
                # Keep one coherent proof per question/outcome, never combine partial evidence across questions.
                quality = (b.priority, len(features | sources.keys()), bool(a.tasks & b.tasks), bool(a.scenes & b.scenes),
                           bool(a.audiences & b.audiences))
                if key not in found or quality > found[key][0]:
                    found[key] = (quality, m)
    return [v[1] for v in found.values()], sorted(conflicts)


def scoring_facts(matched):
    features = set().union(*(m.features for m in matched))
    sources = defaultdict(set)
    for m in matched:
        for label, keys in m.benefit_sources.items():
            sources[label].update(keys)
    seen = set()
    # A single direct response may appear again as a same-question or supporting benefit.
    # Keep its most direct role; distinct evidence in other questions remains available.
    for label in sorted(sources, key=lambda x: (2 if x.startswith("配套/") else int(x.startswith("同题/")), x)):
        if sources[label] - seen:
            features.add(label)
        seen.update(sources[label])
    return features


ADJACENT = "相邻规格，推荐面积重合"
BROAD_AREA = "同基础市场，不同额定能力的推荐面积重合"
CROSS_FORM = "不同安装形式，额定能力相近"
ADMISSIBLE_SCOPES = {"同基础市场", ADJACENT, BROAD_AREA, CROSS_FORM}


def size_scope(a, b, size_map, market):
    left, right = a["原始规格"], b["原始规格"]
    if a["基础市场"] == b["基础市场"]:
        if any(s.split(" · ")[-1] in market["broad_values"] for s in (left, right)):
            ca, cb = (float(r["额定能力原值"] or 0) for r in (a, b))
            if not min(ca, cb) or max(ca, cb) / min(ca, cb) > 1 + market["capacity_gap"] + 1e-10:
                return "同市场，覆盖能力待核"
        return "同基础市场"
    la, ia = size_map[left]
    lb, ib = size_map[right]
    return "相邻规格，适用范围待核" if la == lb and abs(ia - ib) == 1 else ""


def comparison_scope(a, b, sizes, market, cfg, allow_cross_form):
    scope = size_scope(a.row, b.row, sizes, market)
    area_scope = ADJACENT if scope.startswith("相邻规格") else ""
    if (scope == "同市场，覆盖能力待核" and cfg.get("area_comparison_max_capacity_ratio")
            and sizes[a.row["原始规格"]][0] == sizes[b.row["原始规格"]][0]):
        pair = [float(p.row["额定能力原值"] or 0) for p in (a,b)]
        if min(pair) > 0 and max(pair) <= min(pair) * cfg["area_comparison_max_capacity_ratio"]:
            area_scope = BROAD_AREA
    if area_scope and a.area and b.area:
        lo, hi = max(a.area[0], b.area[0]), min(a.area[1], b.area[1])
        if lo <= hi:
            span = f"{lo:g}" if lo == hi else f"{lo:g}–{hi:g}"
            return area_scope, f"按推荐面积交集 {span} ㎡ 比较，制热工况须另核。依据 {a.area[2]} 和 {b.area[2]}"
    policy = cfg.get("different_form")
    if scope or not policy or not allow_cross_form:
        return scope, ""
    forms = [p.row["原始规格"].split(" · ")[0] for p in (a,b)]
    if set(forms) != set(policy["forms"]) or {a.row["基础市场"], b.row["基础市场"]} != set(policy["markets"]):
        return "", ""
    capacity = [float(p.row["额定能力原值"] or 0) for p in (a,b)]
    # Only compare the high-capacity segments for which the category allows a change of installation.
    if min(capacity) <= 0 or max(capacity) > min(capacity) * (1 + market["capacity_gap"]):
        return "", ""
    core = unique(r.name + r.text for p in (a,b) for rs in p.by_code.values() for r in rs if r.question in p.core)
    if re.search(policy["fixed_installation"], core):
        return "", ""
    return CROSS_FORM, (f"仅在顾客可接受{forms[0]}与{forms[1]}两种安装方式时比较。"
                        f"本品额定能力 {capacity[0]:g} W，候选 {capacity[1]:g} W")


def budget(anchor, peer, cuts, cfg):
    if anchor is None or peer is None:
        return None, None, "缺本品当周同渠道价" if anchor is None else "缺候选当周同渠道价"
    delta = abs(bisect_right(cuts, peer) - bisect_right(cuts, anchor))
    if peer <= anchor:
        return True, delta, "不高于本品预算"
    gap = peer / anchor - 1
    if (delta == 0 and gap <= cfg["price_gap"] + 1e-10) or (delta == 1 and gap <= cfg["boundary_gap"] + 1e-10):
        return True, delta, "加价在可比范围"
    return False, delta, "高于可比预算"


def classify(anchor, peer, scope, budgets, match, conflicts, reference, cfg):
    channels = [ch for ch, (ok, _, _) in budgets.items() if ok]
    priced = [v for v in budgets.values() if v[0] is not None]
    if scope in ADMISSIBLE_SCOPES and (not priced or channels) and match and not conflicts:
        return "认定", unique(m.left.name + " ↔ " + m.right.name for m in match), channels
    gaps = list(conflicts)
    if scope not in ADMISSIBLE_SCOPES:
        gaps.append(scope)
    if priced and not channels:
        gaps.extend(c + " " + v[2] for c, v in budgets.items() if v[0] is False)
    if not match:
        gaps.append("未证实候选以本品同一优先问题参与选择")
    sp = cfg.get("special", {})
    special_core = sp and any(r.question in anchor.core for c in (sp["air"], sp["vent"])
                              for r in anchor.by_code.get(c, []))
    contrary = (peer.attr(sp["vent_attr"]) == peer.attr(sp["air_attr"]) == "否"
                and not any(peer.by_code.get(c) for c in (sp["vent"], sp["air"]))) if special_core else not match
    if all(v[0] is False for v in budgets.values()) and contrary and not reference and not conflicts:
        gaps.append("两渠道均超预算，且换气净化属性均为否" if special_core else "两渠道均超预算，缺少同一优先用途的入围依据")
        return "排除", unique(gaps), []
    return "待核", unique(gaps), []


def rank(accepted, quantities):
    divisor = max(1, len(accepted) - 1)
    for item in accepted:
        wins, comparisons = Counter(), Counter()
        total_wins = Decimal(0)
        for other in accepted:
            if other is item:
                continue
            stronger = item["features"] > other["features"]
            shared = [ch for ch in quantities if item["budgets"][ch][0] is not None
                      and other["budgets"][ch][0] is not None and quantities[ch] > 0]
            if not shared:
                total_wins += int(stronger)
                continue
            weighted_wins = 0
            for ch in shared:
                comparisons[ch] += 1
                feasible, distance, _ = item["budgets"][ch]
                their_distance = other["budgets"][ch][1]
                if feasible and item["features"] >= other["features"] and distance <= their_distance and (
                        stronger or distance < their_distance):
                    wins[ch] += 1
                    weighted_wins += quantities[ch]
            total_wins += Decimal(weighted_wins) / sum(quantities[ch] for ch in shared)
        item["scores"] = {c: Decimal(100 * wins[c]) / n for c,n in comparisons.items()}
        item["score"] = 100 * total_wins / divisor
    for item in accepted:
        item["rank"] = 1 + sum(o["score"] > item["score"] for o in accepted)
