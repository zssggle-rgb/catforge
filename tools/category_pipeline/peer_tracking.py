"""Relative tracking lists over verified purpose nodes, independent of prior edge priority."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from itertools import permutations
from statistics import median_high
from typing import TypedDict

from intake import require


class Policy(TypedDict):
    form: str | None
    scale_gap: float | None
    price_gap: float


class Tracking(TypedDict):
    policy: Policy
    weeks: list[str]
    main: dict[str, list[dict]]
    tracked_by: dict[str, list[str]]
    leads: dict[str, list[dict]]


ANGLES = ("fit", "volume", "purpose", "persistence")


def validate(policy: Policy):
    require(isinstance(policy, dict) and set(policy) == set(Policy.__annotations__), "跟踪配置不完整")
    form = policy["form"]
    require(form is None or isinstance(form, str) and form.startswith("P.") and len(form) > 2,
            "形态须使用品类参数")
    for name in ("price_gap", "scale_gap"):
        v = policy[name]
        if name == "scale_gap" and v is None:
            continue
        require(type(v) in (int, float) and 0 < v <= 1, "可比差距无效")


def _gap(a, b):
    return round(max(a, b) / min(a, b) - 1, 6)


def _sales(data, weeks):
    cells = defaultdict(dict)
    for row in data["weekly"]:
        s, w, c = row["model_code"], row["period_label"], row["channel"]
        if w not in weeks or not c:
            continue
        try:
            units = Decimal(str(row["quantity_units"]))
            amount = Decimal(str(row["amount_cny"]))
        except InvalidOperation:
            continue
        if not (amount.is_finite() and units.is_finite() and amount > 0 and units > 0):
            continue
        require((w, c) not in cells[s] and units == int(units), "成交重复或销量无效")
        cells[s][w, c] = (amount, int(units))
    return cells


@dataclass
class Window:
    price: float
    units: int
    cells: dict


def _window(rows, weeks):
    observed = {key: v for key, v in rows.items() if key[0] in weeks}
    if not observed:
        return None
    total = sum(q for a, q in observed.values())
    return Window(float(sum(a for a, q in observed.values()) / total), total,
                  {key: float(a / q) for key, (a, q) in observed.items()})


def _proofs(product):
    result = {}
    for topic, link in product["links"].items():
        if link["level"] not in ("lead", "option"):
            continue
        rows = []
        for e in link["evidence"]:
            if not e["refs"]:
                continue
            strong = e["role"] == "核心" and not e["recovered"]
            if strong or link["level"] == "option" and (e["role"] == "重要" or e["recovered"]):
                rows.append(frozenset([e["reason"], *e["refs"]]))
        if rows:
            result[topic] = rows
    return result


def _support(left, right, topics):
    """Use each topic, reason and passage at most once on each side."""
    choices = sorted(topics)

    def visit(pos, a, b):
        if pos == len(choices):
            return 0
        t = choices[pos]
        best = 0
        for x in left[t]:
            if x & a:
                continue
            for y in right[t]:
                if not y & b:
                    best = max(best, 1 + visit(pos + 1, a | x, b | y))
                    if best == len(choices) - pos:
                        return best
        return max(best, visit(pos + 1, a, b))

    return visit(0, set(), set())


def _comparison(policy, data, nodes, proofs, s, k):
    a, b = nodes[s], nodes[k]
    if (not a["brand"] or not b["brand"] or a["brand"] == b["brand"]
            or None in (a["own"], b["own"]) or (a["own"] and b["own"])):
        return None
    members = data["markets"]["members"]
    scale = 0
    if policy["scale_gap"] is not None:
        x, y = (members[z].get("capacity") for z in (s, k))
        if not x or not y or min(x, y) <= 0:
            return None
        scale = _gap(x, y)
        if scale > 2 * policy["scale_gap"]:
            return None
    shared = proofs[s].keys() & proofs[k].keys()
    if not shared:
        return None
    primary = shared & a["lead"].keys()
    mutual = primary & b["lead"].keys()
    relevant = primary | (shared & b["lead"].keys())
    form = policy["form"]
    links = data["purposes"]["products"][s]["links"]
    fields = {q for t in a["lead"] for q in links[t]["config"]}
    fields.difference_update("P." + q for q in data["config"]["market"]["spec_fields"])
    if form:
        fields.add(form)
    unknown = fields - (a["parameters"].keys() & b["parameters"].keys())
    changed = {q for q in fields - unknown if a["parameters"][q]["raw"] != b["parameters"][q]["raw"]}
    return dict(sku=k, scale=scale, same=form not in unknown | changed, changes=sorted(changed),
                unknown=sorted(unknown), joint=sorted(mutual), covered=sorted(primary - mutual),
                other=sorted(relevant - primary), backup=sorted(shared - relevant))


def _angles(rows):
    def keys(x):
        diff, near = len(x["unknown"]) + len(x["changes"]), x["distance"]
        weeks, units, mutual = len(x["close"]), x["units"], x["independent"][1]
        return [(diff, near, -weeks, -mutual, -units),
                (not x["same"], -units, diff, near),
                (*[-v for v in x["independent"]], diff, near, -units),
                (diff, -weeks, -x["points"], near, -units)]

    scores = {k: keys(r) for k, r in rows.items()}
    return [sorted(rows, key=lambda k: (scores[k][i], k))[:4] for i in range(4)]


def _pick(options, order):
    chosen = {}
    for i in order:
        for k in options[i]:
            if k not in chosen:
                chosen[k] = i
                break
    return chosen


def _vote(slates, persistent):
    totals, appearances, first = Counter(), Counter(), Counter()
    history, why, sizes = defaultdict(Counter), defaultdict(Counter), []
    for order in permutations(range(4)):
        base, *recent = [_pick(slate, order) for slate in slates]
        selected = [k for k in base if k in persistent]
        for k, role in recent[0].items():
            if len(selected) < 5 and k not in selected and (role < 3 or len(selected) < 3):
                selected.append(k)
        sizes.append(len(selected))
        if not selected:
            continue
        appearances.update(selected)
        for k in selected:
            history[k].update(j for j, window in enumerate(recent) if k in window)
            if k in base:
                why[k][ANGLES[base[k]]] += 1
        hits = {k: sum(k in window for window in recent) for k in selected}
        totals.update(hits)
        first[min(selected, key=lambda k: (-hits[k], base.get(k, 4), k))] += 1
    return {k: dict(hits=totals[k], ballots=appearances[k], first=first[k],
                    history=[history[k][j] for j in reversed(range(len(slates) - 1))],
                    roles=dict(why[k])) for k in appearances}, median_high(sizes)


def _pool(s, others, nodes, proofs, data, windows, recent):
    policy = data["tracking"]
    pg, sg = policy["price_gap"], policy["scale_gap"]
    pools, fallback = [{} for _ in windows], {}
    for k in others:
        if k == s:
            continue
        pair = _comparison(policy, data, nodes, proofs, s, k)
        if not pair:
            continue
        for j, w in enumerate(windows):
            a, b = w[s], w[k]
            if not a or not b:
                continue
            gap = _gap(a.price, b.price)
            close = [z for z in a.cells.keys() & b.cells.keys() if _gap(a.cells[z], b.cells[z]) <= pg]
            weeks = sorted({z[0] for z in close})
            if len(weeks) < 2:
                continue
            causes = [key for key, failed in (("price", gap > pg),
                      ("scale", sg is not None and pair["scale"] > sg),
                      ("backup", not (pair["joint"] or pair["covered"] or pair["other"]))) if failed]
            near = max(gap, pair["scale"])
            if causes:
                if j < 2 and pair["same"] and len(causes) == 1 and recent.intersection(weeks):
                    key = (near, -len(close), -b.units, causes[0])
                    fallback[k] = min(fallback.get(k, key), key)
                continue
            if "independent" not in pair:
                joint = set(pair["joint"])
                cover = joint.union(pair["covered"])
                pair["independent"] = [_support(proofs[s], proofs[k], q)
                                       for q in (cover, joint, cover.union(pair["other"]))]
            pools[j][k] = dict(pair, distance=near, units=b.units, close=weeks, points=len(close))
    return pools, fallback


def generate(data, nodes) -> Tracking:
    policy = data["tracking"]
    validate(policy)
    history = data["markets"]["periods"]["history"]
    require(len(set(history)) == len(history) and len(history) >= 4, "历史周序列不足或重复")
    weeks = history[-8:]
    periods = [weeks] + [weeks[j - 4:j] for j in range(len(weeks), 3, -1)]
    cells = _sales(data, weeks)
    windows = [{k: _window(cells[k], p) for k in nodes} for p in periods]
    proofs = {k: _proofs(data["purposes"]["products"][k]) for k in nodes}
    members = data["markets"]["members"]
    groups = defaultdict(list)
    for k in sorted(nodes):
        if members[k]["spec"] and members[k]["segment"]:
            groups[members[k]["spec"]].append(k)
    main, leads, inverse = ({s: [] for s in nodes} for _ in range(3))
    recent = set(weeks[-4:])
    for s in sorted(nodes):
        if not members[s]["segment"]:
            continue
        pools, fallback = _pool(s, groups[members[s]["spec"]], nodes, proofs, data, windows, recent)
        base, now = pools[:2]
        continuing = {k for k, v in base.items() if recent.intersection(v["close"])}
        totals, length = _vote([_angles(pool) for pool in pools], continuing)

        def rank(k):
            ballot = totals[k]
            return (-ballot["hits"], -ballot["ballots"], -ballot["first"], -windows[1][k].units, k)

        for k in sorted(totals, key=rank)[:length]:
            row = dict(now[k] if k in now else base[k], **totals[k], current=k in now,
                       persistent=k in continuing, rank=len(main[s]) + 1)
            main[s].append(row)
            inverse[k].append(s)
        if len(main[s]) < 3:
            extra = fallback.keys() - {row["sku"] for row in main[s]}
            leads[s] = [dict(sku=k, relax=fallback[k][-1]) for k in
                        sorted(extra, key=lambda k: (fallback[k], k))[:3 - len(main[s])]]
    return Tracking(policy=policy, weeks=weeks, main=main, tracked_by=inverse, leads=leads)
