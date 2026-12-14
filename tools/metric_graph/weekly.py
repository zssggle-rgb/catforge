"""Reuse the fact graph's aggregator. Check every emitted observation against source controls."""

from collections import Counter, defaultdict
from copy import deepcopy
from decimal import Decimal

from tools.fact_graph.review import ReviewGraph, hash_of
from .sources import Config, Extract, parse_week, require, week


def _number(value):
    if value is None:
        return None
    amount = Decimal(str(value))
    require(amount.is_finite() and amount >= 0, "Invalid weekly amount")
    return amount


def _raw_total(rows, key):
    values = [_number(r[key]) for r in rows]
    return None if None in values else str(sum(values))


def observations(cfg: Config, frozen: Extract, roster: dict):
    """A missing SKU/week is never synthesized as zero. Unresolved identities stay in the ledger."""
    raw = defaultdict(list)
    indexed = defaultdict(list)
    spec = cfg.facts["inputs"]["weekly_retail"]
    row_id = cfg.facts["field_groups"]["retail"]["row_id"]
    seen_ids = {}
    for row in frozen.retail:
        if spec.get("row_identity", "source_id") == "source_id":
            require(row.get(row_id) is not None, "Missing source ID")
            require(seen_ids.setdefault(row[row_id], row) == row, "Source ID conflict across frozen weeks")
        label = week(row["dt_year"], row["dt_week"])
        raw[row["model_code"], label, row["channel_type"]].append(row)
        if roster[row["model_code"]]["status"] == "matched":
            indexed[label].append(row)
    controls = {}
    for row in frozen.controls:
        key = row["model_code"], week(row["year"], row["week"]), row["channel_type"]
        require(key not in controls, "Duplicate SQL control")
        controls[key] = row
    require(raw.keys() == controls.keys(), "Missing or extra SQL control")
    nodes, ledger = [], []
    total = Counter()
    for label in frozen.weeks:
        facts = deepcopy(cfg.facts)
        year, number = parse_week(label)
        facts["periods"]["weekly"].update(label=label, iso_year=year, iso_week=number)
        graph = ReviewGraph(facts, cfg.model)
        products = {code: "sku-" + hash_of([cfg.project, cfg.category, code])
                    for code, item in roster.items() if item["status"] == "matched"}
        graph.retail(indexed[label], products)
        for node in sorted(graph.nodes.values(), key=lambda n: n["id"]):
            data, ref = node["data"], node["evidence"]
            key = data["model_code"], label, data["channel"]
            rows, control = raw[key], controls[key]
            excluded = ref.get("excluded_duplicate_rows", 0)
            require(len(rows) - excluded == control["rows"], "Weekly row count mismatch")
            qty, amt = _number(data["quantity_units"]), _number(data["amount_cny"])
            require(qty == _number(control["units"]) and amt == _number(control["revenue"]),
                    "Weekly amount mismatch")
            expected = amt / qty if qty and amt is not None else None
            require(_number(data["average_price_cny"]) == expected, "Weekly price mismatch")
            nodes.append(node)
            ledger.append(dict(sku=key[0], week=label, channel=key[2], evidence_id=node["id"],
                               original_rows=len(rows), counted_rows=control["rows"],
                               excluded=excluded, before_units=_raw_total(rows, "sale_num"),
                               before_revenue=_raw_total(rows, "sale_amt"), units=data["quantity_units"],
                               revenue=data["amount_cny"], average_cny=data["average_price_cny"],
                               control_id=hash_of(control)))
            total.update(original=len(rows), counted=control["rows"], excluded=excluded,
                         affected=int(excluded > 0))
    require(len(ledger) == sum(roster[k[0]]["status"] == "matched" for k in raw), "Missing fact")
    total.update(quarantined=len(frozen.retail) - total["original"], groups=len(ledger))
    return nodes, ledger, dict(total)
