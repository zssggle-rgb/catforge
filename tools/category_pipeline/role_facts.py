"""Scope market competition without turning claims or missing evidence into verdicts."""
from collections import defaultdict
from typing import TypedDict

from field_markets import totals
from intake import require
from reason_comparison import evidence


class Direction(TypedDict):
    source: str
    target: str
    reason: str
    business: str


class Factor(TypedDict):
    direct: dict
    coverage: dict
    promoted: dict
    brands: list
    promoted_brands: list
    pairs: list
    sensitivity: dict


class FactGraph(TypedDict):
    schema: str
    scope: dict
    source: dict
    review_status: str
    confidence: str
    markets: dict
    products: dict
    index: dict
    topics: dict
    drivers: dict
    unplaced: list


def _brands(data, keys):
    # Keep the same display identity as the profile, role index and core-role analysis.
    products = data["graph"]["products"]
    return sorted({products[s]["identity"]["brand"] for s in keys} - {None, ""})


def _pairs(data, keys):
    result = set()
    for s in keys:
        for row in data["main"][s]:
            t = row["sku"]
            if t in keys and len(_brands(data, (s, t))) == 2:
                result.add(tuple(sorted((s, t))))
    return [list(pair) for pair in sorted(result)]


def _sensitivity(data, promoted, pairs):
    """Fixed peer list. Never replace a removed opponent or infer an absent role."""
    if not pairs:
        return dict(top=None, without_top=None, without_brand={})
    volume = {s: data["members"][s]["recent"]["units"] for s in promoted}
    top = min(volume, key=lambda s: (-volume[s], s)) if None not in volume.values() else None
    return dict(top=top, without_top=sum(top not in p for p in pairs) if top else None,
                without_brand={b: sum(b not in _brands(data, p) for p in pairs) for b in _brands(data, promoted)})


def _factor(data, direct, lead):
    products = data["graph"]["products"]
    promoted = {}
    for s in sorted(lead & direct.keys()):
        reasons = [h for h in direct[s]["reasons"] if products[s]["reasons"][h]["role"] == "核心"]
        if reasons:
            promoted[s] = sorted(reasons)
    pairs = []
    links = _pairs(data, promoted)
    for pair in links:
        directions = []
        for s, t in (pair, pair[::-1]):
            source = data["reviews"][s]
            if t not in source["pool"] or source["pool"][t]["rank"] is None:
                continue
            for h in promoted[s]:
                trial = source["reasons"][h]["trials"][t]
                directions.append(Direction(source=s, target=t, reason=h, business=trial["business"]))
        require(directions, "主榜与购买理由的对手不一致")
        pairs.append(dict(skus=pair, directions=directions))
    return Factor(direct=direct, coverage=totals(direct, data["members"]), promoted=promoted,
                  brands=_brands(data, direct), promoted_brands=_brands(data, promoted), pairs=pairs,
                  sensitivity=_sensitivity(data, promoted, links))


def _market(data, segment):
    source = data["purposes"]["segments"][segment]
    products = data["graph"]["products"]
    cohort = set(source["total"]["skus"])
    known = cohort & products.keys()
    members = data["members"]
    config = defaultdict(lambda: defaultdict(list))
    for s in sorted(known):
        for k, item in products[s]["parameters"].items():
            raw = item["raw"]
            if raw is not None and str(raw).strip() not in ("", "-"):
                config[k][str(raw)].append(s)
    fields = {}
    for q in sorted(data["topics"]):
        linked = {s: products[s]["fields"][q] for s in sorted(known) if q in products[s]["fields"]}
        active = {s for s, row in linked.items() if row["active"]}
        lead = {s for s in active if linked[s]["level"] == "lead"}
        paths = defaultdict(dict)
        for s in sorted(active):
            for code, path in linked[s]["paths"].items():
                if path["basis"] == "standard":
                    paths[code][s] = path
        fields[q] = dict(active=totals(active, members), lead=totals(lead, members),
                         lead_brands=_brands(data, lead), pairs=_pairs(data, lead),
                         review=sorted(linked.keys() - active), unlinked=sorted(known - linked.keys()),
                         drivers={k: _factor(data, v, lead) for k, v in paths.items()})
    return dict(name=source["name"], total=totals(cohort, members), profiled=totals(known, members),
                brands=_brands(data, known), market_only=sorted(cohort - known),
                parameters={k: dict(v) for k, v in config.items()}, fields=fields)


def _product(data, s):
    product = data["reviews"][s]
    nodes = data["graph"]["products"]
    active = {q for q, field in nodes[s]["fields"].items() if field["active"]}
    contrasts = {}
    for t, link in sorted(product["pool"].items()):
        comparisons = {}
        for h, reason in sorted(product["reasons"].items()):
            trial = reason["trials"][t]
            vote = trial.get("review", {})
            state = trial["business"]
            comparisons[h] = dict(state=state, prior=trial["prior"],
                                  quote=vote.get("excerpt") if state in ("保留", "收窄") else None,
                                  refs=vote.get("right", []), check=vote.get("check"),
                                  leads=trial["challenge"], slots=trial["slots"],
                                  echoes=sorted({r for _, r, _ in trial.get("echoes", [])}))
        other = {q for q, field in nodes[t]["fields"].items() if field["active"]}
        contrasts[t] = dict(relation=link, reasons=comparisons, shared=sorted(active & other),
                            target_only=sorted(other - active),
                            counter=product["counterexamples"].get(t, []))
    return dict(segment=data["members"][s]["segment"], comparisons=contrasts)


def _context(node, passages):
    """A neighbouring standard in the same original item is a lookup lead only."""
    by_slot = defaultdict(lambda: defaultdict(set))
    for key, question in node["questions"].items():
        for ref in question["refs"]:
            if ref in passages:
                by_slot[passages[ref]["slot"]][ref].add(key)
    result = {}
    for q, field in node["fields"].items():
        if not field["active"]:
            continue
        direct = {r for h in field["active"] for r in node["reasons"][h]["refs"] if r in passages}
        slots = {passages[r]["slot"] for r in direct}
        local = {r: sorted(ids) for slot in sorted(slots)
                 for r, ids in by_slot[slot].items() if r not in direct}
        result[q] = dict(reason_refs=sorted(direct), standard_leads=local)
    return result


def generate(data, skus) -> FactGraph:
    from evidence_scope import local_conflicts
    selected = sorted(skus)
    products = data["graph"]["products"]
    require(selected and len(set(selected)) == len(selected) and set(selected) <= products.keys(),
            "机型为空、越界或重复")
    segments = {data["members"][s]["segment"] for s in selected} - {None}
    if set(selected) == products.keys():
        segments.update(data["purposes"]["segments"])
    markets = {k: _market(data, k) for k in sorted(segments)}
    focus = {s: _product(data, s) for s in selected}
    needed = set(selected)
    for row in focus.values():
        needed.update(row["comparisons"])
    for row in markets.values():
        needed.update(row["profiled"]["skus"])
    quotes = evidence(data)
    index = {}
    for s in sorted(needed):
        node = products[s]
        index[s] = dict(identity=node["identity"], source_sha256=node["source_sha256"],
                        market=data["members"][s], parameters=node["parameters"],
                        conflicts=node["conflicts"] + local_conflicts(data.get("docs", {}).get(s, {})),
                        fields=node["fields"], benefits=data["graph"]["benefits"]["products"][s]["fields"],
                        reasons=node["reasons"], standards=node["questions"], passages=quotes[s],
                        context=_context(node, quotes[s]))
    return FactGraph(schema="role-facts-v1", scope=data["scope"], source=data["pins"],
                     review_status="candidate", confidence="supply_evidence_only",
                     markets=markets, products=focus, index=index, topics=data["topics"],
                     drivers={k: v["name"] for k, v in data["graph"]["drivers"].items()},
                     unplaced=[s for s in selected if not focus[s]["segment"]])
