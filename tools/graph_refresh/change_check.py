"""Independent, read-only review of a plan. Do not invoke the classifier or its router."""
from collections import Counter
import re
import unicodedata

from tools.metric_graph.sources import require
from .material_changes import DATES, clean
from .change_plan import QUANTITY
from .counterevidence import overlap


def equivalent(t):
    t = re.sub(r"(?<=\d)\s*分贝(?![A-Za-z])", "dB", t)
    return re.sub(r"(?<=\d)\s+dB(?![A-Za-z])", "dB", " ".join(unicodedata.normalize("NFC", t).split()))


def _quantities(a, b, audit):
    def sources(slots):
        out = {}
        for i in sorted(slots):
            for text in slots[i][1:]:
                for value in {"".join(x.split()) for x in QUANTITY.findall(equivalent(text))}:
                    out.setdefault(value, []).append([i, text])
        return out
    old, new = sources(a), sources(b)
    expected = {}
    for value in old.keys() | new.keys():
        left, right = old.get(value, []), new.get(value, [])
        if Counter(equivalent(x[1]) for x in left) == Counter(equivalent(x[1]) for x in right):
            continue
        label = "new_only" if not left else "old_only" if not right else "check_scope"
        expected[value] = dict(old=left, new=right, review=label)
    require(expected == audit, "Missing context, stale value or unsupported number")


def _verify_pair(pair, row, groups, counts):
    old, new = pair.old, pair.new
    require(row["old"] == old.reference() and row["new"] == new.reference(), "Wrong document")
    if pair.lane == "history":
        require(not pair.reasons and old.period < new.period, "Later knowledge in historical comparison")
    a, b = old.slots, new.slots
    _quantities(a, b, row["quantities"])
    claims = {i for i, obs in enumerate(row["observations"]) if obs[0] in ("新益", "少证")}
    require([v["observation"] for v in row["counterevidence"]] == sorted(claims),
            "Missing counterevidence search")
    for item in row["counterevidence"]:
        kind, _, _, note = row["observations"][item["observation"]]
        side = "old" if kind == "新益" else "new"
        opposite = a if kind == "新益" else b
        refs = []
        for i in sorted(opposite):
            for text in opposite[i][1:]:
                token = overlap(note.partition(" → ")[0], text)
                if token:
                    refs.append(dict(slot=i, text=text, common=token))
        require(item["side"] == side and item["evidence"] == refs and
                item["screening"] == ("possible_overlap" if refs else "unconfirmed"),
                "Unsupported certainty or mismatched counterevidence")
        counts[item["screening"]] += 1
    diff = {i for i in set(a) | set(b) if a.get(i) != b.get(i)}
    require(row["changed_slots"] == sorted(diff), "Changed material omitted")
    for side, name, slots in ((0, "review_old", a), (1, "review_new", b)):
        refs = [link[side] for link in row["rebind"]] + row[name]
        require(sorted(refs) == sorted(slots), "Missing or repeated evidence")
    flags = set(row["actions"])
    heads = [[i, *slots[i][1:]] for slots in (a, b)
             for i in sorted(k for k in slots if groups[k] == "selling_point")[:1]]
    if len(heads) == 2 and len({equivalent(t or d) for _, t, d in heads}) > 1:
        lead = row["lead"]
        require([lead.get("old"), lead.get("new")] == heads and
                (not lead.get("review_order") or "emphasis" in flags), "Lost lead evidence")
    else:
        require(not row["lead"], "Spurious promotion change")
    if diff or old.row_id != new.row_id or old.period != new.period:
        require("refresh_sources" in flags, "Stale source")
    for i, j in row["rebind"]:
        require(groups[i] == groups[j] and all(equivalent(x) == equivalent(y) for x, y in zip(a[i][1:], b[j][1:])),
                "Unsafe evidence transfer")
        if i != j:
            require("emphasis" in flags, "Moved emphasis dropped")
    if row["mode"] == "exact":
        require(not row["review_old"] and not row["review_new"] and not row["observations"]
                and all(equivalent(a[i][0]) == equivalent(b[j][0]) or
                        (i != j and i in b and a[i][0] == b[i][0]) for i, j in row["rebind"]),
                "Claimed exact match")
    elif row["mode"] == "semantic":
        require(row["observations"], "Unsubstantiated reading")
        for kind, i, j, note in row["observations"]:
            require((i or j) and (not i or i in a) and (not j or j in b) and note.strip(),
                    "Reading lacks local evidence")
            required = {"主推": "emphasis", "依据": "comparison", "新益": "value_review",
                        "少证": "value_review", "待核": "hold", "延续": "wording"}
            require(kind in required and required[kind] in flags, "Reading was not routed")
            if kind in ("新益", "少证"):
                quote, sep, _ = note.partition(" → ")
                source, other = (a[i], b) if kind == "少证" else (b[j], a)
                require(sep and quote and any(quote in text for text in source[1:]) and not any(
                    quote in text for v in other.values() for text in v[1:]), "Unverified value change")
            if kind == "主推":
                require(i == min(k for k in a if groups[k] == "selling_point") and
                        j == min(k for k in b if groups[k] == "selling_point"), "Unverified emphasis")
    else:
        require(row["mode"] == "hold" and "hold" in flags, "Reader unavailable, unsafe reuse")
    if row["review_old"] or row["review_new"]:
        require("verify_citations" in flags, "Evidence not routed for verification")
        require(not row["quantities"] or "check_limits" in flags, "Changed figures ignored")
    counts[pair.lane + "_pairs"] += 1
    counts[pair.lane + "_" + row["mode"]] += 1


def _verify_product(ctx, entry, decisions, groups, counts):
    rec, idx = ctx.raw, ctx.index
    require(entry["legacy"] == rec.legacy and entry["business"] == rec.business and
            entry["records"] == rec.remap and entry["holds"] == ctx.holds, "Source audit mismatch")
    docs = rec.documents
    if not rec.holds:
        require(len(entry["history"]) == max(0, len(docs) - 1), "Incomplete timeline")
        for k, a, b in zip(entry["history"], docs, docs[1:]):
            require(decisions[k]["old"] == a.reference() and decisions[k]["new"] == b.reference(),
                    "Skipped available period")
    if rec.prior and docs and not rec.holds:
        old, new = rec.prior.slots, docs[-1].slots
        changes = [[i, "text" if i not in old or i not in new or old[i][1:] != new[i][1:] else "tag"]
                   for i in sorted(set(old) | set(new)) if old.get(i) != new.get(i)]
        require(entry["prior_changes"] == changes, "Incorrect import changes")
    if idx:
        require(entry["limits"] == idx["limits"] and entry["source"] == idx["source"], "Lost graph restrictions")
        attrs = {v["field"]: clean(v["raw"]) for v in ctx.facts["parameters"].values()}
        expected = sorted(k for k in set(attrs) | set(rec.attributes) if attrs.get(k, "") != rec.attributes.get(k, ""))
        require(expected == entry["fields"], "Configuration change lost")
    require(entry["history"] == [p.key() for p in ctx.pairs if p.lane == "history"]
            and [p.key() for p in ctx.pairs if p.lane == "current"] ==
            ([entry["current"]] if entry["current"] else []), "Comparison assigned to wrong SKU")
    for pair in ctx.pairs:
        _verify_pair(pair, decisions[pair.key()], groups, counts)
    current = decisions.get(entry["current"], {})
    flags = set(current.get("actions", []))
    work = entry["scope"]
    tasks = set(work["tasks"])
    fields = set(entry["fields"])
    if ctx.holds or "hold" in flags:
        require(entry["status"] == "hold" and "review" in tasks, "Hold lost")
    elif not idx:
        require(entry["status"] == "new" and "five_groups" in tasks, "New item not planned")
    else:
        require(current and current["new"] == docs[-1].reference(), "Current document missing")
        require("five_groups" not in tasks, "Unnecessary rebuild")
        local = fields or flags - {"refresh_sources", "wording"}
        require(entry["status"] == ("local_review" if local else "reuse"), "Wrong reuse boundary")
    expected = set()
    if "hold" in flags or ctx.holds:
        expected.add("review")
    elif not idx:
        expected.add("five_groups")
    if rec.remap or "refresh_sources" in flags:
        expected.add("provenance")
    if "emphasis" in flags:
        expected.update(("competitor_activity", "positioning"))
    if "verify_citations" in flags:
        expected.add("citation_review")
    if fields & DATES:
        expected.add("emergence")
    if fields - DATES:
        expected.update(("segment_eligibility", "configuration"))
    if fields - DATES or flags & {"check_limits", "comparison"}:
        expected.update(("evidence", "comparisons"))
    if "value_review" in flags:
        expected.update(("profile_links", "drivers", "battlefields", "roles", "comparisons"))
    require(tasks == expected, "Unjustified or missing downstream work")
    edges, reasons, factors = [], [], set()
    topic = bool(tasks & {"segment_eligibility", "roles", "emergence"} and idx)
    if idx:
        if tasks & {"competitor_activity", "comparisons", "segment_eligibility"}:
            edges = [["out", k] for k in idx["outgoing"]] + [["in", k] for k in idx["incoming"]]
        slots = ctx.facts["source_slots"]
        for h, value in idx["reasons"].items():
            if any(slots[ref.partition(".")[0]]["slot"] in current.get("review_old", []) for ref in value["refs"]):
                reasons.append(h)
                factors.update(value["factors"])
    require(work["directions"] == edges and work["reasons"] == sorted(reasons)
            and work["factors"] == sorted(factors) and work["topics"] == (idx["topics"] if topic else [])
            and work["market"] == (idx["market"] if topic else None), "Impact outside affected dependencies")
    counts[entry["status"]] += 1
    counts["remapped"] += len(rec.remap)
    counts["legacy_affected"] += bool(rec.legacy)
    counts["tag_changes"] += sum(kind == "tag" for _, kind in entry["prior_changes"])
    counts["directions"] += len(edges)


def verify(contexts, groups, plan):
    require(plan["mode"] == "plan_only" and plan["products"].keys() == contexts.keys()
            and plan["comparisons"].keys() == {p.key() for c in contexts.values() for p in c.pairs},
            "Plan scope changed")
    counts = Counter()
    for s, ctx in contexts.items():
        _verify_product(ctx, plan["products"][s], plan["comparisons"], groups, counts)
    return dict(counts)
