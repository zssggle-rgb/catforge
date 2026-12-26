"""Compare incoming documents with the approved edition without rebinding its evidence."""
from collections import Counter, defaultdict
from dataclasses import dataclass
import re

from tools.metric_graph.sources import require
from .candidates import impact
from .sources import fingerprints


@dataclass(frozen=True)
class Reconciliation:
    blocked: dict[str, list[str]]
    pending: dict[str, list[str]]
    references: dict[str, list[dict]]


def _index(rows):
    """One stable reference per period of this SKU. Do not guess between duplicates."""
    items = {r["period"]: r for r in rows}
    if (len(items) != len(rows) or len({r["id"] for r in rows}) != len(rows)
            or any(type(r["id"]) is not int or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", p or "")
                   for p, r in items.items())):
        return None
    return items


def reconcile(roster, material, baseline, inventory, valid, allowed):
    """Restore old IDs only in a temporary comparison copy. Neither input is changed."""
    previous = {r["model_code"]: r["claims"] for r in inventory}
    require(len(previous) == len(inventory) and previous.keys() == allowed, "Incomplete baseline inventory")
    rows = defaultdict(list)
    aligned = []
    for item in material:
        if item["source"] == "manufacturer":
            rows[item["row"]["model_code"]].append(item["row"])
        else:
            require(item["source"] == "attributes", "Unexpected profile source")
            aligned.append(item)
    references, blocked = {}, {}
    ids = Counter(r["id"] for group in rows.values() for r in group)
    for product in roster:
        sku = product["model_code"]
        group = rows[sku]
        before = _index(previous.get(sku, []))
        after = _index([dict(r, period=r["data_period"]) for r in group])
        if (before is None or after is None or not before.keys() <= after.keys()
                or any(ids[r["id"]] != 1 for r in group)
                or any((old["model"], old["brand"], old["category"]) !=
                       (after[p]["model_name"], after[p]["brand"], after[p]["category"])
                       for p, old in before.items())):
            blocked[sku] = ["ambiguous_or_missing_reference"]
            aligned.extend(dict(source="manufacturer", row=r) for r in group)
            continue
        for row in group:
            period = row["data_period"]
            if period in before and before[period]["id"] != row["id"]:
                old_id = before[period]["id"]
                references.setdefault(sku, []).append(dict(period=period, old=old_id, new=row["id"]))
                row = dict(row, id=old_id)
            aligned.append(dict(source="manufacturer", row=row))
    changes = impact(baseline, fingerprints(roster, aligned))
    for sku in allowed - valid.keys():
        blocked[sku] = ["eligibility_lost"]
    for sku in valid.keys() - allowed:
        changes.setdefault(sku, []).append("eligibility")
    for sku, reasons in changes.items():
        if set(reasons) & {"scope", "entered", "exited"}:
            blocked.setdefault(sku, reasons)
    return Reconciliation(blocked, {s: v for s, v in changes.items() if s not in blocked}, references)
