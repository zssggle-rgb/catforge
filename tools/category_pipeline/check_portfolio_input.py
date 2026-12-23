"""Rebuild the shared agenda and both sides of each lookup from sealed diagnoses."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from pathlib import Path

from check_operating_decisions import require
from check_operating_portfolio import audit_portfolios, check_profile, index_cases
from check_operating_trends import expected_channel, validate
from check_purchase_study import records


def _digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _known(text):
    return isinstance(text, str) and text.strip() not in ("", "-")


def _material(p):
    profile = check_profile(p)
    refs = {k for r in (profile or {}).get("reasons", []) for k in r["refs"]}
    quotes, params = {}, {}
    for source in p["sources"]:
        kind, value, key = source["kind"], source.get("value"), source["evidence_id"]
        if not _known(value):
            continue
        if kind == "claim" and key in refs:
            require(_known(key) and key not in quotes, "依据标识冲突")
            quotes[key] = dict(id=key, value=value)
        if kind == "parameter" and _known(source.get("field")) and _known(key):
            require(key not in params, "参数标识冲突")
            params[key] = dict(id=key, field=source["field"], label=source.get("label"),
                               value=value, boundary=source.get("boundary"))
    require(not quotes.keys() & params.keys(), "原文和参数混用")
    return dict(sku=p["sku"], model=p["model"], profile=profile,
                quotes=[quotes[k] for k in sorted(quotes)], parameters=[params[k] for k in sorted(params)])


def _shared(items):
    first = items[0]
    profiles = [v["profile"] for v in items if v["profile"] is not None]
    require(all(v["model"] == first["model"] for v in items) and
            all(p == profiles[0] for p in profiles), "同款资料冲突")
    shared = dict(first, profile=first["profile"] if len(profiles) == len(items) else None)
    for field in ("quotes", "parameters"):
        maps = [{v["id"]: v for v in item[field]} for item in items]
        seen = {}
        for records_by_id in maps:
            for code, row in records_by_id.items():
                require(seen.setdefault(code, row) == row, "重复来源冲突")
        shared[field] = [seen[k] for k in sorted(set.intersection(*(set(m) for m in maps)))]
    return shared


def _review(item):
    result = item["result"]
    if not result or result["market"]["recent"]["direction"] is None:
        return "no-baseline"
    if "recent" in result["disagreement"]:
        return "check-scope"
    m = result["market"]
    if m["phase"] in ("retreating", "falling"):
        return "check-decline"
    if m["phase"] in ("rising", "recovering"):
        if m["endVsPrior"] == -1 and "position" not in result["disagreement"]:
            return "check-recovery"
        return "check-growth"
    return "observe"


def _long_loss(a, b):
    # Every possible single-week omission on either side must preserve the loss.
    def shares(start):
        weeks = range(start, start+4)
        for omit in [None, *weeks]:
            left, right = (sum(seq[i] for i in weeks if i != omit) for seq in (a, b))
            yield 100*left/(left+right) if left+right else None
    earlier, later = list(shares(0)), list(shares(4))
    if None in earlier + later:
        return False
    return (max(later)-min(earlier)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP) < 0


def _selection(board, owner, risk, supported):
    rows = []
    for pair in board["pairs"]:
        if pair["joint"] is None:
            continue
        other, role, signal = pair["sku"], pair["role"], pair["signal"]
        why = []
        if signal == "relative_pressure":
            why.append("recent-pressure")
        if _long_loss(*(board["products"][k]["values"] for k in (owner, other))):
            why.append("long-mix-loss")
        if role == "sibling":
            if signal == "both_up":
                why.append("joint-growth")
            if risk.intersection((owner, other)):
                why.append("check-tradeoff")
            if signal in ("subject_up", "other_up"):
                why.append("compare-growth")
        if why:
            rows.append(dict(owner=owner, other=other, role=role, reasons=why,
                             missing=[k for k in (owner, other) if k not in supported]))
    return rows


def _expected(cases, field):
    copies, boards, states = defaultdict(list), {}, {}
    for own in sorted(cases):
        scope, panel, products = cases[own]
        board = expected_channel(panel, dict(sku=own, weeks=scope["weeks"]),
                                 {s: p["role"] for s, p in products.items()}, field)
        boards[own] = board
        for sku, product in products.items():
            copies[sku].append(_material(product))
        for sku in scope["roster"]:
            state = _review(board["products"][sku])
            require(states.setdefault(sku, state) == state, "入口改变了组合任务")
    books = {s: _shared(items) for s, items in copies.items()}
    ready = set()
    for sku, book in books.items():
        ids = {q["id"] for q in book["quotes"]}
        reasons = (book["profile"] or {}).get("reasons", [])
        if any(_known(r["benefit"]) and r["refs"] and set(r["refs"]) <= ids for r in reasons):
            ready.add(sku)
    risk = {s for s, kind in states.items() if kind == "check-decline"}
    return dict(pending=sorted(states.keys()-boards.keys()), materials=[books[k] for k in sorted(books)],
                reviews=[dict(sku=k, kind=states[k], also=[]) for k in sorted(states)],
                comparisons=[c for k, b in boards.items() for c in _selection(b, k, risk, ready)])


def audit_inputs(inputs, rows, goal="销量及市场份额"):
    """Check contents independently, even if the producer signed edited data again."""
    require(goal in ("销量及市场份额", "销额"), "经营目标不符")
    inputs, rows = list(inputs), list(rows)
    facts = [r["facts"] for r in rows]
    stats = audit_portfolios(inputs, facts, goal, include_profiles=False)
    cases = index_cases(inputs, goal)
    expected, links = {}, defaultdict(list)
    for key, sides in cases.items():
        item = _expected(sides, "revenue" if goal == "销额" else "units")
        expected[key] = item
        scope = next(iter(sides.values()))[0]
        base = {k: v for k, v in scope.items() if k not in ("channel", "cohort")}
        for r in item["reviews"]:
            if r["kind"] == "check-decline":
                links[_digest(base), r["sku"]].append((scope["channel"], key, r))
    for connected in links.values():
        for ch, _, review in connected:
            review["also"] = sorted(k for c, k, _ in connected if c != ch)
    counts = Counter()
    for r in rows:
        body = {k: v for k, v in r.items() if k != "key"}
        require(r["key"] == _digest(body) and body["method"] == "portfolio-input-v1", "输入版本或内容不符")
        actual = {k: v for k, v in body.items() if k not in ("method", "facts")}
        validate(actual, expected[r["facts"]["key"]], "共同输入")
        for c in r["comparisons"]:
            counts["directions"] += 1
            counts["missing"] += bool(c["missing"])
            if c["role"] == "peer" and "recent-pressure" in c["reasons"]:
                counts["external_pressure"] += 1
                counts["bilateral_pressure"] += not c["missing"]
    return {**stats, "selected": counts, "multi_channel_declines": sum(
        len({c for c, _, _ in v}) > 1 for v in links.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--inputs-sha256", required=True)
    parser.add_argument("--agenda", type=Path, required=True)
    args = parser.parse_args()
    raw = args.inputs.read_bytes()
    require(sha256(raw).hexdigest() == args.inputs_sha256, "原始诊断批次错误")
    print(json.dumps(audit_inputs((json.loads(line)["data"] for line in raw.splitlines()), records(args.agenda))))


if __name__ == "__main__":
    main()
