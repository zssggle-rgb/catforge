"""Independent tracking audit. Reconstruct nominees, all ballots and direction from source data."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from itertools import permutations

from intake_check import require


def _records(data, weeks):
    result = defaultdict(dict)
    for record in data["weekly"]:
        w, c = record["period_label"], record["channel"]
        if w not in weeks or not c:
            continue
        try:
            q, a = (Decimal(str(record[f])) for f in ("quantity_units", "amount_cny"))
        except InvalidOperation:
            continue
        if all(v.is_finite() and v > 0 for v in (q, a)):
            cells = result[record["model_code"]]
            require((w, c) not in cells and q == q.to_integral_value(), "重复成交或台数无效")
            cells[w, c] = (int(q), a, float(a / q))
    return result


def _source(data, k):
    profile = data["purposes"]["products"][k]["links"]
    doc = data["docs"][k]
    whole = doc["groups"]["reasons"]["value"]["whole"]
    offers, leaders = {}, set()
    for topic, link in profile.items():
        if link["level"] not in {"lead", "option"}:
            continue
        for w in link["evidence"]:
            reason = w["reason"]
            raw = whole[reason]
            require(w["role"] == raw["role"] and set(w["refs"]) <= set(raw["sources"])
                    and all(doc["passages"].get(ref, [None, ""])[1] for ref in w["refs"]), "备选依据错位")
            if not w["refs"]:
                continue
            if link["level"] == "lead":
                if raw["role"] != "核心" or w["recovered"]:
                    continue
                leaders.add(topic)
            elif raw["role"] not in {"核心", "重要"} and not w["recovered"]:
                continue
            offers.setdefault(topic, []).append({reason, *w["refs"]})
    return offers, leaders


def _distinct(topics, source, target):
    # State-space search over non-overlapping evidence on the two ends.
    best = 0
    stack = [(sorted(topics), set(), set(), 0)]
    while stack:
        todo, used, taken, size = stack.pop()
        best = max(best, size)
        if size + len(todo) <= best:
            continue
        key, *rest = todo
        stack.append((rest, used, taken, size))
        for a in source[key]:
            if a.isdisjoint(used):
                for b in target[key]:
                    if b.isdisjoint(taken):
                        stack.append((rest, used | a, taken | b, size + 1))
    return best


def _delta(x, y):
    return round(abs(max(x, y) / min(x, y) - 1), 6)


def _prices(cells, blocks):
    windows = []
    for block in blocks:
        rows = [r for (w, _), r in cells.items() if w in block]
        q = sum(r[0] for r in rows)
        windows.append((float(sum(r[1] for r in rows) / q), q) if q else None)
    return windows


def _universe(data, nodes, cells, source, averages, blocks, s):
    a = nodes[s]
    market, cfg = data["markets"]["members"], data["tracking"]
    books = [{} for _ in blocks]
    reserves = {}
    left, own = source[s]
    params = set()
    for t in own:
        params.update(data["purposes"]["products"][s]["links"][t]["config"])
    # A market override may admit a product without the registered form.
    # Deduplicate optional signals only. Membership cannot prove a shared form.
    params -= {"P." + x for x in data["config"]["market"]["spec_fields"]}
    if cfg["form"]:
        params.add(cfg["form"])
    for k, b in nodes.items():
        if not market[s]["segment"] or not market[k]["segment"]:
            continue
        if not market[s]["spec"] or market[s]["spec"] != market[k]["spec"]:
            continue
        if (not all(x["brand"] and x["own"] is not None for x in (a, b))
                or a["brand"] == b["brand"] or a["own"] is b["own"] is True):
            continue
        right, their = source[k]
        common = set(left).intersection(right)
        if not common:
            continue
        limit, radius = cfg["price_gap"], cfg["scale_gap"]
        size = 0
        if radius is not None:
            capacities = [market[z].get("capacity") for z in (s, k)]
            if any(not v or v <= 0 for v in capacities):
                continue
            size = _delta(*capacities)
            if size > 2 * radius:
                continue
        paired = set(cells[s]).intersection(cells[k])
        matches = [(w, c) for w, c in paired if _delta(cells[s][w, c][2], cells[k][w, c][2]) <= limit]
        if len({w for w, _ in matches}) < 2:
            continue
        missing, changed = [], []
        for q in sorted(params):
            if q not in a["parameters"] or q not in b["parameters"]:
                missing.append(q)
            elif a["parameters"][q]["raw"] != b["parameters"][q]["raw"]:
                changed.append(q)
        similar = cfg["form"] not in missing + changed
        shared = own & their
        support = None
        for j, block in enumerate(blocks):
            valid = [w for w, _ in matches if w in block]
            periods = sorted(set(valid))
            if len(periods) < 2:
                continue
            price, units = averages[k][j]
            gap = _delta(price, averages[s][j][0])
            worst = max(gap, size)
            relax = []
            if not common & (own | their):
                relax.append("backup")
            if radius is not None and size > radius:
                relax.append("scale")
            if gap > limit:
                relax.append("price")
            if relax:
                if j < 2 and similar and len(relax) == 1 and set(valid) & blocks[1]:
                    score = (worst, -len(valid), -units, relax[0])
                    if k not in reserves or score < reserves[k]:
                        reserves[k] = score
                continue
            if support is None:
                support = [_distinct(ts, left, right) for ts in (own & common, shared, (own | their) & common)]
            books[j][k] = dict(sku=k, scale=size, same=similar, changes=changed, unknown=missing,
                               joint=sorted(shared), covered=sorted((own & common) - their),
                               other=sorted((their & common) - own), backup=sorted(common - own - their),
                               independent=support, distance=worst, units=units, close=periods, points=len(valid))
    return books, reserves


def _lists(pool):
    # Independently express each preference as a maximization; stable ties by SKU.
    ranks = defaultdict(dict)
    for k, row in pool.items():
        fit = -len(row["changes"]) - len(row["unknown"])
        near, count, units = -row["distance"], len(row["close"]), row["units"]
        reach, mutual, total = row["independent"]
        ranks["fit"][k] = fit, near, count, mutual, units
        ranks["volume"][k] = row["same"], units, fit, near
        ranks["purpose"][k] = reach, mutual, total, fit, near, units
        ranks["persistence"][k] = fit, count, row["points"], near, units
    return {name: sorted(sorted(scores), key=scores.get, reverse=True) for name, scores in ranks.items()}


def _replay(books, recent, amounts):
    roles = ["fit", "volume", "purpose", "persistence"]
    records, lengths = {}, []
    slates = [_lists(book) for book in books]
    for path in permutations(roles):
        picked = []
        for table in slates:
            selected = {}
            for name in path:
                choice = next((k for k in table.get(name, ()) if k not in selected), None)
                if choice:
                    selected[choice] = name
            picked.append(selected)
        long, short = picked[:2]
        keep = [k for k in long if recent.intersection(books[0][k]["close"])]
        for k, angle in short.items():
            if k not in keep and (len(keep) < 3 or angle != "persistence"):
                keep.append(k)
        keep = keep[:5]
        lengths.append(len(keep))
        placements = []
        for k in keep:
            votes = records.setdefault(k, dict(hits=0, first=0, ballots=0, roles=Counter(),
                                               history=[0] * (len(books) - 1)))
            this = 0
            for i, past in enumerate(picked[:0:-1]):
                if k in past:
                    votes["history"][i] += 1
                    this += 1
            votes["hits"] += this
            votes["ballots"] += 1
            if k in long:
                votes["roles"][long[k]] += 1
            placements.append((-this, roles.index(long[k]) if k in long else len(roles), k))
        if placements:
            records[min(placements)[2]]["first"] += 1
    order = sorted(records, key=lambda k: (-records[k]["hits"], -records[k]["ballots"],
                                           -records[k]["first"], -amounts[k][1][1], k))
    output = []
    for k in order[:sorted(lengths)[len(lengths) // 2]]:
        current = k in books[1]
        long = k in books[0] and bool(recent.intersection(books[0][k]["close"]))
        votes = records[k]
        votes["roles"] = dict(votes["roles"])
        output.append(dict(books[int(current)][k], current=current, persistent=long,
                           rank=len(output) + 1, **votes))
    return output


def verify(tracking, data, nodes):
    weeks = data["markets"]["periods"]["history"][-8:]
    require(len(weeks) >= 4 and len(weeks) == len(set(weeks))
            and tracking["weeks"] == weeks and tracking["policy"] == data["tracking"], "跟踪窗口或策略错误")
    blocks = [set(weeks)] + [set(weeks[i:i+4]) for i in reversed(range(len(weeks)-3))]
    cells = _records(data, weeks)
    source = {k: _source(data, k) for k in nodes}
    averages = {k: _prices(cells[k], blocks) for k in nodes}
    require(set(tracking["main"]) == set(tracking["leads"]) == set(nodes), "主名单范围错误")
    inverse = {k: [] for k in nodes}
    counts = Counter()
    for s in sorted(nodes):
        books, reserve = _universe(data, nodes, cells, source, averages, blocks, s)
        expected = _replay(books, blocks[1], averages)
        require(tracking["main"][s] == expected, f"主竞品遗漏、依据或顺位错误 {s}")
        for row in expected:
            inverse[row["sku"]].append(s)
            reserve.pop(row["sku"], None)
        extras = [dict(sku=k, relax=reserve[k][3]) for k in sorted(reserve, key=lambda k: (reserve[k], k))]
        extras = extras[:max(0, 3 - len(expected))]
        require(tracking["leads"][s] == extras, f"待核替代线索错误 {s}")
        counts["ranked"] += len(expected)
        counts["three_plus"] += len(expected) >= 3
        counts["own_three_plus"] += nodes[s]["own"] is True and len(expected) >= 3
        counts["no_rank"] += not expected
        counts["review_leads"] += len(extras)
    require(tracking["tracked_by"] == inverse, "主要竞品反查错位")
    return counts
