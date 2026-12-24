"""Independent recomputation of the internal trend ledger, without model answers."""
import argparse
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path

from check_operating_decisions import require
from check_purchase_study import records


def validate(actual, expected, path="trends"):
    if isinstance(expected, Decimal):
        require(type(actual) in (int, float) and abs(Decimal(str(actual)) - expected) <= Decimal(".00500001"),
                f"{path} 量价或比例不符")
    elif isinstance(expected, dict):
        require(isinstance(actual, dict) and actual.keys() == expected.keys(), f"{path} 遗漏或多余字段")
        for k, value in expected.items():
            validate(actual[k], value, f"{path}.{k}")
    elif isinstance(expected, list):
        require(isinstance(actual, list) and len(expected) == len(actual), f"{path} 数量不符")
        for i, value in enumerate(expected):
            validate(actual[i], value, f"{path}[{i}]")
    else:
        require(type(actual) is type(expected) and actual == expected, f"{path} 方向、对象或口径不符")


def sign(left, right):
    if left is None or right is None:
        return None
    return 0 if abs(right - left) < Decimal("1e-10") else (1 if right > left else -1)


def pooled(x, base, indices):
    if any(x[i] is None or base[i] is None for i in indices):
        return None
    denominator = sum(base[i] for i in indices)
    return 100 * sum(x[i] for i in indices) / denominator if denominator else None


def verify_recent(x, base, weeks):
    """Use all four pairwise comparisons and independently omit each observation."""
    early, late = (0, 1), (2, 3)
    a, b = pooled(x, base, early), pooled(x, base, late)
    weekly = [pooled(x, base, [i]) for i in range(4)]
    valid = None not in weekly
    d = sign(a, b) if valid else None
    sensitive = []
    if d:
        for i, w in enumerate(weeks):
            pre, post = [pooled(x, base, set(part) - {i}) for part in (early, late)]
            if sign(pre, post) != d:
                sensitive.append(w)
    if not valid:
        state = "unknown"
    elif not d:
        state = "level"
    elif sensitive:
        state = "dependent"
    elif sign(max(weekly[:2]), min(weekly[2:])) == 1 or sign(min(weekly[:2]), max(weekly[2:])) == -1:
        state = "separated"
    else:
        state = "overlap"
    return dict(early=a, late=b, weekly=weekly, direction=d, stability=state, sensitive=sensitive,
                lastStep=sign(*weekly[2:]), equivalent=sum(x[2:]) - sum(base[2:])*a/100 if valid else None)


def trajectory(x, base, weeks):
    before, now = [pooled(x, base, part) for part in (range(4), range(4, 8))]
    position = sign(before, now)
    recent = verify_recent(x[4:], base[4:], weeks[4:])
    phase = recent["stability"]
    if phase == "separated":
        phase = {1: "recovering" if position == -1 else "rising",
                 -1: "retreating" if position == 1 else "falling"}[recent["direction"]]
    return dict(prior=before, current=now, position=position, phase=phase, recent=recent,
                endVsPrior=sign(before, recent["late"]))


def measure(x, base, reported, weeks):
    market = trajectory(x, base, weeks)
    observed = trajectory(x, reported, weeks) if reported else None
    mismatch = []
    if observed:
        for key in ("position", "recent"):
            a, b = [t[key] if key == "position" else t[key]["direction"] for t in (market, observed)]
            if None not in (a, b) and a != b:
                mismatch.append(key)
    refs = [pooled(x, base, part) for part in ([4, 5], [6])]
    gaps = [x[7]-base[7]*r/100 if x[7] is not None and base[7] and r is not None else None for r in refs]
    reading = "unknown"
    if None not in gaps:
        reading = "above" if min(gaps) >= Decimal(".005") else (
            "below" if max(gaps) <= Decimal("-.005") else "mixed")
    return dict(market=market, observed=observed, disagreement=mismatch,
                last=dict(delta=x[7]-x[6], marketDelta=base[7]-base[6],
                          againstEarly=gaps[0], againstPrevious=gaps[1], reading=reading))


def signal(left, right, mix):
    if not left or not right:
        return "reference"
    if any("recent" in r["disagreement"] for r in (left, right)):
        return "scope_conflict"

    def clear(t):
        return t["direction"] if t["stability"] == "separated" else 0

    a, b = [clear(r["market"]["recent"]) for r in (left, right)]
    if a * b < 0 and a == clear(mix["recent"]):
        return "relative_gain" if a > 0 else "relative_pressure"
    if a == b:
        return {0: "unsettled", 1: "both_up", -1: "both_down"}[a]
    return ("subject_" if a else "other_") + ("up" if (a or b) > 0 else "down")


def column(rows, key):
    return [Decimal(str(r[key])) if r and r.get(key) is not None else None for r in rows]


def expected_channel(panel, scope, roles, field):
    weeks, sku = scope["weeks"], scope["sku"]
    base = column(panel["totals"], field)
    coverage = panel.get("reported")
    observed = column(coverage, field) if coverage else None
    counts = [r["observed_skus"] if r else None for r in coverage] if coverage else None
    if coverage is not None:
        require(len(coverage) == 8 and all(
            (r is None and not panel["comparable"]) or
            (r and panel["comparable"] <= counts[i] <= panel["members"] and observed[i] >= base[i])
            for i, r in enumerate(coverage)), "已报口径异常")
    products = {}
    for key in roles:
        rows = panel["series"][key]
        require(len(rows) == len(base) == 8, "周表不完整")
        prices = [y/x if x and y is not None else None for x, y in
                  zip(column(rows, "units"), column(rows, "revenue"))]
        values = column(rows, field)
        ok = key in panel["included"] and panel["comparable"] >= 2
        if ok:
            require(None not in values and all(0 <= x <= t for x, t in zip(values, base)), "固定组错配")
        products[key] = dict(values=values, prices=prices, result=measure(values, base, observed, weeks) if ok else None)
    pairs = []
    own = products[sku]
    for key in sorted(set(products) - {sku}):
        rival = products[key]
        volumes = [x+y if None not in (x, y) else None for x, y in zip(own["values"], rival["values"])]
        mix = trajectory(own["values"], volumes, weeks)
        gap = [x-y if None not in (x, y) else None for x, y in zip(own["prices"], rival["prices"])]
        a, b = own["result"], rival["result"]
        joint = measure(volumes, base, observed, weeks) if a and b else None
        pairs.append(dict(sku=key, role=roles[key], mix=mix, joint=joint, gap=gap, signal=signal(a, b, mix)))
    return dict(channel=panel["channel"], cohort=panel["cohort"], evidence=panel["evidence_sha256"],
                members=panel["members"], comparable=panel["comparable"], fixed=base,
                reported=observed, counts=counts, products=products, pairs=pairs)


def audit_trends(board, data):
    inputs, scope = data["decision_inputs"], board["scope"]
    roles = {r["sku"]: r["role"] for r in inputs["products"]}
    sku = data["own"]["identity"]["sku"]
    require(roles.get(sku) == "subject" and len(roles) == len(inputs["products"]), "主体错配")
    require(scope == dict(data["scope"], sku=sku, goal=scope["goal"], version=data["version"],
                          edition=inputs["edition"], weeks=inputs["weeks"], segment=inputs["market"]),
            "批次错配")
    require(inputs["weeks"] == data["weekly_edition"]["weeks"][-8:] and len(set(inputs["weeks"])) == 8,
            "周次不符")
    field = "revenue" if scope["goal"] == "销额" else "units"
    expected = [expected_channel(p, scope, roles, field) for p in inputs["panels"]]
    validate(board.get("trends"), dict(scope=scope, method="operating-trends-v1", field=field,
                                       confidence="conditional", review_status="internal", channels=expected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--boards", type=Path, required=True)
    args = parser.parse_args()
    source = {}
    for r in records(args.inputs):
        d = r["data"]
        key = d["own"]["identity"]["sku"]
        require(key not in source, "重复本品")
        source[key] = d
    signals = Counter()
    subjects = len(source)
    for board in records(args.boards):
        key = board["scope"]["sku"]
        require(key in source, "本品未授权或重复")
        audit_trends(board, source.pop(key))
        signals.update(pair["signal"] for ch in board["trends"]["channels"] for pair in ch["pairs"])
    require(subjects and not source, "名单遗漏")
    print(json.dumps(dict(subjects=subjects, comparisons=sum(signals.values()), signals=signals)))


if __name__ == "__main__":
    main()
