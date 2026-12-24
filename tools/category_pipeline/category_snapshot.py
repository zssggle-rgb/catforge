"""Factory-only candidate index. Pointers are resolved inside a single immutable edition."""
from collections import Counter
from typing import TypedDict

from snapshot_sources import Asset, Sources


class Product(TypedDict):
    source: str
    profile_state: str
    limits: list[str]
    market: str | None
    topics: list[str]
    incoming: list[str]
    outgoing: list[str]
    reasons: dict
    comparisons: dict
    cautions: dict


class Snapshot(TypedDict):
    schema: str
    edition: str
    scope: dict
    review_status: str
    confidence: str
    assets: dict[str, Asset]
    periods: dict
    coverage: dict
    products: dict[str, Product]
    supply_reviews: dict


def _product(node, opponents, incoming, state, limits):
    # Keep every reason searchable, including the ones outside the executive comparison.
    reasons = {}
    for h, item in node["reasons"].items():
        factors = {c for r in item["standards"] for c in node["standards"][r]["codes"]}
        reasons[h] = dict(role=item["role"], factors=sorted(factors), refs=sorted(item["refs"]))
    comparisons = {}
    for t, pair in opponents.items():
        comparisons[t] = {h: dict(basis=x["basis"], refs=sorted(x["refs"]))
                          for h, x in pair["readings"].items()}
    return Product(source=node["source_sha256"], profile_state=state, limits=limits, market=node["market"]["segment"],
                   topics=sorted(k for k, x in node["fields"].items() if x["active"]),
                   incoming=sorted(incoming), outgoing=sorted(opponents, key=lambda t: opponents[t]["relation"]["rank"]),
                   reasons=reasons, comparisons=comparisons,
                   cautions=dict(conflicts=len(node["conflicts"]), held=len(node["held_links"]),
                                 unassigned=node["unassigned"]))


def build(data: Sources, keys: list[str]) -> Snapshot:
    basis = data.basis
    profiles = basis["profiles"]
    # A pilot selects anchors only. Never shrink market denominators or the inverse index.
    incoming = {s: [] for s in profiles}
    for s, rows in basis["comparisons"].items():
        for target in rows:
            incoming[target].append(s)
    rows = {s: _product(profiles[s], basis["comparisons"][s], incoming[s],
                        data.intake["accepted"][s]["state"], data.limits[s])
            for s in sorted(keys)}
    reviews = {tag: {k: v["decision"] for k, v in g["checks"].items()}
               for tag, g in data.supply["groups"].items() if rows.keys() & g["items"].keys()}
    coverage = dict(roster=len(data.roster), profiles=len(profiles), excluded=data.intake["excluded"],
                    states=dict(Counter(v["state"] for v in data.intake["accepted"].values())),
                    market_only=sorted(data.roster.keys() - profiles.keys()),
                    markets=len(data.facts["markets"]), topics=len(basis["topics"]),
                    drivers=len(basis["catalogue"]), weekly_rows=data.weekly_rows)
    periods = data.markets["periods"]
    # Do not inherit a default quote date from the turnover window.
    return Snapshot(schema="category-snapshot-v1", edition=data.edition(), scope=data.scope,
                    review_status="candidate", confidence="evidence_only", assets=data.assets,
                    periods=dict(weeks=periods["history"], recent=periods["recent"], channels=periods["channels"],
                                 daily_quotes=None, voc=None), coverage=coverage, products=rows, supply_reviews=reviews)
