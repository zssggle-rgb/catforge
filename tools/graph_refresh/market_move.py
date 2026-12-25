"""Build a review-only overlay. No graph writer, release pointer or approval path."""
from __future__ import annotations

import argparse
from collections import defaultdict
from decimal import Decimal
from pathlib import Path
from typing import TypedDict

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.bands import band_label
from tools.metric_graph.sources import _key, eligible_peer, require
from tools.value_battlefields.markets import compatible, positive

from .move_fields import decisions
from .move_source import Snapshot, freeze
from .sources import read


class Overlay(TypedDict):
    schema: str
    source: dict
    input: str
    review_status: str
    confidence: str
    replacements: dict[str, dict]
    before: list[dict]
    after: list[dict]
    withdraw: list[dict]
    recheck: list[dict]
    comparisons: list[dict]
    profile_checks: dict[str, dict]


def _totals(data, changes, affected):
    groups = defaultdict(set)
    for market in affected:
        groups[market, "market", market] = set()
    for sku, p in data["products"].items():
        market = changes[sku]["market"] if sku in changes else p["market"]
        if market not in affected:
            continue
        groups[market, "market", market].add(sku)
        fields = changes[sku]["members"] if sku in changes else p["fields"]
        for name in fields:
            groups[market, "field", name].add(sku)
    result = []
    for channel in data["basis"]["channels"]:
        sales = {r["model_code"]: r for r in data["sales"] if r["channel"] == channel}
        scoped = groups.copy()
        for m in affected:
            for s in groups[m, "market", m] & sales.keys():
                r = sales[s]
                price = positive(r["average_price_cny"])
                scoped[m, "band", band_label(data["basis"], m, channel, price)].add(s)
        for (m, kind, name), ids in sorted(scoped.items()):
            observed = sorted(sales.keys() & ids)
            def total(key):
                return str(sum(Decimal(sales[s][key]) for s in observed)) if observed else None
            result.append(dict(market=m, kind=kind, name=name, channel=channel, skus=sorted(ids),
                               observed=observed, units=total("quantity_units"), amount=total("amount_cny")))
    return result


def _offers(data, changes):
    rules, products = data["rules"], data["products"]
    offers = defaultdict(dict)
    for r in data["sales"]:
        sku, channel = r["model_code"], r["channel"]
        require(channel in data["basis"]["channels"] and r["period_label"] == data["source"]["period"]
                and sku in products, "Foreign transaction")
        p = products[sku]
        market = changes.get(sku, p)["market"]
        price = positive(r["average_price_cny"])
        if not price or market not in data["basis"]["cuts"]:
            continue
        attrs = data["moves"].get(sku, p)["profile"]["attributes"]
        broad = any(attrs.get(k) in rules["broad_values"] for k in rules["spec_fields"])
        offers[market, channel][sku] = (price, positive(attrs.get(rules["capacity_field"])), _key(p["brand"]), broad)
    return offers


def _pool(data, changes, retired):
    products, rules = data["products"], data["rules"]
    groups = [set(map(_key, g)) for g in data["groups"]]
    for (market, channel), offers in sorted(_offers(data, changes).items()):
        # Price compatibility is symmetric. Pool eligibility and old lists are directional.
        incoming = {e["anchor"] for e in retired if e["channel"] in (channel, None)}
        for a, left in sorted(offers.items()):
            ranked = []
            for b, right in offers.items():
                if a == b or not eligible_peer(products[b]) or any({left[2], right[2]} <= g for g in groups):
                    continue
                match = compatible(left[:3], right[:3], data["basis"]["cuts"][market], rules,
                                   left[3] or right[3])
                if not match:
                    continue
                sides = [changes.get(s, products[s]) for s in (a, b)]
                shared, cited = {}, []
                for name in sorted(sides[0]["fields"].keys() & sides[1]["fields"].keys()):
                    pair = [[x["evidence_id"] for x in side["fields"][name]["paths"]
                             if not x.get("optional")] for side in sides]
                    if all(pair) and all(name in changes[s]["members"] for s in (a, b) if s in changes):
                        shared[name] = pair
                        if all(s in changes or any(x["citations"] for x in side["fields"][name]["paths"])
                               for s, side in zip((a, b), sides)):
                            cited.append(name)
                ranked.append(dict(peer=b, shared=shared, match=match, price=right[0],
                                   current_quotes=cited, basis="common_questions" if shared else "price_only"))
            if a not in incoming and a not in changes and not any(r["peer"] in changes for r in ranked):
                continue
            # Only an order to inspect, never a claim of superiority or an approved competitor.
            ranked.sort(key=lambda r: (-len(r["shared"]), abs(r["price"] - left[0]), r["peer"]))
            yield dict(anchor=a, channel=channel, market=market, price=left[0], ranked=ranked)


def _missing_memberships(data, changes, lists):
    """Read through missing memberships in the affected lists. Never change the peer's graph."""
    products = data["products"]
    participants = {s for l in lists for r in l["ranked"] for s in (l["anchor"], r["peer"])}
    checks = {}
    for s in sorted(participants - changes.keys()):
        p = products[s]
        if not p["fields"] and p["items"]:
            fields = decisions(p, dict(p, conflicts=[]), data["rules"])
            checks[s] = {k: v for k, v in fields.items() if v["status"] == "supported"}

    def topics(s):
        if s in checks:
            return checks[s].keys()
        if s in changes:
            return set(changes[s]["members"])
        return {k for k, v in products[s]["fields"].items() if v["paths"]}

    for group in lists:
        a = group["anchor"]
        for row in group["ranked"]:
            b = row["peer"]
            if a in checks or b in checks:
                leads = sorted(topics(a) & topics(b))
                if leads:
                    row.update(basis="profile_review", leads=leads)
    return checks


def build(data: Snapshot) -> Overlay:
    changes, affected = {}, set()
    for sku, move in sorted(data["moves"].items()):
        p = data["products"][sku]
        require(move["market"] in data["basis"]["cuts"] and p["market"] in data["basis"]["cuts"],
                "Missing frozen band policy")
        affected.update((move["market"], p["market"]))
        fields = decisions(p, move, data["rules"])
        changes[sku] = dict(previous=p["market"], market=move["market"], profile=move["profile"],
                            old_fields=sorted(p["fields"]), fields=fields, conflicts=move["conflicts"],
                            field_review=move["impact"]["field_review"], evidence_id=move["impact"]["evidence_id"],
                            members=sorted(k for k, v in fields.items() if v["status"] == "supported"),
                            role="pending")
    old = [r for r in data["relations"] if r["anchor"] in changes or r["peer"] in changes]
    withdraw = [e for e in old if e["route"] in ("同市场选购", "同预算选购")
                and data["products"][e["anchor"]]["market"] == data["products"][e["peer"]]["market"]
                and changes.get(e["anchor"], data["products"][e["anchor"]])["market"] !=
                changes.get(e["peer"], data["products"][e["peer"]])["market"]]
    lists = list(_pool(data, changes, old))
    checks = _missing_memberships(data, changes, lists)
    return Overlay(schema="market-move/v1", source=data["source"], input=hash_of(data),
                   review_status="pending", confidence="qualitative_only", replacements=changes,
                   before=_totals(data, {}, affected), after=_totals(data, changes, affected),
                   withdraw=withdraw, recheck=[r for r in old if r not in withdraw],
                   comparisons=lists, profile_checks=checks)


def main():
    from .move_check import verify
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    src = actions.add_parser("freeze")
    for name in ("site", "batch", "plan", "policy", "image_rules"):
        src.add_argument(name, type=Path)
    src.add_argument("--images", nargs=3, type=Path, metavar=("INPUT", "OCR", "REPORT"))
    actions.add_parser("build").add_argument("input", type=Path)
    check = actions.add_parser("check")
    check.add_argument("input", type=Path)
    check.add_argument("result", type=Path)
    args = parser.parse_args()
    if args.action == "freeze":
        out = freeze(args.site, args.batch, read(args.plan), read(args.policy),
                     read(args.image_rules), tuple(map(read, args.images or [])))
    elif args.action == "build":
        out = build(read(args.input))
    else:
        out = verify(read(args.input), read(args.result))
    print(canonical(out))


if __name__ == "__main__":
    main()
