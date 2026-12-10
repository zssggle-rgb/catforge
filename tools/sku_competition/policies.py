"""Category evidence rules. Shared ranking consumes only the result of a comparison."""

import re
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Response:
    outcome: str
    condition: str = ""
    supporting: str = ""
    features: set = field(default_factory=set)
    sources: dict = field(default_factory=lambda: defaultdict(set))
    core_bonus: bool = True


def explicit_same_benefit(left, right):
    """Resolve literal source equivalence without treating an empty or shared code as proof."""
    claim = left.claim.strip()
    same_test = (left.standard.strip() and left.standard.strip() == right.standard.strip())
    same_question = left.name.strip() and left.name.strip() == right.name.strip()
    return bool(len(claim) >= 4 and claim == right.claim.strip() and claim in left.quote and claim in right.quote
                and (same_test or same_question))


class CategoryPolicy:
    def evidence_rejected(self, scope, claim, quote):
        """False for claims the quote explicitly denies, e.g. 不支持洁净制冰 (not 无异味)."""
        patterns = scope.get("exclude_evidence")
        if not patterns:
            return False
        pattern = re.compile(patterns)
        separator = scope.get("quote_separator", "｜|;|；")
        segments = [s.strip() for s in re.split(separator, quote)] + [claim]
        return any(pattern.search(s) for s in segments if s)

    def scope_status(self, product, reason, scope):
        """Return the original qualifying quotation, and any explicit counter-evidence."""
        pattern = scope["evidence"]
        if not re.search(pattern, reason.claim):
            return "", ""
        quote_pattern = scope.get("quote_evidence", pattern)
        quotes = re.split(scope.get("quote_separator", "｜|;|；"), reason.quote)
        quote = next((q.strip() for q in quotes if re.search(quote_pattern, q)), "")
        if not quote:
            return "", ""
        if self.evidence_rejected(scope, reason.claim, reason.quote):
            return quote, "原文有否定或限制"
        attribute = scope.get("attribute")
        if attribute and product.attr(attribute) in scope["absent_values"]:
            return quote, f"{attribute}={product.attr(attribute)} 与卖点矛盾"
        return quote, ""

    def check_scoped_benefits(self, anchor, peer, a, b, cfg):
        for product, reason in ((anchor, a), (peer, b)):
            for rule in cfg.get("criterion_attribute_checks", {}).get(reason.criterion, []):
                value = product.attr(rule["attribute"])
                sources = [row for row in rule["levels"] if value in row["values"]]
                claims = [row for row in rule["levels"]
                          if re.search(row["pattern"], reason.claim) and re.search(row["pattern"], reason.quote)]
                if len(sources) == len(claims) == 1 and sources != claims:
                    return False
        for scope in cfg.get("benefit_scopes", []):
            if scope.get("supplement_only") and scope["benefit_id"] not in (a.benefit_id, b.benefit_id):
                continue
            fields = ("standard", "claim", "name") if scope.get("check_question") else ("standard", "claim")
            if any(re.search(scope["when"], getattr(reason, field))
                   for reason in (a, b) for field in fields):
                for product, reason in ((anchor, a), (peer, b)):
                    quote, conflict = self.scope_status(product, reason, scope)
                    if not quote or conflict:
                        return False
        return True

    def context(self, cfg, scenes, tasks, text):
        return False

    def response(self, anchor, peer, a, b, cfg, reference, cross_form, conflicts, all_factors=False):
        if not b.priority and not all_factors:
            return None
        if not self.check_scoped_benefits(anchor, peer, a, b, cfg):
            return None
        rule = cfg.get("criterion_rules", {}).get(a.criterion, {})
        if any(peer.attr(k) not in values for k, values in rule.get("candidate_attributes", {}).items()):
            return None
        if rule.get("candidate_quote") and not re.search(rule["candidate_quote"], b.claim + b.quote):
            return None
        # Independently sourced proof of the same configured benefit also reaches an
        # unclassified purchase problem whose taxonomy edges do not yet exist.
        common = a.benefit_id and a.benefit_id == b.benefit_id and not (a.benefit_conflict or b.benefit_conflict)
        literal = (not (a.benefit_id or b.benefit_id) and (not a.criterion or a.criterion != b.criterion)
                   and explicit_same_benefit(a, b))
        fit = Response(a.benefit_id if common else a.criterion or "原文利益/" + a.claim)
        original = ((a.from_claim_review or b.from_claim_review) and a.criterion == b.criterion
                    and a.benefit_quote and b.benefit_quote)
        if not (common or literal or original or a.tasks & b.tasks or a.fields & b.fields):
            if not (cross_form and b.priority == 2 and a.scenes & b.scenes and a.audiences & b.audiences):
                return None
            fit.condition = "两款的直接卖点在同一使用场景回应同一客群的核心选择标准"
        supplement = common and any(s.get("supplement_only") and s["benefit_id"] == a.benefit_id
                                    for s in cfg.get("benefit_scopes", []))
        if not supplement and a.scenes and b.scenes and not a.scenes & b.scenes and not a.tasks & b.tasks:
            return None
        return fit

    def exclusion(self, anchor, peer, cfg, matched):
        return "" if matched else "缺少同一优先用途的入围依据"


class AirConditionerPolicy(CategoryPolicy):
    def context(self, cfg, scenes, tasks, text):
        sp = cfg["special"]
        return sp["sleep_scene"] in scenes or bool(tasks.intersection(sp["sleep_tasks"]) and re.search(sp["sleep_words"], text))

    def response(self, anchor, peer, a, b, cfg, reference, cross_form, conflicts, all_factors=False):
        sp = cfg["special"]
        if a.criterion == sp["vent"]:
            fresh = peer.attr(sp["vent_attr"])
            if fresh == "否":
                conflicts.add("厂家换气宣传与新风属性冲突")
            if fresh != "是":
                return None
            return Response(a.criterion, "对优先换气的选择成立，净化能力另核", core_bonus=False)
        if a.criterion == sp["air"]:
            if (not b.priority or peer.attr(sp["air_attr"]) == "否" or sp["air_task"] not in b.tasks
                    or not re.search(sp["room_air"], b.claim + b.quote, re.I)):
                return None
            return Response(a.criterion, "对优先处理室内空气的选择成立，关窗换气能力另核", core_bonus=False)
        if a.criterion != sp["sound"] or not a.context_match:
            return super().response(anchor, peer, a, b, cfg, reference, cross_form, conflicts, all_factors)
        if not b.context_match or (not b.priority and not reference):
            return None
        related = [r for c in sp["sleep_benefits"] for r in peer.by_code.get(c, []) if r.question == b.question]
        secondary = [r for c in sorted(anchor.support) for r in peer.by_code.get(c, []) if r.priority == 2]
        if b.priority < 2 and not (related or secondary or reference):
            return None
        fit = Response("卧室整晚安静冷暖")
        if related or secondary:
            fit.supporting = (related or secondary)[0].cite()
        for r in related:
            fit.sources["同题/" + r.criterion].add((r.question, r.point, r.criterion))
        for r in secondary:
            if r.criterion not in sp["sleep_benefits"] or r.criterion in sp.get("score_secondary_overlap", []):
                fit.sources["配套/" + r.criterion].add((r.question, r.point, r.criterion))
        if sp["vent"] in anchor.by_code and re.search(sp["vent_condition"], a.text):
            if peer.attr(sp["vent_attr"]) == "是" and re.search(sp["vent_sound"], b.claim):
                fit.features.add("新风开启时低噪")
            else:
                fit.condition = "仅卧室安睡优先时成立，未证实新风开启时的声级"
        return fit

    def exclusion(self, anchor, peer, cfg, matched):
        sp = cfg["special"]
        codes = (sp["air"], sp["vent"])
        if not any(r.question in anchor.core for c in codes for r in anchor.by_code.get(c, [])):
            return super().exclusion(anchor, peer, cfg, matched)
        if peer.attr(sp["vent_attr"]) == peer.attr(sp["air_attr"]) == "否" and not any(peer.by_code.get(c) for c in codes):
            return "且换气净化属性均为否"
        return ""


POLICIES = {"generic": CategoryPolicy(), "air_conditioner": AirConditionerPolicy()}


def category_policy(cfg):
    name = cfg.get("policy", "generic")
    if name not in POLICIES or (name == "generic" and cfg.get("special")):
        raise ValueError("请为品类选择有效的竞品策略")
    return POLICIES[name]
