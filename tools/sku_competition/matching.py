"""Directed purchase substitution based on a pair of evidence-linked SKU profiles."""

import re
from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from decimal import Decimal
from difflib import SequenceMatcher

from tools.sku_competition.policies import category_policy, explicit_same_benefit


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
    context_match: bool

    benefit_id: str = ""
    benefit_quote: str = ""
    benefit_conflict: str = ""
    from_claim_review: bool = False
    comparison_context: str = ""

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
    comparison_range: tuple = ()
    review_source: str = ""

    question_names: dict = field(default_factory=dict)
    measured_specs: dict = field(default_factory=dict)
    similarity_evidence: dict = field(default_factory=dict)
    offer_conflicts: tuple = ()
    declared_set: str = ""
    positioning: dict = field(default_factory=dict)
    cited_slots: dict[str, str] = field(default_factory=dict)

    def attr(self, key):
        raw = self.attributes.get("P." + key, {}).get("raw")
        return "未知" if raw is None or raw == "" or raw == "-" else str(raw)


def product(row, doc, evidence, tasks, scenes, audiences, cfg, *, pool_recheck=False):
    policy = category_policy(cfg)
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
        context_match = policy.context(cfg, scene_codes[key], question_tasks, r["购买问题"] + r["厂家引文"])
        for c in sorted(codes(r["通用关注点"]) or {""}):
            by_code[c].append(Reason(key[0], {"核心选购因素": 2, "重点比较因素": 1}.get(r["角色"], 0),
                                     r["因素名称"], r["购买问题"], c, key[1], r["直接卖点"], r["原文依据"],
                                     r["厂家引文"], r.get("选择标准", ""), codes(r["战场编码"]), frozenset(linked),
                                     frozenset(scene_codes[key]), frozenset(audience_codes[key]), context_match))
    groups = doc["产品定义画像"]["产品分组"]
    proposal = unique(g["顾客利益"] for g in groups if g["角色"] == "本款价值主张")
    benefits = unique(g["顾客利益"] for g in groups if g["角色"] != "本款价值主张")
    support = {k for k, pattern in cfg.get("support_patterns", {}).items() if re.search(pattern, benefits)}
    questions = doc["购买决策因素画像"]["购买问题"]
    core = [q["编号"] for q in questions if q["本款角色"] == "核心选购因素"]
    drivers = doc.get("候选价值驱动因素", [])
    driver_text = unique(str(x.get("名称", x.get("因素名称", ""))) for x in drivers if isinstance(x, dict))
    names = {r["问题编号"]: r["因素名称"] for r in evidence}
    names.update({q["编号"]: q["因素名称"] for q in questions if q.get("因素名称")})
    result = Product(row["SKU"], row, by_code, core, proposal, driver_text, support, doc["parameters"],
                     question_names=names)
    primary = [s for s in doc.get("source_slots", {}).values()
               if s.get("slot") == 1 and s.get("title") and s.get("evidence_id")]
    if len(primary) == 1:
        result.positioning = {k: primary[0].get(k) for k in ("title", "description", "evidence_id")}
    if pool_recheck:
        result.cited_slots = {s["evidence_id"]: s["description"] for s in doc.get("source_slots", {}).values()
                              if s.get("evidence_id") and s.get("description")}
    if rules := cfg.get("offer_scope"):
        result.offer_conflicts = offer_conflicts(result, doc["source_slots"], rules)
    if cfg.get("category_code") == "WASHER" and (pool_recheck or (result.offer_conflicts and result.attr("drying") == "无")):
        _bind_kit(result)
    label_benefits(result, cfg)
    return result


def _bind_kit(product):
    """The dryer feature of one unit cannot identify a two-unit offer."""
    source = product.positioning
    title = source.get("title", "")
    if (not re.search("洗[烘干]套装", title) or
            re.search("另购|选配|可搭配|不含|非(?:洗[烘干])?套装|不支持|可另配", title)):
        return
    product.declared_set = f'{title}〔{source["evidence_id"]}〕'
    if not product.offer_conflicts:
        product.offer_conflicts = (f'厂家明确套装，成交单元待核〔{source["evidence_id"]}〕',)


def offer_conflicts(product, source_slots, rules):
    """Detect declarations for a different sale unit before comparing price or capacity."""
    result = []
    for rule in rules:
        if product.attr(rule["attribute"]) not in rule["values"]:
            continue
        for slot in source_slots.values():
            if slot["slot"] not in rule["slots"]:
                continue
            text = " ".join(filter(None, (slot.get("title"), slot.get("description"))))
            if re.search(rule["pattern"], text) and not (
                    rule.get("exclude") and re.search(rule["exclude"], text)):
                result.append(f'{rule["name"]}〔{slot["evidence_id"]}〕')
    return tuple(dict.fromkeys(result))


def label_benefits(product, cfg):
    """Keep the original question and criterion on each independently supported scoped benefit."""
    policy = category_policy(cfg)
    scopes = cfg.get("benefit_scopes", [])
    restrictive = {s["benefit_id"] for s in scopes if s.get("benefit_id") and not s.get("supplement_only")}
    for code, reasons in product.by_code.items():
        labelled = []
        for reason in reasons:
            proofs = []
            for scope in scopes:
                if not scope.get("benefit_id"):
                    continue
                quote, conflict = policy.scope_status(product, reason, scope)
                if quote:
                    proofs.append(replace(reason, benefit_id=scope["benefit_id"], benefit_quote=quote,
                                          benefit_conflict=conflict))
            if not any(p.benefit_id in restrictive for p in proofs):
                labelled.append(reason)
            labelled.extend(proofs)
        product.by_code[code] = labelled


@dataclass
class Match:
    left: Reason
    right: Reason
    outcome: str
    condition: str
    features: set
    benefit_sources: dict
    supporting: str = ""


def criterion_evidence(reason, cfg):
    """Trace the comparable part of a compound need to one manufacturer quotation."""
    if reason.benefit_id:
        return reason
    pattern = cfg["decision_portfolio"].get("criterion_quote_patterns", {}).get(reason.criterion)
    if not pattern:
        return reason
    patterns = cfg["decision_portfolio"]["criterion_quote_patterns"]
    excluded = cfg["decision_portfolio"].get("criterion_quote_exclusions", {}).get(reason.criterion)
    candidates = [v.strip() for v in re.split(r"[｜|；;。]", reason.quote) if re.search(pattern, v, re.I)
                  and not (excluded and re.search(excluded, reason.claim + " " + v, re.I))]
    if not candidates:
        return None

    def specificity(clause):
        other_topics = sum(bool(re.search(pat, clause, re.I)) for code, pat in patterns.items() if code != reason.criterion)
        similarity = SequenceMatcher(None, reason.claim, clause).ratio()
        return (-other_topics, similarity)

    contexts = cfg["decision_portfolio"].get("criterion_contexts", {}).get(reason.criterion)
    if contexts:
        # A broad criterion needs a single compatible object/use in the cited clause.
        # The parsed point may narrow a clause, but cannot supply the only source evidence.
        def labels(text):
            return {name for name, pattern in contexts.items() if re.search(pattern, text, re.I)}
        intended = labels(reason.name)
        scoped = []
        for clause in candidates:
            found = labels(clause)
            if len(found) != 1 or (intended and not found <= intended):
                continue
            scoped.append((clause, next(iter(found))))
        if not scoped or len({context for _, context in scoped}) != 1:
            return None
        clause, context = max(scoped, key=lambda item: specificity(item[0]))
        return replace(reason, benefit_quote=clause, comparison_context=context)
    return replace(reason, benefit_quote=max(candidates, key=specificity))


def matches(anchor, peer, cfg, reference, cross_form=False, focused=False, all_factors=False):
    policy = category_policy(cfg)
    found = {}
    conflicts = set()
    for criterion, reasons in anchor.by_code.items():

        for reason in reasons:
            a = criterion_evidence(reason, cfg) if all_factors else reason
            if a is None:
                continue
            if not all_factors and a.question not in anchor.core and not (focused and a.priority == 1):
                continue
            others = list(peer.by_code.get(criterion, ()))
            others.extend(b for k, rs in peer.by_code.items() if k != criterion for b in rs
                          if (a.benefit_id and b.benefit_id == a.benefit_id)
                          or (not (a.benefit_id or b.benefit_id) and explicit_same_benefit(a, b)))
            for reason_b in others:
                b = criterion_evidence(reason_b, cfg) if all_factors else reason_b
                if b is None:
                    continue
                if a.comparison_context != b.comparison_context:
                    continue
                if (a.benefit_id or b.benefit_id) and a.benefit_id != b.benefit_id:
                    continue
                if a.benefit_conflict or b.benefit_conflict:
                    continue
                if not (criterion or a.benefit_id or explicit_same_benefit(a, b)):
                    continue
                fit = policy.response(anchor, peer, a, b, cfg, reference, cross_form, conflicts, all_factors)
                if fit is None:
                    continue
                fit.features.add(fit.outcome)
                fit.sources[fit.outcome].add((b.question, b.point, b.criterion))
                if b.priority == 2 and fit.core_bonus:
                    fit.features.add("对方核心/" + fit.outcome)
                key = (a.question, fit.outcome)
                if all_factors:
                    key += (a.point, b.question, b.point, a.claim, b.claim)
                m = Match(a, b, fit.outcome, fit.condition, fit.features, fit.sources, fit.supporting)
                # Keep one coherent proof per question/outcome, never combine partial evidence across questions.
                quality = (b.priority, len(m.features | m.benefit_sources.keys()), bool(a.tasks & b.tasks), bool(a.scenes & b.scenes),
                           bool(a.audiences & b.audiences))
                if key not in found or quality > found[key][0]:
                    found[key] = (quality, m)
    return [v[1] for v in found.values()], sorted(conflicts)


def scoring_facts(matched):
    # Preserve every match for audit. Collapse equivalent raw-code aliases only for scoring.
    counted = []
    seen_pairs = set()
    for m in matched:
        if isinstance(m, Match) and explicit_same_benefit(m.left, m.right):
            proof = (m.left.source, m.left.point, m.right.source, m.right.point,
                     m.left.claim, m.right.claim, m.left.benefit_id)
            if proof in seen_pairs:
                continue
            seen_pairs.add(proof)
        counted.append(m)
    matched = counted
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


ADJACENT = "相邻规格，适用范围重合"
BROAD_AREA = "同基础市场，不同额定能力的适用范围重合"
CROSS_FORM = "不同形态，规格能力相近"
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
    if scope and (getattr(a, "offer_conflicts", ()) or getattr(b, "offer_conflicts", ())):
        note = unique(f"{side} {reason}" for side, product in (("本品", a), ("候选", b))
                      for reason in getattr(product, "offer_conflicts", ()))
        return "销售组合与单机事实待核", note
    range_scope = ADJACENT if scope.startswith("相邻规格") else ""
    if (scope == "同市场，覆盖能力待核" and cfg.get("range_comparison_max_capacity_ratio")
            and sizes[a.row["原始规格"]][0] == sizes[b.row["原始规格"]][0]):
        pair = [float(p.row["额定能力原值"] or 0) for p in (a,b)]
        if min(pair) > 0 and max(pair) <= min(pair) * cfg["range_comparison_max_capacity_ratio"]:
            range_scope = BROAD_AREA
    if range_scope and a.comparison_range and b.comparison_range:
        lo, hi = max(a.comparison_range[0], b.comparison_range[0]), min(a.comparison_range[1], b.comparison_range[1])
        if lo <= hi:
            span = f"{lo:g}" if lo == hi else f"{lo:g}–{hi:g}"
            rule = cfg["comparison_range"]
            note = rule.get("condition", "")
            return range_scope, (f"按{rule['metric']}交集 {span} {rule['unit']} 比较{note}。"
                                 f"依据 {a.comparison_range[2]} 和 {b.comparison_range[2]}")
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
    return CROSS_FORM, (f"仅在顾客可接受{forms[0]}与{forms[1]}两种{policy['form_label']}时比较。"
                        f"本品{policy['capacity_label']} {capacity[0]:g} {policy['unit']}，候选 {capacity[1]:g} {policy['unit']}")


def budget(anchor, peer, cuts, cfg):
    if anchor is None or peer is None:
        return None, None, "缺本品当周同渠道价" if anchor is None else "缺候选当周同渠道价"
    delta = abs(bisect_right(cuts, peer) - bisect_right(cuts, anchor))
    if peer <= anchor:
        if peer < anchor * cfg.get("minimum_peer_price_ratio", 0):
            return False, delta, "低于本品可比价位"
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
    contrary = category_policy(cfg).exclusion(anchor, peer, cfg, match)
    if all(v[0] is False for v in budgets.values()) and contrary and not reference and not conflicts:
        channel_scope = "两渠道" if len(budgets) == 2 else "已有渠道"
        gaps.append(channel_scope + "均超出可比价位，" + contrary)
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
            left = item.get("purchase_points", item["features"])
            right = other.get("purchase_points", other["features"])
            stronger = left > right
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
                if feasible and left >= right and distance <= their_distance and (
                        stronger or distance < their_distance):
                    wins[ch] += 1
                    weighted_wins += quantities[ch]
            total_wins += Decimal(weighted_wins) / sum(quantities[ch] for ch in shared)
        item["scores"] = {c: Decimal(100 * wins[c]) / n for c,n in comparisons.items()}
        item["score"] = 100 * total_wins / divisor
    tiers = defaultdict(list)
    for item in accepted:
        tiers[item["score"]].append(item)
    position = 1
    for score in sorted(tiers, reverse=True):
        tier = tiers[score]
        signatures = {item.get("core_signature") for item in tier}
        comparable = len(tier) > 1 and len(signatures) == 1 and all(signatures)
        for item in tier:
            item["rank"] = position
            if comparable:
                facts = item["secondary_features"]
                item["focus_wins"] = sum(facts > other["secondary_features"] for other in tier)
                item["focus_peers"] = len(tier) - 1
        if comparable:
            for item in tier:
                item["rank"] += sum(other["focus_wins"] > item["focus_wins"] for other in tier)
        position += len(tier)
