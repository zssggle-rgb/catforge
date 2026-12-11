"""Choose independent cited purchase benefits for a directed whole-product comparison."""
import re
from itertools import combinations


def validate(settings):
    if not isinstance(settings, dict) or not isinstance(settings.get("weights"), dict):
        raise ValueError("整机竞品配置缺少购买理由权重")
    patterns = settings.get("criterion_quote_patterns", {})
    mapped = settings.get("original_claim_criteria", {})
    if not isinstance(mapped, dict) or not isinstance(patterns, dict) or not set(mapped.values()) <= patterns.keys():
        raise ValueError("每个补充卖点映射的关注点须有原文核验规则")
    exclusions = settings.get("criterion_quote_exclusions", {})
    if settings.get("important_reason_role", "both") not in ("both", "either"):
        raise ValueError("重要购买理由角色须配置为 both 或 either")
    single = settings.get("single_reason_min_spec_similarity")
    if single is not None and (type(single) not in (int, float) or not 0 < single <= 1):
        raise ValueError("单项重要购买理由入围的规格相似度须在 (0,1] 内")
    discount = settings.get("strong_reason_discount_floor")
    if discount is not None and (single is None or type(discount) not in (int, float) or not 0 < discount < 1):
        raise ValueError("低价替代须配置规格相似度及 (0,1) 内的价格比")
    if not isinstance(exclusions, dict) or not set(exclusions) <= patterns.keys():
        raise ValueError("原文对象排除规则须对应已配置的关注点")
    for pattern in (*patterns.values(), *exclusions.values()):
        if not isinstance(pattern, str) or not pattern.strip():
            raise ValueError("原文核验规则不能为空")
        re.compile(pattern)
    contexts = settings.get("criterion_contexts", {})
    if not isinstance(contexts, dict) or not set(contexts) <= patterns.keys():
        raise ValueError("对象语境须绑定有原文核验规则的关注点")
    for variants in contexts.values():
        if not isinstance(variants, dict) or len(variants) < 2 or not all(
                isinstance(p, str) and p.strip() for p in variants.values()):
            raise ValueError("对象语境须定义至少两个有依据的范围")
        for pattern in variants.values():
            re.compile(pattern)
    if "purchase_fit" in settings:
        fit = settings["purchase_fit"]
        if not isinstance(fit, dict) or not all(type(fit.get(k)) in (int, float) and 0 < fit[k] <= 1
                                                for k in ("spec_step", "price_step")):
            raise ValueError("规格和价格差距档宽必须在 (0,1] 内")
        specs = fit.get("specs", {})
        if not isinstance(specs, dict):
            raise ValueError("需求规格须按名称配置")
        for rule in specs.values():
            if not isinstance(rule, dict) or not rule.get("when") or not rule.get("unit") or not (rule.get("field") or rule.get("source_patterns")):
                raise ValueError("按需求比较的规格缺少适用条件、单位或来源")
            re.compile(rule["when"])
            if any("value" not in re.compile(p).groupindex for p in rule.get("source_patterns", [])):
                raise ValueError("数量原文须明确捕获同单位的 value")
    weights = settings["weights"]
    scoped = settings.get("reviewed_claim_scopes", {})
    if not isinstance(scoped, dict):
        raise ValueError("已审卖点须逐项配置可比较利益")
    for name, variants in scoped.items():
        if not name or not isinstance(variants, dict) or not variants:
            raise ValueError("已审卖点缺少明确的可比较利益")
        for label, pattern in variants.items():
            if not label or not isinstance(pattern, str) or re.compile(pattern).search(""):
                raise ValueError("可比较利益缺少有效的原文识别条件")
    cap = settings.get("support_cap")
    if (set(weights) != {"core", "focus", "support"}
            or not all(type(v) is int and v > 0 for v in weights.values())
            or not weights["core"] >= weights["focus"] >= weights["support"]
            or type(cap) is not int or cap < 0):
        raise ValueError("购买理由权重须为正整数且核心≥重点≥辅助，辅助分上限须为非负整数")


def evidence_keys(m):
    """Separate namespaces for the two SKUs; repeated parsings of one quotation count once."""
    return frozenset([("question", m.left.question), ("benefit", m.outcome),
                      ("left_point", m.left.point), ("right_point", m.right.point),
                      ("left_claim", m.left.claim), ("right_claim", m.right.claim),
                      ("left_quote", m.left.benefit_quote or m.left.quote),
                      ("right_quote", m.right.benefit_quote or m.right.quote)])


def evaluate(proofs, anchor, settings, *, similar_spec=False):
    weights = settings["weights"]
    core = sum(m.left.question in anchor.core for m in proofs)
    focus = sum(m.left.question not in anchor.core and m.left.priority == 1 for m in proofs)
    support = len(proofs) - core - focus
    def important(match):
        home = match.left.question in anchor.core or match.left.priority >= 1
        peer = match.right.priority >= 1
        return (home or peer) if settings.get("important_reason_role") == "either" else (home and peer)

    active = any(important(m) for m in proofs)
    admitted = active and (len(proofs) >= 2 or (similar_spec and len(proofs) == 1))
    points = core * weights["core"] + focus * weights["focus"] + min(support * weights["support"], settings["support_cap"])
    route = "依据不足"
    if admitted:
        route = "核心需求可比" if core else "其他购买理由可比"
        if len(proofs) == 1:
            route = "规格接近与重要购买理由可比"
    return dict(admitted=admitted, route=route, points=points, core_count=core, focus_count=focus, support_count=support)


def independent(matches, anchor, settings):
    """Try every feasible pair before extending it, so an alias cannot hide a valid alternative."""
    ordered = sorted((m for m in matches if m.outcome and all(
        r.question and r.point and r.claim and r.source and r.quote for r in (m.left, m.right))),
        key=lambda m: (-int(m.left.question in anchor.core), -m.left.priority, -m.right.priority,
                       m.left.question, m.outcome, m.left.point, m.right.point, m.right.question))
    indexed = []
    seen = set()
    for m in ordered:
        keys = evidence_keys(m)
        if keys not in seen:
            indexed.append((keys, m))
            seen.add(keys)
    if not indexed:
        return []
    best = [indexed[0][1]]
    best_rank = None
    for (left_keys, first), (right_keys, second) in combinations(indexed, 2):
        if left_keys & right_keys:
            continue
        used = left_keys | right_keys
        chosen = [first, second]
        for keys, m in indexed:
            if used.isdisjoint(keys):
                used = used | keys
                chosen.append(m)
        result = evaluate(chosen, anchor, settings)
        strength = (result["admitted"], result["points"], result["core_count"], result["focus_count"],
                    sum(m.right.priority > 0 for m in chosen), len(chosen))
        if "purchase_fit" in settings:
            strength = (result["admitted"], result["core_count"], result["focus_count"],
                        result["points"], sum(m.right.priority > 0 for m in chosen), len(chosen))
        if best_rank is None or strength > best_rank:
            best, best_rank = chosen, strength
    return sorted(best, key=lambda m: (m.left.question, m.outcome))
