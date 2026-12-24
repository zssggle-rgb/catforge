"""Directed reason comparisons. Retrieval is a lead, never a product claim."""
from bisect import bisect_right
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from math import fsum, log
import re
from typing import TypedDict
from unicodedata import normalize

from intake import require
from market_policy import limits


class Comparison(TypedDict):
    scope: dict
    source: dict
    schema: str
    review_status: str
    confidence: str
    products: dict


def terms(text):
    value = normalize("NFKC", text).lower()
    return set(re.findall(r"(?=([一-鿿]{2}))", value) +
               re.findall(r"[0-9]+(?:\.[0-9]+)?(?:[a-z0-9%°]+(?:/[0-9a-z]+)?)?|[a-z]{2,}", value))


def calendar(rows, periods, products):
    """No cross-week/channel pairing, no substitution for missing or returned units."""
    cells = {s: {} for s in products}
    for row in rows:
        s = row["model_code"]
        key = row["period_label"], row["channel"]
        if s not in cells or key[0] not in periods["recent"] or key[1] not in periods["channels"]:
            continue
        try:
            units, amount = (Decimal(str(row[k])) for k in ("quantity_units", "amount_cny"))
        except (InvalidOperation, KeyError):
            continue
        if all(x.is_finite() and x > 0 for x in (units, amount)):
            require(key not in cells[s], "同款同周渠道成交记录重复")
            cells[s][key] = amount / units
    return cells


def pool(data, s):
    members, cells, nodes = data["members"], data["cells"], data["nodes"]
    left = members[s]
    policy = data["market"]["price_cuts"]
    cuts = limits(policy, left["spec"]) if not isinstance(policy, dict) or left["spec"] else []
    ranks = {v["sku"]: v["rank"] for v in data["main"][s]}
    result = {}
    for t in sorted(cells):
        if t == s:
            continue
        right = members[t]
        same = bool(left["segment"] and left["segment"] == right["segment"])
        match = bool(left["segment"] and right["segment"] and left["spec"] and left["spec"] == right["spec"])
        if data["market"].get("capacity_cuts"):
            match = match and left["capacity_band"] is not None and left["capacity_band"] == right["capacity_band"]
        if t not in ranks and not (same or match):
            continue
        shared = sorted(cells[s].keys() & cells[t].keys())
        if isinstance(policy, dict) and (not left["spec"] or left["spec"] != right["spec"]):
            shared = []
        overlap = sorted({k[0] for k in shared if bisect_right(cuts, cells[s][k]) == bisect_right(cuts, cells[t][k])})
        if t not in ranks and not same and len(overlap) < 2:
            continue
        brand = nodes[s].get("brand")
        result[t] = dict(rank=ranks.get(t), segment=same, overlap=overlap, cells=len(shared),
                         lower=sum(cells[t][k] < cells[s][k] for k in shared),
                         higher=sum(cells[t][k] > cells[s][k] for k in shared),
                         same_brand=bool(brand and brand == nodes[t].get("brand")),
                         internal=nodes[s].get("own") is True and nodes[t].get("own") is True)
    return result


def evidence(data):
    """Use the immutable source kind, not a presumed sheet column or slot number."""
    index = {}
    for s, product in sorted(data["graph"]["products"].items()):
        slots = data["docs"][s]["groups"]["facts"]["value"]["source_slots"]
        index[s] = {ref: row for ref, row in sorted(product["passages"].items())
                    if slots[row["slot"]]["kind"] != "audience_text" and row["text"].strip()}
    return index


class Retrieval:
    def __init__(self, index):
        freq = Counter()
        table = {}
        for s, entries in index.items():
            slots = table[s] = defaultdict(set)
            for row in entries.values():
                slots[row["slot"]].update(terms(row["text"]))
            freq.update(set().union(*slots.values()))
        self.weights = {k: log((1 + len(table)) / (1 + v)) + 1 for k, v in freq.items()}
        self.unseen = log(1 + len(table)) + 1
        self.groups = {s: [(slot, words, self.weight(words)) for slot, words in entries.items()]
                       for s, entries in table.items()}

    def weight(self, words):
        return fsum(self.weights.get(k, self.unseen) for k in words)

    def find(self, targets, query):
        words = set().union(*(terms(t) for t in query))
        length = self.weight(words)
        for t in targets:
            scored = []
            for slot, tokens, size in self.groups[t]:
                shared = words & tokens
                if shared:
                    scored.append((-round(2 * self.weight(shared) / (size + length), 6), slot))
            yield t, [slot for _, slot in sorted(scored)[:2]]


def previous(graph, s, h, t):
    """Baseline requires the actual reason, not a different shared item on this pair."""
    product = graph["products"][s]
    facets = graph["benefits"]
    pair = graph["pairs"][s].get(t)
    if not pair:
        return []
    found = []
    for q, row in product["fields"].items():
        if h in row["active"]:
            found.extend(k for k in pair["axes"][q]["both"] if h in row["paths"][k]["reasons"])
            paths = facets["products"][s]["fields"][q]["paths"]
            found.extend(k for k in facets["pairs"][s][t].get(q, []) if h in paths[k]["reasons"])
    return sorted(set(found))


def generate(data, skus, index) -> Comparison:
    engine = Retrieval(index)
    graph = data["graph"]
    products = {}
    for s in sorted(skus):
        original = graph["products"][s]
        opponents = pool(data, s)
        reasons, other = {}, {}
        for h, item in sorted(original["reasons"].items()):
            refs = sorted(index[s].keys() & set(item["refs"]))
            if item["role"] not in ("核心", "重要"):
                other[h] = refs
                continue
            query = [item["text"]] + [index[s][ref]["text"] for ref in refs]
            trials = {t: dict(slots=slots, prior=previous(graph, s, h, t))
                      for t, slots in engine.find(opponents, query)}
            reasons[h] = dict(role=item["role"], hypothesis=item["text"], refs=refs, trials=trials)
        products[s] = dict(pool=opponents, reasons=reasons, auxiliary=other,
                           conflicts=original["conflicts"], source_sha256=original["source_sha256"])
    return dict(scope=data["scope"], source=data["pin"], schema="reason-comparison-v1",
                review_status="candidate", confidence="claims_only", products=products)
