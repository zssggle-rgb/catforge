"""Recover additional product benefits from approved manufacturer claims and cited parsed points."""
from collections import defaultdict
from dataclasses import replace
import json
import re

from tools.sku_competition.matching import Reason
from tools.value_battlefields.markets import require


def reviewed_claims(binding, scope):
    from tools.common_claim_graph.common import LINKS, load_review

    spec = json.loads(binding.read_bytes())
    sha = spec["approved_review_sha256"]
    receipt, tables = load_review(binding.parent / spec["review"], sha)
    require(all(receipt[k] == scope[k] for k in ("project_id", "category_code", "snapshot")),
            "卖点审阅批次与竞品画像不一致")
    rows = defaultdict(list)
    for row in tables[LINKS]:
        rows[row["SKU"]].append(row)
    return rows, sha


def citing_points(doc, row, points):
    ref, quote = row["原文编号"], row["证据原句"].strip()
    slot = doc["source_slots"][ref]
    field = {"原文标题": "title", "原文说明": "description"}[row["字段"]]
    start = int(row["起点"])
    require(slot["evidence_id"] == row["原表证据"] and start >= 0
            and quote and slot[field][start:start + len(quote)] == quote, "卖点引文与本款原文不一致")
    return [i for i in points if any(e.get("ref") == ref and e.get("excerpt")
                  and (quote == e["excerpt"] or min(len(quote), len(e["excerpt"])) >= 3
                       and (quote in e["excerpt"] or e["excerpt"] in quote))
                  for e in i.get("evidence", []))]


def additional_offers(doc, rows, existing, mapping):
    """A shared slot alone is ambiguous. Require the same cited passage in a specific parsed point."""
    assigned = {r["卖点编号"] for r in existing if r.get("直接卖点") and r.get("厂家引文")}
    points = [i for i in doc["items"] if i["dimension"] == "卖点"]
    result = []
    for row in rows:
        code = mapping.get(row["编码"])
        if not code:
            continue
        quote = row["证据原句"].strip()
        linked = citing_points(doc, row, points)
        if len(linked) != 1 or linked[0]["id"] in assigned:
            continue
        point = linked[0]
        result.append(Reason("卖点/" + point["id"], 0, row["通用卖点"], row["通用卖点"], code,
                             point["id"], point["name"], row["原表证据"], quote, row["通用卖点"],
                             frozenset(), frozenset(), frozenset(), frozenset(), False, from_claim_review=True))
    return result


def attach_reviewed_benefits(product, doc, rows, scopes, labels):
    """Link a specific benefit to its native buying reason or record it as supporting only."""
    points = [i for i in doc["items"] if i["dimension"] == "卖点"]
    proofs = defaultdict(dict)
    for row in rows:
        variants = scopes.get(row["通用卖点"])
        if not variants:
            continue
        quote = row["证据原句"].strip()
        linked = citing_points(doc, row, points)
        for label, pattern in variants.items():
            if not re.search(pattern, quote, re.I):
                continue
            for item in linked:
                if not re.search(pattern, item["name"], re.I):
                    continue
                benefit = row["编码"] + "/" + label
                labels[benefit] = label
                proofs[item["id"]].setdefault(benefit, (row["原表证据"], quote))
    used = set()
    for code, reasons in product.by_code.items():
        expanded = []
        for r in reasons:
            matches = [(b, src, q) for b,(src,q) in proofs[r.point].items()
                       if src in r.source.split(" | ")]
            for benefit, src, q in matches:
                expanded.append(replace(r, benefit_id=benefit, benefit_quote=q, source=src))
                used.add((r.point, benefit))
            if not matches:
                expanded.append(r)
        product.by_code[code] = expanded
    for item in points:
        for benefit, (src,quote) in proofs[item["id"]].items():
            if (item["id"], benefit) in used:
                continue
            label = labels[benefit]
            product.by_code.setdefault("", []).append(Reason("卖点/"+item["id"], 0, label, label, "", item["id"],
                item["name"], src, quote, label, frozenset(), frozenset(), frozenset(), frozenset(),
                False, benefit_id=benefit, benefit_quote=quote, from_claim_review=True))
