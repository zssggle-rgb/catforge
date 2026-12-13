"""Grade each shared purchase reason once using the sealed SKU evidence."""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from tools.sku_competition.matching import ADMISSIBLE_SCOPES, Match, Reason, unique
from tools.sku_competition.purchase_fit import positive
from tools.value_battlefields.markets import require


@dataclass(frozen=True)
class ReasonRule:
    key: str
    name: str
    points: int
    response: re.Pattern
    complete: re.Pattern
    exclude: re.Pattern | None


@dataclass(frozen=True)
class Evidence:
    reason: Reason
    grade: Decimal


def rules(settings):
    weights = settings["weights"]
    require(set(weights) == {"reasons", "specification", "price"}
            and all(type(value) is int and value > 0 for value in weights.values())
            and sum(weights.values()) == 100, "相似度的三项正整数权重之和须为 100")
    for key in ("minimum_spec_similarity", "minimum_reason_coverage"):
        require(type(settings[key]) in (int, float) and 0 < settings[key] <= 1, key + " 须在 (0, 1]")
    result = []
    seen = set()
    for row in settings["reasons"]:
        key = row["key"]
        require(isinstance(key, str) and key.strip() and key not in seen and row["name"].strip()
                and type(row["points"]) is int and row["points"] > 0, "购买理由编码、名称、分值缺失或重复")
        require(all(row[k].strip() for k in ("response", "complete")), "购买理由的证据规则为空")
        result.append(ReasonRule(key, row["name"], row["points"], re.compile(row["response"], re.I),
                                 re.compile(row["complete"], re.I),
                                 re.compile(row["exclude"], re.I) if row.get("exclude") else None))
        seen.add(key)
    require(result, "相似度需要配置购买理由")
    return result


def profile_evidence(product, doc, configured):
    """Use existing parsed selling-point citations, even when their graph labels differ."""
    linked = defaultdict(list)
    for items in product.by_code.values():
        for reason in items:
            if not reason.from_claim_review and not reason.benefit_conflict:
                linked[reason.point].append(reason)

    found = defaultdict(list)
    for item in doc["items"]:
        if item["dimension"] != "卖点":
            continue
        fragments = defaultdict(list)
        for cite in item["evidence"]:
            slot = doc["source_slots"][cite["ref"]]
            quote = cite["excerpt"].strip()
            if not quote or not any(quote in (slot.get(field) or "") for field in ("title", "description")):
                continue
            fragments[cite["ref"]].append(quote)
        for ref, quotes in fragments.items():
            slot = doc["source_slots"][ref]
            # A condition such as an add-on applies even to another cited fragment from this slot.
            source_text = " ".join(filter(None, (slot.get("title"), slot.get("description"))))
            for rule in configured:
                qualifying = [quote for quote in quotes if rule.response.search(quote)]
                if not qualifying or not rule.response.search(item["name"]):
                    continue
                if rule.exclude and rule.exclude.search(source_text):
                    continue
                candidates = [r for r in linked[item["id"]] if rule.response.search(r.name + " " + r.standard)]
                original = max(candidates, key=lambda r: r.priority, default=None)
                full = next((quote for quote in quotes if rule.complete.search(quote)), "")
                quote = max(qualifying, key=len)
                if full and full not in quote:
                    quote = " ｜ ".join((quote, full))
                reason = Reason(
                    original.question if original else "卖点/" + item["id"],
                    original.priority if original else 0,
                    original.name if original else rule.name,
                    original.text if original else rule.name,
                    original.criterion if original else "",
                    item["id"], item["name"], slot["evidence_id"], quote,
                    original.standard if original else rule.name,
                    original.fields if original else frozenset(),
                    original.tasks if original else frozenset(),
                    original.scenes if original else frozenset(),
                    original.audiences if original else frozenset(),
                    False,
                )
                found[rule.key].append(Evidence(reason, Decimal(1) if full else Decimal("0.5")))
    return {key: sorted(evidence, key=lambda e: (e.grade, len(e.reason.quote)), reverse=True)
            for key, evidence in found.items()}


def comparable_ratio(left, right):
    a, b = positive(left), positive(right)
    return min(a, b) / max(a, b) if a is not None and b is not None else None


def covers_important_questions(anchor):
    """Activate scoped grading only when its cited selling points cover this SKU's own main reasons."""
    reasons = [reason for group in anchor.by_code.values() for reason in group if reason.priority >= 1]
    scored_points = {entry.reason.point for entries in anchor.similarity_evidence.values() for entry in entries}
    important = set(anchor.core) | {r.question for r in reasons}
    return bool(important) and important <= {
        r.question for r in reasons if r.point in scored_points
    }


def assessment(anchor, peer, scope, settings, configured, budgets, prices, channels, evidence_check=None):
    """Calculate evidence, scope and market similarity independently of candidate marketing roles."""
    matches, details, seen_a, seen_b = [], [], set(), set()
    earned = possible = Decimal(0)
    for rule in sorted(configured, key=lambda r: -r.points):
        evidence_a = anchor.similarity_evidence.get(rule.key, ())
        if not evidence_a:
            continue
        evidence_b = peer.similarity_evidence.get(rule.key, ())
        own = next((e for e in evidence_a if (e.reason.source, e.reason.quote) not in seen_a), None)
        if own is None:
            continue
        other = next((e for e in evidence_b if (e.reason.source, e.reason.quote) not in seen_b
                      and (evidence_check is None or evidence_check(own.reason, e.reason))), None)
        seen_a.add((own.reason.source, own.reason.quote))
        grade = min(own.grade, other.grade) if other else Decimal(0)
        maximum = rule.points * own.grade
        possible += maximum
        earned += rule.points * grade
        details.append(dict(reason=rule.name, grade=float(grade), max_points=float(maximum),
                            points=float(rule.points * grade),
                            anchor=own.reason.cite(),
                            candidate=other.reason.cite() if other else ""))
        if grade:
            seen_b.add((other.reason.source, other.reason.quote))
            matches.append(Match(own.reason, other.reason, rule.name, "", {rule.name}, {}))

    if not possible:
        return None
    coverage = earned / possible
    size = comparable_ratio(anchor.row.get("额定能力原值"), peer.row.get("额定能力原值"))
    size_ok = scope in ADMISSIBLE_SCOPES and (
        size is None or size >= Decimal(str(settings["minimum_spec_similarity"])))
    metric = score_components(anchor, peer, coverage, size, settings, budgets, prices, channels)
    problems = []
    if coverage < Decimal(str(settings["minimum_reason_coverage"])):
        problems.append("共同购买理由证据覆盖不足")
    if not size_ok:
        problems.append("基础市场或整机规格相似度不足")
    if metric["price_observed"] and not metric["channels"]:
        problems.extend(ch + " " + budgets[ch][2] for ch in channels if budgets[ch][0] is False)
    return dict(metric, matches=matches, admitted=not problems, coverage=coverage, details=details,
                evidence_ok=coverage >= Decimal(str(settings["minimum_reason_coverage"])),
                size_ok=size_ok, problems=problems)


def score_components(anchor, peer, coverage, size, settings, budgets, prices, channels):
    shared = {ch: ratio for ch in channels if (ratio := comparable_ratio(
        prices.get((anchor.sku, ch)), prices.get((peer.sku, ch)))) is not None}
    allowed = [ch for ch in shared if budgets[ch][0]]
    chosen = allowed or list(shared)
    price = sum(shared[ch] for ch in chosen) / len(chosen) if chosen else None
    weights = settings["weights"]
    components = {"reasons": coverage, "specification": size, "price": price}
    used = sum(weights[k] for k, value in components.items() if value is not None)
    points = {k: value * weights[k] if value is not None else None for k, value in components.items()}
    score = (sum(p for p in points.values() if p is not None) * 100 / used).quantize(Decimal("0.01"))
    return dict(score=score, channels=allowed, points=points, scored_weight=used, price_observed=bool(shared))


def from_linked_reasons(anchor, peer, matches, settings, budgets, prices, channels):
    """Use the whole upstream portfolio if specialised grading covers only some important reasons."""
    reasons = {}
    evidence = {}
    for group in anchor.by_code.values():
        for reason in group:
            if not reason.from_claim_review and reason.priority >= 1:
                reasons.setdefault(reason.question, reason)
    for match in matches:
        evidence.setdefault(match.left.question, match)
    details = [dict(reason=reason.name, grade=int(key in evidence), max_points=reason.priority,
                    points=reason.priority if key in evidence else 0, anchor=reason.cite(),
                    candidate=evidence[key].right.cite() if key in evidence else "")
               for key, reason in reasons.items()]
    possible = sum(item["max_points"] for item in details)
    coverage = Decimal(sum(item["points"] for item in details)) / max(1, possible)
    size = comparable_ratio(anchor.row.get("额定能力原值"), peer.row.get("额定能力原值"))
    return dict(score_components(anchor, peer, coverage, size, settings, budgets, prices, channels),
                details=details)


def columns(fit):
    values = {label: ("" if fit["points"][key] is None else f"{fit['points'][key]:.2f}")
              for key, label in (("reasons", "购买理由相似分"), ("specification", "规格相似分"), ("price", "价格相似分"))}
    values.update(相似度试算=f"{fit['score']:.2f}", 可比分项权重=fit["scored_weight"],
                  购买理由分项=json.dumps(fit["details"], ensure_ascii=False, separators=(",", ":")))
    return values


def rank(items):
    previous = None
    for position, item in enumerate(sorted(items, key=lambda row: row["similarity"]["score"], reverse=True), 1):
        score = item["similarity"]["score"]
        if score != previous:
            rank_number = position
            previous = score
        item.update(score=score, rank=rank_number, scores={})
