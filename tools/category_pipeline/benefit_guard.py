"""Post-review checks using a pinned graph. Never give this graph to the historical reader."""
from pathlib import Path
import re

from intake import read, require


def profiles(source):
    accepted = source["accepted"]
    proof = read(Path(accepted["path"]), accepted["sha256"])
    path = Path(proof["manifest"])
    report = read(path, proof["sha256"])
    graph = read(path.parent / "graph.json", report["files"]["graph"])
    asset = graph["assets"]["basis"]
    return read(Path(asset["manifest"]).parent / "graph.json", asset["files"]["graph"])["profiles"]


def _phrases(text):
    # A shared verbatim fragment is a retrieval link, not semantic equivalence.
    return {x for x in re.findall(r"(?=([\w]{4}))", text) if any(c.isalpha() for c in x)}


def _excerpt(matches, left, right):
    choices = []
    for start in sorted(matches):
        at = left.index(start)
        end = at + len(start)
        while end < len(left) and left[end] != "\n" and left[at:end+1] in right:
            end += 1
        choices.append(left[at:end])
    return max(choices, key=len)


def _links(node, ctx):
    if not ctx.index or not node or ctx.holds:
        return []
    require(node["identity"]["sku"] == ctx.raw.sku and node["source_sha256"] == ctx.index["source"],
            "Current graph identity mismatch")
    latest = ctx.raw.documents[-1]
    result = []
    for reason, info in sorted(ctx.index["reasons"].items()):
        for ref in info["refs"]:
            passage = node["passages"].get(ref)
            if not passage:
                continue
            source = node["sources"].get(passage["slot"])
            if not source:
                continue
            slot = source["slot"]
            if slot not in latest.slots or latest.slots[slot][1:] != (source["title"], source["description"]):
                continue
            text = passage["text"]
            if not text or not any(text in t for t in latest.slots[slot][1:]):
                continue
            result.append((reason, ref, text, slot))
    return result


def reconcile(contexts, nodes, history):
    """Flag corroborating evidence and returns. Do not revise any two-period decision."""
    result = {}
    for sku, ctx in contexts.items():
        links = _links(nodes.get(sku), ctx)
        docs = ctx.raw.documents
        for pair in ctx.pairs:
            if pair.lane != "history":
                continue
            old = {w for row in pair.old.slots.values() for t in row[1:] for w in _phrases(t)}
            entries = {}
            for f in history[pair.key()]["findings"]:
                if f["side"] != "新":
                    continue
                slot = f["source"][0]
                title, body = pair.new.slots[slot][1:]
                terms = (_phrases(title) | _phrases(body)) - old
                material = title + "\n" + body
                supported = []
                for reason, ref, text, latest_slot in links:
                    if pair.new == docs[-1] and slot != latest_slot:
                        continue
                    overlap = sorted(terms & _phrases(text))
                    if overlap:
                        supported.append([reason, ref, _excerpt(overlap, text, material)])
                prior = []
                for doc in docs:
                    if doc.period >= pair.old.period:
                        continue
                    for j, row in sorted(doc.slots.items()):
                        overlap = sorted(terms & (_phrases(row[1]) | _phrases(row[2])))
                        if overlap:
                            prior.append([doc.period, j, _excerpt(overlap, "\n".join(row[1:]), material)])
                entries[f["origin"]] = dict(graph=supported, earlier=prior,
                    current_period=docs[-1].period,
                    keep_for_review=bool(supported and f["decision"] in ("依据", "延续")))
            result[pair.key()] = entries
    return result


def verify(contexts, nodes, history, result):
    """Independently validate links from exact originals, periods and reason refs."""
    keys = set()
    for sku, ctx in contexts.items():
        docs = ctx.raw.documents
        for p in ctx.pairs:
            if p.lane != "history":
                continue
            k = p.key()
            keys.add(k)
            items = {f["origin"]: f for f in history[k]["findings"] if f["side"] == "新"}
            require(items.keys() == result[k].keys(), "Missing cross-check")
            for n, item in items.items():
                row = result[k][n]
                require(row["current_period"] == docs[-1].period and row["keep_for_review"] is
                        bool(row["graph"] and item["decision"] in {"依据", "延续"}), "Lost review")
                slot = item["source"][0]
                source = p.new.slots[slot][1:]
                for reason, ref, fragment in row["graph"]:
                    node = nodes[sku]
                    passage = node["passages"][ref]
                    column = node["sources"][passage["slot"]]["slot"]
                    require(not ctx.holds and ref in ctx.index["reasons"][reason]["refs"]
                            and fragment in passage["text"] and any(passage["text"] in t for t in docs[-1].slots[column][1:])
                            and (p.new.period != docs[-1].period or slot == column)
                            and any(fragment in t for t in source)
                            and not any(fragment in t for r in p.old.slots.values() for t in r[1:]), "False graph support")
                for date, i, fragment in row["earlier"]:
                    require(date < p.old.period and any(fragment in t for t in source)
                            and any(d.period == date and any(fragment in t for t in d.slots[i][1:]) for d in docs),
                            "False prior occurrence")
    require(keys == result.keys(), "Wrong graph comparison scope")
