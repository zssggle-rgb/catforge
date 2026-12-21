"""Check against the signed evidence, without using the generator as the oracle."""
from collections import Counter
from decimal import Decimal, InvalidOperation
import re

from tools.metric_graph.sources import require


def _quote(doc, ref):
    i, t = ref
    require(type(i) is int and i in doc.slots and isinstance(t, str) and t.strip()
            and any(t in val for val in doc.slots[i][1:]), "Missing or wrong-side text")


def _recall(pair, baseline, expected):
    if baseline["mode"] == "exact":
        return {}

    def words(text):
        return {s.casefold() for s in re.findall(r"(?=(..))", text, re.DOTALL) if s.isalpha()}
    extras = {}
    for side, source, opposite in (("旧", pair.old, pair.new), ("新", pair.new, pair.old)):
        corpus = set().union(*(words(t) for r in opposite.slots.values() for t in r[1:]))
        for i, (_, title, desc) in source.slots.items():
            if any((r[1] if side == "旧" else r[2]) == i for r in expected.values()):
                continue
            terms = [w for w in (words(title), words(desc)) if w]
            if terms and max(len(w & corpus) / len(w) for w in terms) <= .2:
                extras[f"补{side}{i}"] = (side, [i, title or desc])
    return extras


def _review(pair, baseline, row, later, docs, counts):
    require(set(row) == {"sku", "old", "new", "findings", "unresolved", "source_hold"}
            and pair.lane == "history" and pair.old.period < pair.new.period and not pair.reasons
            and pair.sku == row["sku"] and pair.old.reference() == row["old"] == baseline["old"]
            and pair.new.reference() == row["new"] == baseline["new"]
            and row["source_hold"] is ("hold" in baseline["actions"]), "Crossed periods or hidden hold")
    require(baseline["mode"] != "exact" or not (row["findings"] or row["unresolved"]), "Changed on exact")
    expected = {str(i): a for i, a in enumerate(baseline["observations"]) if a[0] in ("新益", "少证")}
    if expected:
        counts["flagged_pairs"] += 1
    extra = _recall(pair, baseline, expected)
    seen = set()
    for entry in row["findings"]:
        key, side, decision = (entry[k] for k in ("origin", "side", "decision"))
        require(set(entry) == {"origin", "side", "decision", "source", "opposite", "detail", "review_status"}
                and key not in seen and side in ("新", "旧") and entry["detail"]
                and entry["review_status"] == ("review" if decision == "待核" else "candidate"),
                "Duplicate, invalid or automatically approved finding")
        seen.add(key)
        left, right = (pair.new, pair.old) if side == "新" else (pair.old, pair.new)
        ref, back = entry["source"], entry["opposite"]
        _quote(left, ref)
        if back:
            _quote(right, back)
        if key in expected:
            kind, i, j, note = expected[key]
            require((side, ref[0]) == (("新", j) if kind == "新益" else ("旧", i))
                    and ref[1] == note.partition(" → ")[0], "Displaced hypothesis")
            counts[kind + "/" + decision] += 1
        else:
            require(extra.get(key) == (side, ref), "Unknown origin")
            counts["补查/" + decision] += 1
        if decision in ("少证", "新增"):
            require((side == "旧") == (decision == "少证") and not back
                    and all(ref[1] not in t for r in right.slots.values() for t in r[1:]),
                    "Unsupported change or exact counterexample")
        elif decision in ("补强", "延续"):
            require(back and (decision != "补强" or side == "新"), "Missing comparison")
            terms = re.findall(r"(?=([^\W\d_]{2}))", entry["detail"].casefold())
            bound = any(w in ref[1].casefold() and w in back[1].casefold()
                        and all(sum(w in (title + "\n" + body).casefold()
                                    for _, title, body in doc.slots.values()) == 1 for doc in (left, right))
                        for w in terms)
            require(bound or any(w in ref[1] and w in back[1] for w in
                                 re.findall(r"(?=([^\W\d_]{4}))", entry["detail"])), "Unrelated comparison")
        else:
            require(decision in ("待核", "依据"), "Invalid capability decision")
        if decision in ("新增", "补强", "少证"):
            require(not re.search("部分型号|部分机型|部分产品|选配|视型号|视机型", " ".join(left.slots[ref[0]][1:])),
                    "Unresolved variant")
        observed = []
        for d in docs:
            if d.period > pair.new.period:
                observed.extend([d.period, d.row_id, i] for i in sorted(d.slots)
                                if any(ref[1] in t for t in d.slots[i][1:]))
        require(later[key] == observed, "Backfill or missing follow-up")
        if observed:
            counts["repeated/" + decision] += 1
    require((expected.keys() | extra.keys()) == seen == later.keys(), "Missing historical decision")
    require(row["unresolved"] == [f["origin"] for f in row["findings"] if f["decision"] == "待核"],
            "Unreported uncertainty")
    counts["unresolved"] += len(row["unresolved"])
    counts["pairs"] += 1


def _numeric(doc, attrs, rules, rows):
    expected = Counter()
    for rule in rules:
        name = rule["field"]
        raw = attrs.get(name, "")
        try:
            number = Decimal(raw)
        except (TypeError, InvalidOperation):
            continue
        if not number.is_finite():
            continue
        for i, slot in doc.slots.items():
            for text in set(slot[1:]):
                for match in re.compile(rule["pattern"]).finditer(text):
                    value = match.group("amount")
                    if Decimal(value) != number:
                        expected[name, raw, i, text, match.group(), value] += 1
    require(all(r["review_status"] == "review" for r in rows) and expected ==
            Counter(tuple(r[k] for k in ("field", "raw", "slot", "text", "quote", "amount")) for r in rows),
            "Missing or promoted measurement conflict")


def verify(contexts, previous, rules, report):
    require(set(report) == {"scope", "mode", "historical", "followup", "current"}
            and report["mode"] == "review_only" and report["scope"] == previous["scope"]
            and report["current"].keys() == contexts.keys(), "Scope change or executable payload")
    counts, visited = Counter(), set()
    for sku, ctx in contexts.items():
        old = previous["products"][sku]
        current = report["current"][sku]
        docs = ctx.raw.documents
        require(current == dict(status=old["status"], limits=old["limits"], holds=old["holds"],
                                source=old["source"], measurement_leads=current["measurement_leads"],
                                as_of=docs[-1].reference() if docs else None), "Changed current or skipped limits")
        if docs:
            _numeric(docs[-1], ctx.raw.attributes, rules, current["measurement_leads"])
        else:
            require(not current["measurement_leads"], "No source for a measurement")
        counts["current/" + old["status"]] += 1
        counts["measurement_skus"] += bool(current["measurement_leads"])
        keys = []
        for p in ctx.pairs:
            if p.lane == "history":
                k = p.key()
                require(p.sku == sku and k not in visited, "Repeated or wrong product")
                _review(p, previous["comparisons"][k], report["historical"][k], report["followup"][k], docs, counts)
                keys.append(k)
                visited.add(k)
        require(keys == old["history"], "Missing or displaced pair")
    require(visited == report["historical"].keys() == report["followup"].keys(), "Missing or extra history")
    return dict(counts)
