"""Supply-side base and competitive focus, scoped to a market, arena or peer pair."""
from collections import Counter
from typing import TypedDict

import peer_tracking
from intake import require


class Base(TypedDict):
    support: list
    other: list
    unknown: list
    sku_bounds: list
    unit_bounds: list
    brands: list
    status: str


class Focus(TypedDict):
    promoted: list
    units: int | None
    brands: list
    original: list
    retained: list
    entrants: list
    min_after_brand: int | None
    competition: str
    market: dict
    arena: dict


class RoleGraph(TypedDict):
    schema: str
    scope: dict
    source: dict
    confidence: str
    review_status: str
    products: dict
    markets: dict


def rerank(data, nodes, topic):
    """Hold supply and transaction history fixed. Never mutate the sealed links."""
    def omit(d):
        return {k: v for k, v in d.items() if k != topic}

    rows = {s: dict(n, lead=omit(n["lead"]), options=[q for q in n["options"] if q != topic])
            for s, n in nodes.items()}
    purposes = data["purposes"]
    docs = {s: dict(p, links=omit(p["links"])) for s, p in purposes["products"].items()}
    return peer_tracking.generate(dict(data, purposes=dict(purposes, products=docs)), rows)


def _volume(index, keys):
    values = [index[s]["market"]["recent"]["units"] for s in keys]
    return sum(values) if None not in values else None


def _base(index, brands, universe, yes, other, units, grouping=False) -> Base:
    # Lower/upper numerators and the common denominator. Other is an explicit
    # different registration, never inferred from silence in promotional copy.
    unknown = universe - yes - other
    labels = sorted({brands[k] for k in yes if brands[k]})
    sku = [len(yes), len(universe - other), len(universe)]
    lo, excluded = _volume(index, yes), _volume(index, other)
    volume = [lo, units - excluded, units] if units and None not in (lo, excluded) else []
    if grouping:
        status = "segment_definition"
    elif not yes:
        status = "unresolved" if unknown else "no_match"
    elif len(labels) < 2:
        status = "limited_brands"
    elif not volume:
        status = "volume_unknown"
    elif all(v[0] * 10 >= v[2] * 9 for v in (sku, volume)):
        status = "base_candidate"
    elif all(v[1] * 10 >= v[2] * 9 for v in (sku, volume)):
        status = "uncertain"
    else:
        status = "mixed"
    return Base(support=sorted(yes), other=sorted(other), unknown=sorted(unknown),
                sku_bounds=sku, unit_bounds=volume, brands=labels, status=status)


def _pairs(leads, brands, rankings):
    return {tuple(sorted((s, t))) for s in leads for t in rankings[s]
            if t in leads and brands[s] and brands[t] and brands[s] != brands[t]}


def _remaining(edges, brands):
    if not edges:
        return None
    exposure = Counter(brands[s] for pair in edges for s in pair)
    return len(edges) - max(exposure.values())


def _test(brands, visible, size, leads, edges):
    base = Counter(brands[s] for s in visible if brands[s])

    def majority(names):
        selected = Counter(brands[k] for k in names)
        return sorted(b for b in base if selected[b] * 2 > base[b])

    def broad(names):
        return len(names) * 2 > size and len(majority(names)) * 2 > len(base)

    wide = broad(leads)
    candidate = wide and bool(_remaining(edges, brands))
    fragile = []
    if candidate:
        for k in sorted(leads):
            if not broad(leads - {k}) or not _remaining([p for p in edges if k not in p], brands):
                fragile.append(k)
    return dict(size=size, brands=len(base), majority=majority(leads), broad=wide,
                core_candidate=candidate, sensitive_to=fragile)


def _focus(index, brands, cohort, active, leads, original, masked) -> Focus:
    selected = sorted({brands[s] for s in leads if brands[s]})
    before, after = (_pairs(leads, brands, r) for r in (original, masked))
    retained = before & after
    minimum = _remaining(retained, brands)
    if minimum:
        signal = "cross_brand"
    elif retained:
        signal = "specific_peers"
    elif before:
        signal = "rank_dependent"
    elif len(selected) >= 2:
        signal = "no_matchup"
    else:
        signal = "limited_brands" if leads else "unresolved"
    return Focus(promoted=sorted(leads), units=_volume(index, leads), brands=selected,
                 original=list(map(list, sorted(before))), retained=list(map(list, sorted(retained))),
                 entrants=list(map(list, sorted(after - before))), min_after_brand=minimum, competition=signal,
                 market=_test(brands, cohort & index.keys(), len(cohort), leads, retained),
                 arena=_test(brands, active, len(active), leads, retained))


def _field(data, market, brands, q, masked):
    graph = data["facts"]
    index = graph["index"]
    field = market["fields"][q]
    cohort, units = set(market["total"]["skus"]), market["total"]["units"]
    active = set(field["active"]["skus"])

    def entry(support, lead):
        return dict(claim=_base(index, brands, cohort, support, set(), units),
                    focus=_focus(index, brands, cohort, active, set(lead), data["original"], masked))

    result = entry(active, field["lead"]["skus"])
    result["drivers"] = {k: entry(set(d["direct"]), d["promoted"]) for k, d in field["drivers"].items()}
    config = []
    for code, value in graph["topics"][q].get("signals", []):
        table = market["parameters"].get(code, {})
        disputed = {s for s in market["profiled"]["skus"]
                    if any(c["field"] == code for c in index[s]["conflicts"])}
        yes = set(table.get(str(value), [])) - disputed
        known = {s for group in table.values() for s in group} - disputed
        config.append(dict(code=code, value=str(value), disputed=sorted(disputed),
                           supply=_base(index, brands, cohort, yes, known - yes, units, code in data["grouping"])))
    result["config"] = config
    return result


def generate(data, skus, masks) -> RoleGraph:
    facts = data["facts"]
    index = facts["index"]
    require(skus and len(set(skus)) == len(skus) and set(skus) <= index.keys(), "无效机型")
    brands = {s: node["identity"]["brand"] for s, node in index.items()}
    products = {}
    for s in sorted(skus):
        segment = facts["products"][s]["segment"]
        active = {q: dict(level=f["level"], reasons=sorted(f["active"]),
                          direct=sorted(k for k, p in f["paths"].items() if p["basis"] == "standard"))
                  for q, f in index[s]["fields"].items() if f["active"]}
        products[s] = dict(segment=segment, main=data["original"][s], fields=active)
    segments = {p["segment"] for p in products.values()} - {None}
    if set(skus) == index.keys():
        segments.update(facts["markets"])
    markets = {}
    for k in sorted(segments):
        m = facts["markets"][k]
        fields = {q: _field(data, m, brands, q, masks[q]) for q in m["fields"]}
        markets[k] = dict(name=m["name"], total=m["total"], profiled=m["profiled"], fields=fields)
    return RoleGraph(schema="market-core-base-v1", scope=facts["scope"], source=data["pins"],
                     confidence="supply_only", review_status="candidate", products=products, markets=markets)
