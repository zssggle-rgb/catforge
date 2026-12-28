"""Project purchase purposes onto comparable, non-additive cohorts."""
from collections import defaultdict
from decimal import Decimal
from itertools import combinations

import field_config
from field_purposes import catalogue, classify, trace
from intake import require
import purpose_use
from run import fingerprint


def totals(keys, members):
    rows = [members[s]["recent"] for s in sorted(keys)]
    units = sum(r["units"] for r in rows) if all(r["units"] is not None for r in rows) else None
    sales = sum((Decimal(r["amount"]) for r in rows), Decimal(0)) if all(
        r["amount"] is not None for r in rows) else None
    return dict(skus=sorted(keys), units=units, amount=str(sales) if sales is not None else None,
                price=str(round(sales / units, 2)) if units and sales is not None else None)


def intersections(fields, products, members):
    pairs = []
    for left, right in combinations(sorted(fields), 2):
        a, b = [set(fields[k]["lead"]["skus"]) for k in (left, right)]
        shared = a & b
        if not shared:
            continue
        distinct = []
        for sku in sorted(shared):
            x, y = [[set(h["refs"]) for h in products[sku]["links"][k]["evidence"]
                     if h["role"] == "核心" and not h["recovered"]] for k in (left, right)]
            if any(first.isdisjoint(second) for first in x for second in y):
                distinct.append(sku)
        pairs.append(dict(purposes=[left, right], overlap=totals(shared, members), separate=distinct,
                          narrows_both=shared < a and shared < b))
    return pairs


def project(data, topics, votes):
    docs, markets = data["docs"], data["markets"]
    members = markets["members"]
    fixes = data["audit"].get("recoveries", {})
    limits = purpose_use.restrictions(data)
    products = {s: trace(s, doc, data["comparison"]["products"][s], topics, votes, fixes.get(s, {}), limits.get(s))
                for s, doc in sorted(docs.items())}
    for sku, product in products.items():
        params = data["comparison"]["products"][sku]["parameters"]
        blocked = field_config.incompatible(data["scope"]["category_code"], params, topics)
        if blocked and data["audit"].get("cooling_only_contract") == 1:
            product["incompatible"] = blocked
            for key in blocked:
                product["links"].pop(key, None)
    field_config.attach(data, products, topics)
    full = docs.keys() == data["values"]["sources"].keys()
    by_market = defaultdict(set)
    for s, m in members.items():
        if (full or s in products) and m["segment"]:
            by_market[m["segment"]].add(s)
    segments = {}
    for segment, cohort in sorted(by_market.items()):
        known = cohort & docs.keys()
        fields = {}
        for key in sorted(topics):
            linked = {s: products[s]["links"][key] for s in known if key in products[s]["links"]}
            if not linked:
                continue
            leads = {s for s, row in linked.items() if row["level"] == "lead"}
            options = {s for s, row in linked.items() if row["level"] != "review"}
            brands = {docs[s]["identity"]["brand"] for s in leads} - {None, ""}
            status = ("review" if not leads else "single_brand" if len(brands) < 2 else
                      "common" if leads == known else "competitive_candidate")
            fields[key] = dict(status=status, brands=sorted(brands), lead=totals(leads, members),
                               extended=totals(options, members), review=sorted(linked.keys() - options),
                               configuration=totals({s for s, x in linked.items() if x["config"]}, members))
        segments[segment] = dict(name=markets["segments"][segment]["name"], total=totals(cohort, members),
                                 market_only=sorted(cohort - known), fields=fields,
                                 intersections=intersections(fields, products, members))
    return dict(schema="category-purpose-fields-v2", scope=data["scope"], review_status="candidate",
                confidence="厂家材料推演，未匹配为未知，配置只作线索。覆盖量不可相加或归因。",
                source=data["pin"], topics=topics, products=products, segments=segments,
                unplaced=sorted(s for s in docs if not members[s]["segment"]))


def generate(data, ask, workers):
    seed = data.get("accepted", {})
    docs, comp = data["docs"], data["comparison"]
    require(data["scope"] == comp["scope"] == data["values"]["scope"] == data["markets"]["scope"],
            "跨品类或版本")
    decisions = list(seed.get("config_decisions", []))
    topics = seed.get("topics") or catalogue(docs, comp["products"], data["values"], ask,
                                            data.get("category_vocabulary", ()), decisions)
    votes = classify(docs, topics, seed.get("votes", {}), ask, workers)
    data["audit"] = dict(topics=topics, votes=votes, fingerprint=fingerprint(votes),
                         recoveries=dict(seed.get("recoveries", {})))
    field_config.enable(data)
    if field_config.rules(data):
        data["audit"]["config_decisions"] = decisions
    purpose_use.attach(data, ask, workers)
    return project(data, topics, votes)


def recover(data, review, ask=None, workers=1):
    """Only fill a missing primary attribution with a scoped, verbatim reviewer reference."""
    audit = data["audit"]
    for row in review:
        source = data["docs"][row["sku"]]["groups"]["reasons"]["value"]["whole"][row["reason"]]
        if (not row["assigned"] and row["suggested"] and row["ref"]
                and not audit["votes"][source["text"]]
                and row["reason"] not in audit["recoveries"].get(row["sku"], {})):
            audit["recoveries"].setdefault(row["sku"], {})[row["reason"]] = dict(
                topic=row["suggested"], ref=row["ref"], quote=row["quote"])
    purpose_use.attach(data, ask, workers)
    return project(data, audit["topics"], audit["votes"])
