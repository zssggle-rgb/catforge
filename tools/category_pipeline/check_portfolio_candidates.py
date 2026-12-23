"""Verify candidate questions from the original panels, independently of JS and model answers."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import json

from check_operating_decisions import require
from check_operating_portfolio import index_cases, values
from check_operating_trends import column, measure, validate, verify_recent
from check_portfolio_input import audit_inputs
from check_portfolio_value import pinned


def _assessment(sku, xs, base, reported, weeks):
    if xs is None:
        return dict(sku=sku, kind="no-baseline", basis="unknown", alert=False, trend=None)
    result = measure(xs, base, reported, weeks)
    history = {v["endVsPrior"] for v in (result["market"], result["observed"])
               if v and v["endVsPrior"] is not None}
    result["position"] = "conflict" if history else "unknown"
    if len(history) == 1:
        result["position"] = {-1: "below", 0: "level", 1: "above"}[history.pop()]
    views = [t for t in (result["market"], result["observed"]) if t and t["recent"]["direction"] is not None]
    directions = {v["recent"]["direction"] for v in views}
    change = result["market"]["recent"]
    basis = "fixed" if len(views) < 2 else "both"
    if change["direction"] is None:
        basis, kind = "unknown", "no-baseline"
    elif len(directions) > 1:
        basis, kind = "conflict", "check-scope"
    elif not change["direction"] or any(t["recent"]["sensitive"] for t in views):
        kind = "observe"
    elif change["direction"] < 0:
        kind = "pressure"
    else:
        kind = "recovery" if result["position"] == "below" else "growth"
    for name in ("market", "observed"):
        if result[name]:
            result[name] = {k: result[name][k] for k in ("prior", "endVsPrior", "recent")}
    del result["disagreement"]
    result["totals"] = [sum(xs[4:6]), sum(xs[6:])]
    return dict(sku=sku, kind=kind, basis=basis, alert=change["lastStep"] == -1, trend=result)


def _product(book, copies):
    # Reconstruct (reason, quote, driver) triples from raw paths. An extra link
    # on a quote is not sufficient unless the standard belongs to that use.
    links, used, reasons = [], set(), []
    quotes = {q["id"] for q in book["quotes"]}
    for reason in (book["profile"] or {}).get("reasons", []):
        refs, text = reason["refs"], reason["benefit"]
        if not (isinstance(text, str) and text.strip() not in ("", "-") and refs and set(refs) <= quotes):
            continue
        key = reason["id"]
        reasons.append({k: reason[k] for k in ("id", "role", "benefit", "refs")})
        used.update(refs)
        receipts = []
        for product, _ in copies:
            claims = {c["evidence_id"]: c for c in product["sources"] if c["kind"] == "claim"}
            receipts.append({(ref, axis) for u in product["purchase"]["reasons"][key]["uses"]
                             for ref in u["evidence"] for link in claims[ref]["links"]
                             if link["standard"] == u["standard"] and key in link["reasons"]
                             for axis in link.get("axes") or []
                             if isinstance(axis, str) and axis.strip() not in ("", "-")})
        for ref, axis in sorted(set.intersection(*receipts)):
            names = {axes.get(axis) for _, axes in copies}
            links.append(dict(id=axis, reason=key, ref=ref, name=names.pop() if len(names) == 1 else None))
    return dict(sku=book["sku"], model=book["model"], parameters=book["parameters"], reasons=reasons,
                quotes=[q for q in book["quotes"] if q["id"] in used], links=links)


def _prices(series):
    qty, amount = values(series, "units"), values(series, "revenue")
    periods = [(i,) for i in range(4, 8)] + [(4, 5), (6, 7)]
    result = []
    for period in periods:
        units = sum(qty[i] for i in period)
        result.append(sum(amount[i] for i in period) / units if units else None)
    return result


def _displayed(gaps, record):
    # Check each raw difference to half a cent before using the displayed
    # amounts for ties. Binary and decimal division can straddle a half cent.
    if not record:
        return gaps
    actual = record["gaps"] + record["pooledGaps"]
    validate(actual, gaps, "价差复算")
    amounts = [Decimal(str(v)) if v is not None else None for v in actual]
    require(all(v is None or v == v.quantize(Decimal(".01")) for v in amounts), "价差精度不符")
    return amounts


def _neighbors(pairs, name):
    levels = defaultdict(list)
    for p in pairs:
        gap = p[name][-1]
        if gap is not None and p["source"] != "peer":
            levels[gap].append(p["other"])
    lower = min((k for k in levels if k > 0), default=None)
    higher = max((k for k in levels if k < 0), default=None)
    return dict(lower=levels[lower], higher=levels[higher], equal=levels[0])


def _comparisons(row, cases, issues, axes, field, assess, base, records):
    selected = {(c["owner"], c["other"]) for c in row["comparisons"]}
    displayed = {(c["owner"], c["other"]): c for c in records}
    members = row["facts"]["common"]["members"]
    weeks = row["facts"]["scope"]["weeks"]
    pairs = []
    for owner in members:
        pressure = issues[owner]["kind"] == "pressure"
        targets = {other: "sibling" if owner in cases else "within-roster" for other in members if other != owner}
        _, panel, products = cases.get(owner, cases[min(cases)])
        if owner in cases:
            targets.update({key: "peer" for key in sorted(panel["included"]) if products[key]["role"] == "peer"})
        series = panel["series"]
        a = _prices(series[owner])
        by_role, by_axis = defaultdict(list), defaultdict(list)
        start = len(pairs)
        for other, source in targets.items():
            chosen = (owner, other) in selected
            if not (chosen or pressure):
                continue
            b = _prices(series[other])
            gaps = [x-y if x is not None and y is not None else None for x, y in zip(a, b)]
            gaps = _displayed(gaps, displayed.get((owner, other)))
            status = assess(other, panel) if source == "peer" else issues[other]
            roles = []
            if pressure:
                if source == "peer" and status["kind"] in ("growth", "recovery"):
                    roles.append("external-gain")
                if source != "peer" and any(gaps[i] is not None and gaps[i] > 0 for i in (3, 5)):
                    roles.append("lower-priced-sibling")
                if status["kind"] == "pressure":
                    roles.append("also-under-pressure")
            shared = sorted(axes[owner] & axes[other])
            if shared:
                roles.append("shared-value")
            if not (chosen or roles or source != "peer"):
                continue
            for role in roles:
                by_role[role].append(other)
            for axis in shared:
                by_axis[axis].append(other)
            xs = list(map(sum, zip(values(series[owner], field), values(series[other], field))))
            joint = verify_recent(xs[4:], base[4:], weeks[4:])
            pairs.append(dict(owner=owner, other=other, source=source, roles=roles, shared=shared, joint=joint,
                              gaps=gaps[:4], pooledGaps=gaps[4:], otherTrend=status if source == "peer" else None))
        if pressure:
            local = pairs[start:]
            issues[owner]["questions"] = dict(
                externalGains=by_role["external-gain"], lowerPricedSiblings=by_role["lower-priced-sibling"],
                lastPrices=_neighbors(local, "gaps"), latePrices=_neighbors(local, "pooledGaps"),
                alsoUnderPressure=by_role["also-under-pressure"],
                checkClaims=[dict(id=k, others=v) for k, v in sorted(by_axis.items())])
    return pairs


def audit_candidates(inputs, agenda, rows, goal="销量及市场份额"):
    """Require a bijection to verified scopes, even after re-signing an edited result."""
    require(inputs and len(agenda) == len(rows), "候选批次不完整")
    audit_inputs(inputs, agenda, goal)
    scopes = index_cases(inputs, goal)
    names = {id(p): d["decision_inputs"].get("axes") or {} for d in inputs for p in d["decision_inputs"]["panels"]}
    field = "revenue" if goal == "销额" else "units"
    pending = {r["key"]: r for r in agenda}
    counts, sources = Counter(), Counter()
    for actual in rows:
        row = pending.pop(actual["input"], None)
        require(row is not None, "重复或未知候选版本")
        facts = row["facts"]
        scope, cases = facts["scope"], scopes[facts["key"]]
        panel = cases[min(cases)][1]
        base = values(panel["totals"], field)
        reported = column(panel["reported"], field) if panel.get("reported") else None

        def assess(sku, source):
            comparable = source["comparable"] >= 2 and sku in source["included"]
            xs = values(source["series"][sku], field) if comparable else None
            return _assessment(sku, xs, base, reported, scope["weeks"])

        issues = {sku: assess(sku, panel) for sku in scope["roster"]}
        totals = [values(panel["series"][s], field) for s in facts["common"]["members"]]
        combined = list(map(sum, zip(*totals))) if totals else None
        aggregate = _assessment(None, combined, base, reported, scope["weeks"])["trend"]
        products = [_product(b, [(ps[b["sku"]], names[id(p)]) for _, p, ps in cases.values() if b["sku"] in ps])
                    for b in row["materials"]]
        axes = {p["sku"]: {x["id"] for x in p["links"]} for p in products}
        pairs = _comparisons(row, cases, issues, axes, field, assess, base, actual["comparisons"])
        validate(actual, dict(method="portfolio-candidates-v1", input=row["key"], scope=scope,
                              confidence="conditional", review_status="internal",
                              entries=[dict(sku=s, evidence=cases[s][1]["evidence_sha256"]) for s in sorted(cases)],
                              issues=list(issues.values()), aggregate=aggregate, comparisons=pairs, products=products),
                 row["key"][:8])
        counts.update(x["kind"] for x in issues.values())
        sources.update(p["source"] for p in pairs)
    return dict(inputs=len(inputs), scopes=len(rows), issues=counts, comparisons=sources)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "agenda", "candidates"):
        parser.add_argument("--"+name, nargs=2, required=True, metavar=("FILE", "SHA256"))
    parser.add_argument("--goal", default="销量及市场份额")
    args = parser.parse_args()
    inputs = [r["data"] for r in pinned(*args.inputs)]
    print(json.dumps(audit_candidates(inputs, pinned(*args.agenda), pinned(*args.candidates), args.goal)))


if __name__ == "__main__":
    main()
