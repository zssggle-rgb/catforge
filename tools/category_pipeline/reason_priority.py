"""Budgeted challenge selection and a per-reason trace. No product dictionaries."""
from collections import defaultdict
from itertools import islice, zip_longest
from typing import TypedDict

import reason_challenge as review
from run import fingerprint


class Trace(TypedDict):
    inherited: list
    waves: list
    guards: list


def rotate(data, rows):
    """Each SKU receives a turn before a second reason. Rotate brands within turns."""
    brands = defaultdict(list)
    by_product = defaultdict(list)
    for key in rows:
        by_product[key[0]].append(key)
    for s, group in sorted(by_product.items()):
        for turn, key in enumerate(group):
            brands[turn, data["nodes"][s].get("brand")].append(key)
    return [k for *_, k in sorted((turn, i, fingerprint(k), k)
            for (turn, _), group in brands.items() for i, k in enumerate(group))]


def risks(product):
    """Index leads about the stated benefit or a shared measurement. Not a verdict."""
    groups = defaultdict(list)
    for h, row in sorted(product["reasons"].items()):
        if row["role"] == "核心":
            words = review.cues(row["hypothesis"])[0]
            for t, trial in row["trials"].items():
                if any(w in words or any(v.isdigit() for v in w)
                       for _, _, terms in trial.get("echoes", []) for w in terms):
                    groups[t].append(h)
    return {t: hs for t, hs in groups.items() if len(hs) > 1}


def schedule(data, products, cases, attempted, index):
    """One main per uncovered reason, then a single alternative and complementary risks."""
    strong, weak, retry, joint, missing, important, outside = [], [], [], [], [], [], []
    source = data["graph"]["products"]
    for s, product in sorted(products.items()):
        peers = product["pool"]
        compounds = product["counterexamples"]
        for h, row in sorted(product["reasons"].items()):
            active = {q for q, entry in source[s]["fields"].items() if h in entry["active"]}
            trials = row["trials"]
            main = [t for t in trials if peers[t]["rank"] is not None]
            old = [t for t in main if (s, h, t) in attempted]
            options = [t for t in trials if (s, h, t) in cases and (s, h, t) not in attempted]
            def order(t):
                common = any(source[t]["fields"].get(q, {}).get("active") for q in active)
                signal = cases[s, h, t][-1]
                return (not common, not any(signal[1:]), not any(signal), peers[t]["rank"], t)
            fresh = sorted((t for t in options if t in main), key=order)
            core = row["role"] == "核心"
            gap = core and active and main and not any(trials[t]["prior"] for t in main)
            if gap and fresh:
                t = fresh[0]
                if not old:
                    (weak if order(t)[0] or order(t)[2] else strong).append((s, h, t))
                elif len(old) == 1 and trials[old[0]].get("review", {}).get("action") not in ("保留", "收窄"):
                    # A different SKU with a duplicated brochure is not a new check.
                    before = review.material(products, index, (s, h, old[0]))[0][2]
                    for u in fresh:
                        if review.material(products, index, (s, h, u))[0][2] != before:
                            retry.append((s, h, u))
                            break
            elif not gap:
                holes = [t for t in fresh if not trials[t]["prior"]]
                if holes:
                    (missing if core else important).append((s, h, holes[0]))
            if core:
                alt = [t for t in options if t not in main and trials[t].get("echoes")]
                if alt:
                    t = min(alt, key=lambda u: (h not in compounds.get(u, []), order(u)[:2],
                            -len({a for a, _, _ in trials[u]["echoes"]}), fingerprint([s, h, u])))
                    (joint if h in compounds.get(t, []) else outside).append((s, h, t))
    result = []
    for kind, keys in (("first", strong), ("weak", weak), ("retry", retry)):
        result.extend((key, kind) for key in rotate(data, keys))
    queues = [rotate(data, keys) for keys in (joint, missing, important, outside)]
    for items in zip_longest(*queues):
        for key, kind in zip(items, ("joint", "partial", "important", "outside")):
            if key:
                result.append((key, kind))
    return cover_directions(data, products, cases, attempted, result)


def cover_directions(data, products, cases, attempted, order):
    """Give unexamined primary directions a turn, including those with prior links.

    A pre-existing relation is a lead, not a completed review. Preserve the
    original blind retry policy for unsupported reasons and the tail queue.
    """
    seen = {(s, t) for s, _, t in attempted}
    first = {}
    for key, kind in order:
        s, h, t = key
        if (s, t) not in seen and products[s]["pool"][t]["rank"] is not None:
            first.setdefault((s, t), (key, kind))
    for s, h, t in sorted(cases):
        row = products[s]["reasons"][h]
        trial = row["trials"][t]
        if ((s, t) in seen or products[s]["pool"][t]["rank"] is None
                or row["role"] != "核心" or not trial["prior"]):
            continue
        existing = first.get((s, t))
        if not existing or existing[1] == "important":
            first[s, t] = ((s, h, t), "coverage")
    def priority(pair):
        s, t = pair
        return s, products[s]["pool"][t]["rank"], t
    chosen = dict(first[pair] for pair in sorted(first, key=priority))
    return ([(key, chosen[key]) for key in rotate(data, chosen)]
            + [(key, kind) for key, kind in order if key not in chosen])


def guard_queue(products, votes):
    """Re-read risky historical excerpts, without revealing their previous judgement."""
    checks = []
    for s, h, t, v in votes:
        item = products[s]
        row = item["reasons"][h]
        trial = row["trials"][t]
        action = trial["review"]["action"]
        if row["role"] == "核心" and item["pool"][t]["rank"] is not None and action in ("保留", "收窄"):
            if not trial["prior"] or action == "收窄" or v["boundary"]:
                checks.append((bool(trial["prior"]), action != "收窄", (s, h, t), v))
    return [[*key, dict(v)] for _, _, key, v in sorted(checks)]


def run(data, products, cases, index, ask, limit, inherited, votes):
    trace = Trace(inherited=[list(k) for k in sorted(inherited)], waves=[], guards=[])
    attempted = set(inherited)
    review.apply(products, data["graph"], votes)
    guards = iter(guard_queue(products, votes))
    # One reverse call per wave of up to two first-read batches (176 < 180).
    for offset in range(0, limit, 2):
        order = dict(schedule(data, products, cases, attempted, index))
        size = min(limit - offset, 2)
        jobs = list(islice(review.batches(products, index, order, size), size))
        if not jobs:
            break
        keys = [key for batch in jobs for _, group in batch for key, _ in group]
        trace["waves"].append([[*k, order[k]] for k in keys])
        attempted.update(keys)
        added = review.adjudicate(jobs, ask)
        # Exact duplicate material may fan out to many SKUs. Reverse each unique input once.
        grouped = defaultdict(list)
        for s, h, t, v in added:
            raw = data["graph"]["products"][s]["reasons"][h]
            text = [index[s][r]["text"] for r in v["left"]]
            grouped[fingerprint([raw["text"], text, v["excerpt"], index[t][v["right"][0]]["text"]])].append(
                [s, h, t, v])
        extra = list(islice(guards, 180 - len(grouped)))
        review.independent(data, [rows[0] for rows in grouped.values()] + extra, index, ask)
        for rows in grouped.values():
            first = rows[0][-1]
            for *_, rec in rows[1:]:
                rec.update(reverse=first["reverse"], critique=first["critique"])
        trace["guards"].extend([s, h, t, v["reverse"], v["critique"]] for s, h, t, v in extra)
        review.apply(products, data["graph"], added)
        votes.extend(added)
    return trace


def attach(products, trace):
    annotate(products, trace)
    for s, item in products.items():
        item["dispatch"] = dict(inherited=[r[1:] for r in trace["inherited"] if r[0] == s],
                                waves=[[r[1:] for r in wave if r[0] == s] for wave in trace["waves"]],
                                guards=[r[1:] for r in trace["guards"] if r[0] == s])


def annotate(products, trace):
    """Keep receipts unchanged. A guard can restrict a decision, never upgrade it."""
    sent = {tuple(k) for k in trace["inherited"]}
    sent.update(tuple(r[:3]) for wave in trace["waves"] for r in wave)
    guards = {(s, h, t): x for s, h, t, x, _ in trace["guards"]}
    for s, product in products.items():
        shared = defaultdict(list)
        for h, row in product["reasons"].items():
            for t, trial in row["trials"].items():
                key = s, h, t
                state = "未排入" if row["refs"] and (trial["slots"] or trial["challenge"]) else "未召回"
                if key in sent:
                    state = trial.get("review", {}).get("action", "判读无效")
                if key in guards:
                    if guards[key] not in ("部", "同"):
                        state = "待核"
                    elif guards[key] == "部":
                        state = "收窄"
                trial["business"] = state
                if row["role"] == "核心" and state == "收窄":
                    shared[t, trial["review"]["excerpt"]].append(trial)
        # A single partial quote cannot independently establish two unrelated claims.
        for group in shared.values():
            for trial in group:
                if any(set(trial["review"]["left"]).isdisjoint(v["review"]["left"]) for v in group):
                    trial.update(business="待核", shared_excerpt=True)
