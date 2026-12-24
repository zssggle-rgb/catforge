"""Reconcile a portfolio ledger with each original diagnosis, never a generated board."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from check_operating_decisions import require
from check_operating_trends import column, expected_channel, measure, validate, verify_recent
from check_purchase_study import records


METHOD = "operating-portfolio-v1"


def check_profile(product):
    sku = product["sku"]
    profile = product.get("purchase")
    if not profile:
        return None
    require(profile["sku"] == sku and profile["review_status"] == "internal", "画像归属不符")
    paths = defaultdict(set)
    for row in product["sources"]:
        if row["kind"] == "claim":
            for link in row["links"]:
                for code in link["reasons"]:
                    paths[link["standard"], code].add(row["evidence_id"])
    reasons = []
    for code, item in sorted(profile["reasons"].items()):
        refs = set()
        for use in item["uses"]:
            standard = use["standard"]
            links = set(use["evidence"])
            require(standard.startswith(sku+"/") and links and links <= paths[standard, code], "错用购买依据")
            refs.update(links)
        if refs:
            reasons.append(dict(sku=sku, id=code, role=item["role"], benefit=item["benefit"], refs=sorted(refs)))
    return dict(position=profile.get("position"), refs=sorted(profile.get("position_refs") or []), reasons=reasons)


def values(rows, field):
    points = column(rows, field)
    require(len(points) == 8 and all(v is not None and v.is_finite() and v >= 0 for v in points),
            "可比周值缺失或异常")
    return points


def verify_common(common, panel, products, roster, weeks, include_profiles=True):
    eligible = [s for s in roster if s in panel["included"] and panel["comparable"] >= 2]
    mode = "unknown" if not eligible else "single" if len(eligible) == 1 else "portfolio"
    metrics = {sku: {} for sku in eligible}
    aggregate, denominators = {}, {}
    reported = panel.get("reported")
    for field in ("units", "revenue"):
        base = values(panel["totals"], field)
        observed = column(reported, field) if reported else None
        denominators[field] = dict(market=base, reported=observed)
        if observed:
            require(len(observed) == 8 and all((v is None and not panel["comparable"]) or
                    (v is not None and v >= b) for v, b in zip(observed, base)), "已报市场错位")
        if not eligible:
            continue
        by_product = {s: values(panel["series"][s], field) for s in eligible}
        combined = list(map(sum, zip(*by_product.values(), strict=True)))
        require(all(n <= d for n, d in zip(combined, base)), "超出市场总量")

        def calculate(xs, internal=False):
            facts = measure(xs, base, observed, weeks)
            change = facts["market"]["recent"]
            delta = None if change["direction"] is None else change["late"] - change["early"]
            a, b = sum(xs[4:6]), sum(xs[6:])
            residual = change["equivalent"]
            period = dict(before=a, after=b, delta=b-a, marketEffect=None if residual is None else b-a-residual)
            mix = verify_recent(xs[-4:], combined[-4:], weeks[-4:]) if internal else None
            return dict(values=xs, period=period, points=delta, mix=mix, **facts)

        aggregate[field] = calculate(combined)
        for s, xs in by_product.items():
            metrics[s][field] = calculate(xs, len(eligible) > 1)
        if aggregate[field]["points"] is not None:
            net = sum(row[field]["points"] for row in metrics.values())
            require(abs(net - aggregate[field]["points"]) < Decimal("1e-10"), "未按同一市场汇总贡献")
    for row in [aggregate, *metrics.values()]:
        if row:
            row["prices"] = [a/u if u else None for a, u in
                             zip(row["revenue"]["values"], row["units"]["values"])]
    items = [dict(sku=s, model=products[s]["model"], metrics=metrics.get(s),
                  profile=check_profile(products[s]) if include_profiles else None) for s in roster]
    validate(common, dict(mode=mode, members=eligible, marketSize=panel["members"],
                          comparable=panel["comparable"], denominators=denominators,
                          counts=[r["observed_skus"] if r else None for r in reported] if reported else None,
                          aggregate=aggregate or None, products=items), "共同事实")


def verify_entry(entry, panel, products, sku, weeks, field):
    roles = {s: p["role"] for s, p in products.items()}
    # Reconstruct directional changes separately. A partner's evidence is not interchangeable.
    expected = expected_channel(panel, dict(weeks=weeks, sku=sku), roles, field)
    comparisons = []
    for row in expected["pairs"]:
        other = row["sku"]
        result = expected["products"][other]["result"]
        joint = row["joint"]
        comparisons.append(dict(sku=other, model=products[other]["model"], rank=products[other].get("rank"),
                                role=roles[other], signal=row["signal"], gap=row["gap"],
                                other=result["market"]["recent"] if result else None,
                                joint=joint["market"]["recent"] if joint else None,
                                mix=row["mix"]["recent"] if joint else None))
    validate(entry, dict(sku=sku, comparable=expected["products"][sku]["result"] is not None,
                         evidence=panel["evidence_sha256"], comparisons=comparisons), "本品方向")


def index_cases(inputs, goal):
    """Index the original panels by verified scope and authorised entry."""
    expected = defaultdict(dict)
    for data in inputs:
        origin = data["scope"]
        own, raw = data["own"]["identity"], data["decision_inputs"]
        sku, brand = own["sku"], own.get("brand")
        if not brand or not brand.strip() or brand.strip() == "-":
            brand = None
        products = {p["sku"]: p for p in raw["products"]}
        require(len(products) == len(raw["products"]) and products[sku]["role"] == "subject" and
                all(p["role"] in ("sibling", "peer") for s, p in products.items() if s != sku), "本品范围错误")
        roster = sorted(s for s, p in products.items() if p["role"] != "peer")
        weeks = raw["weeks"]
        require(len(set(weeks)) == len(weeks) == 8 and weeks == data["weekly_edition"]["weeks"][-8:] and
                (brand or roster == [sku]), "期间或品牌范围异常")
        require(raw["panels"] and len({p["channel"] for p in raw["panels"]}) == len(raw["panels"]), "渠道重复或缺失")
        for p in raw["panels"]:
            require(0 <= p["comparable"] <= p["members"] and len(set(p["included"])) == len(p["included"])
                    <= p["comparable"] and set(p["included"]) <= products.keys(), "固定组范围异常")
            scope = {k: origin[k] for k in ("instance", "source_id", "project_id", "category_code",
                                           "snapshot", "fact_manifest_hash")}
            scope.update(version=data["version"], edition=raw["edition"], weekly=data["weekly_edition"]["version"],
                         goal=goal, segment=raw["market"], brand=brand, weeks=weeks, roster=roster,
                         channel=p["channel"], cohort=p["cohort"])
            encoded = json.dumps([METHOD, *scope.values()], ensure_ascii=False, separators=(",", ":"))
            key = sha256(encoded.encode()).hexdigest()
            require(sku not in expected[key], "重复本品")
            expected[key][sku] = scope, p, products
    return expected


def audit_portfolios(inputs, groups, goal="销量及市场份额", *, include_profiles=True):
    """Each authorised subject/channel must occur once. Reconcile every side of shared rows."""
    expected = index_cases(inputs, goal)
    signals, modes = Counter(), Counter()
    count, sources = 0, 0
    for group in groups:
        key = group["key"]
        require(key in expected, "跨范围、未授权或重复组合")
        cases = expected.pop(key)
        require(set(group) == {"key", "scope", "common", "entries", "method", "confidence", "review_status"} and
                group["method"] == METHOD and group["confidence"] == "conditional" and
                group["review_status"] == "internal", "版本或使用范围错误")
        require([e["sku"] for e in group["entries"]] == sorted(cases), "遗漏或重复入口")
        for entry in group["entries"]:
            sku = entry["sku"]
            scope, panel, products = cases[sku]
            validate(group["scope"], scope, "范围")
            verify_common(group["common"], panel, products, scope["roster"], scope["weeks"], include_profiles)
            verify_entry(entry, panel, products, sku, scope["weeks"], "revenue" if goal == "销额" else "units")
            signals.update(c["signal"] for c in entry["comparisons"])
            sources += 1
        count += 1
        modes[group["common"]["mode"]] += 1
    require(count and not expected, "缺少组合")
    return dict(groups=count, entries=sources, modes=modes, signals=signals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--inputs-sha256", required=True)
    parser.add_argument("--portfolios", required=True, type=Path)
    args = parser.parse_args()
    raw = args.inputs.read_bytes()
    require(sha256(raw).hexdigest() == args.inputs_sha256, "原始诊断批次错误")
    inputs = (json.loads(line)["data"] for line in raw.splitlines())
    print(json.dumps(audit_portfolios(inputs, records(args.portfolios))))


if __name__ == "__main__":
    main()
