"""Rank equally important purchase alternatives on comparable, sourced measurements."""
from collections import Counter
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re


def positive(value):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() and number > 0 else None


def measurements(doc, rules):
    """Read same-unit attributes or explicitly labelled amounts in the manufacturer's own slots."""
    result = {}
    for key, rule in rules.items():
        parameter = doc.get("parameters", {}).get("P." + rule.get("field", ""), {})
        value = positive(parameter.get("raw"))
        if value is not None and parameter.get("evidence_id"):
            result[key] = value, parameter["evidence_id"]
            continue
        found = {}
        for slot in doc.get("source_slots", {}).values():
            if slot.get("kind") not in ("selling_point", "positioning") or not slot.get("evidence_id"):
                continue
            for text in (slot.get("title"), slot.get("description")):
                for pattern in rule.get("source_patterns", []):
                    for m in re.finditer(pattern, text or "", re.I):
                        value = positive(m.group("value"))
                        if value is not None:
                            found[value] = slot["evidence_id"] + " " + m.group()
        if len(found) == 1:
            result[key] = next(iter(found.items()))
    return result


def gap_band(anchor, peer, step):
    return int(abs(peer - anchor) / (anchor * Decimal(str(step))))


def purchase_fit(anchor, peer, matches, evaluation, prices, channels, policy):
    settings = policy["purchase_fit"]
    specs, basis = {}, []
    for key, rule in settings.get("specs", {}).items():
        if not any((r.priority >= 1 or r.question in anchor.core) and re.search(rule["when"], r.name)
                   for reasons in anchor.by_code.values() for r in reasons):
            continue
        if key in anchor.measured_specs and key in peer.measured_specs:
            (a, a_ref), (b, b_ref) = anchor.measured_specs[key], peer.measured_specs[key]
            specs[key] = gap_band(a, b, settings["spec_step"])
            basis.append(f"{key} {a}/{b} {rule['unit']}〔{a_ref} ↔ {b_ref}〕")
    a, b = (positive(p.row.get("额定能力原值")) for p in (anchor, peer))
    size = gap_band(a, b, settings["spec_step"]) if a and b else None
    observed = {}
    for ch in channels:
        a, b = (positive(prices.get((p.sku, ch))) for p in (anchor, peer))
        if a and b:
            observed[ch] = gap_band(a, b, settings["price_step"])
    tier = evaluation["core_count"], evaluation["focus_count"]
    support = min(evaluation["support_count"] * policy["weights"]["support"], policy["support_cap"])
    return dict(tier=tier, specs=specs, size=size, price=observed, basis=basis,
                secondary=(sum(m.right.priority >= 1 for m in matches if m.left.priority >= 1), support))


def relative_fit(left, right, channel):
    if left.get("discount", False) != right.get("discount", False):
        return -1 if left.get("discount", False) else 1
    if left["tier"] != right["tier"]:
        return int(left["tier"] > right["tier"]) - int(left["tier"] < right["tier"])
    keys = left["specs"].keys() & right["specs"].keys()
    dims = [(left["specs"][key], right["specs"][key]) for key in keys]
    if not dims and left["size"] is not None and right["size"] is not None:
        dims.append((left["size"], right["size"]))
    if channel in left["price"] and channel in right["price"]:
        dims.append((left["price"][channel], right["price"][channel]))
    directions = {(a > b) - (a < b) for a, b in dims} - {0}
    if directions:
        return -next(iter(directions)) if len(directions) == 1 else 0
    return int(left["secondary"] > right["secondary"]) - int(left["secondary"] < right["secondary"])


def rank_by_fit(items, quantities):
    """Compare only common observed channels; genuine trade-offs award neither side a win."""
    for item in items:
        fit = item["purchase_fit"]
        wins, comparisons = Counter(), Counter()
        total = Fraction()
        for other in items:
            if other is item:
                continue
            opponent = other["purchase_fit"]
            shared = [ch for ch, qty in quantities.items() if qty > 0 and ch in fit["price"] and ch in opponent["price"]]
            if not shared:
                total += int(relative_fit(fit, opponent, None) > 0)
                continue
            won = 0
            for ch in shared:
                feasible = item["budgets"][ch][0]
                other_feasible = other["budgets"][ch][0]
                victory = feasible and (not other_feasible or relative_fit(fit, opponent, ch) > 0)
                wins[ch] += int(victory)
                comparisons[ch] += 1
                won += quantities[ch] * int(victory)
            total += Fraction(won, sum(quantities[ch] for ch in shared))
        rate = 100 * total / max(1, len(items) - 1)
        item["score"] = Decimal(rate.numerator) / rate.denominator
        item["scores"] = {ch: Decimal(100 * wins[ch]) / n for ch, n in comparisons.items()}
    higher = 0
    previous = None
    for pos, item in enumerate(sorted(items, key=lambda i: i["score"], reverse=True), 1):
        if item["score"] != previous:
            higher = pos
            previous = item["score"]
        item["rank"] = higher
