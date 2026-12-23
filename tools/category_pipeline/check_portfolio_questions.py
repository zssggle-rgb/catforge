"""Independently reconstruct question scope, comparisons and periods from pinned panels."""
from collections import Counter
from operator import itemgetter

from check_operating_decisions import require
from check_operating_portfolio import index_cases, values
from check_operating_trends import column, pooled, validate
from check_portfolio_candidates import audit_candidates
from check_portfolio_decisions import distinct
from check_portfolio_judgment import _facts


WINDOWS = ((4, 5), (6, 7), (4,), (5,), (6,), (7,))


def _changes(xs, panel, field):
    def shifts(rows):
        base = column(rows, field)
        out = []
        for skip in (None, 4, 5, 6, 7):
            early, late = [pooled(xs, base, set(part)-{skip}) for part in WINDOWS[:2]]
            out.append(late-early if None not in (early, late) else None)
        return out

    return dict(fixed=shifts(panel["totals"]), reported=shifts(panel["reported"]) if panel.get("reported") else None)


def _gap(left, right):
    def prices(rows):
        qty, amt = values(rows, "units"), values(rows, "revenue")
        for period in WINDOWS:
            n = sum(qty[i] for i in period)
            yield sum(amt[i] for i in period) / n if n else None

    return [a-b if None not in (a, b) else None for a, b in zip(prices(left), prices(right))]


def _directions(cases, original, candidate, field):
    def legacy():
        owners = original["members"]
        for code, item in original["edges"].items():
            own = owners[item["owner"]]["sku"]
            other = item["other"] if item["external"] else owners[item["other"]]["sku"]
            yield code, own, other, "peer" if item["external"] else "sibling", item["signal"]

    picks = distinct(candidate["comparisons"], itemgetter("owner", "other"))
    extra = [p for p in picks.values() if p["source"] == "within-roster"]
    additions = [(f"C{i}", p["owner"], p["other"], p["source"], None) for i, p in enumerate(extra, 1)]
    drivers = {p["sku"]: {l["id"] for l in p["links"]} for p in candidate["products"]}
    for code, owner, other, source, signal in [*legacy(), *additions]:
        receipt = min(cases) if source == "within-roster" else owner
        _, panel, products = cases[receipt]
        require(owner != other and {owner, other} <= set(panel["included"]), "比较对象不可比")
        if source == "within-roster":
            require(all(products[k]["role"] != "peer" for k in (owner, other)), "跨范围推算")
        left, right = [panel["series"][k] for k in (owner, other)]
        both = list(map(sum, zip(values(left, field), values(right, field))))
        pair = picks.pop((owner, other), None)
        yield dict(id=code, owner=owner, other=other, source=source, signal=signal, receipt=receipt,
                   access="candidate" if pair else "lookup", roles=pair["roles"] if pair else [],
                   gap=_gap(left, right), counterpart=_changes(values(right, field), panel, field),
                   joint=_changes(both, panel, field), shared=sorted(drivers[owner] & drivers[other]))
    require(not picks, "候选方向丢失")


def audit_questions(inputs, agenda, candidates, books, goal="销量及市场份额"):
    """Check even re-signed edits. Reusing a scope never grants another SKU's peer."""
    audit_candidates(inputs, agenda, candidates, goal)
    groups = index_cases(inputs, goal)
    rows = distinct(agenda, lambda r: r["facts"]["key"])
    selected = distinct(candidates, itemgetter("input"))
    pending = distinct(books, itemgetter("input"))
    field = "revenue" if goal == "销额" else "units"
    counts = Counter()
    for key, row in rows.items():
        require(row["key"] in pending, "缺少经营问题")
        actual = pending.pop(row["key"])
        scope, cases = row["facts"]["scope"], groups[key]
        panel = cases[min(cases)][1]
        candidate = selected[row["key"]]
        directions = list(_directions(cases, _facts(rows, row), candidate, field))
        questions, totals = [], []
        for item in candidate["issues"]:
            sku = item["sku"]
            own = [d for d in directions if d["owner"] == sku]
            axes = sorted({k for d in own for k in d["shared"]})
            changes = None
            if item["trend"]:
                xs = values(panel["series"][sku], field)
                totals.append(xs)
                changes = _changes(xs, panel, field)
            questions.append(dict(
                sku=sku, kind=item["kind"], changes=changes,
                alternatives=[d["id"] for d in own if d["source"] != "peer"],
                externalGains=[d["id"] for d in own if "external-gain" in d["roles"]],
                reserve=[d["id"] for d in own if d["access"] == "lookup"],
                counterexamples=[dict(driver=k, via=[d["id"] for d in own if k in d["shared"]]) for k in axes]))
        aggregate = _changes(list(map(sum, zip(*totals))), panel, field) if totals else None
        windows = [[scope["weeks"][i] for i in ids] for ids in WINDOWS]
        validate(actual, dict(method="portfolio-questions-v1", input=row["key"], scope=scope,
                              review_status="internal", confidence="conditional", windows=windows,
                              aggregate=aggregate, questions=questions, directions=directions), row["key"][:8])
        counts.update(d["access"] for d in directions)
        counts["derived"] += sum(d["source"] == "within-roster" for d in directions)
        counts["questions"] += len(questions)
    require(not pending, "存在额外范围")
    return dict(counts)
