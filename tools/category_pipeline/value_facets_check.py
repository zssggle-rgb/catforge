"""Check the evidence itself, not just the number of nonempty purchase purposes."""
from collections import defaultdict

from intake_check import require
from run import fingerprint


def _review(item, field, topic, axes, result, decisions):
    # Rebuild the shortlist from the original passages, independent of the proposal code.
    hrefs = {h: set(item["reasons"][h]["refs"]) for h in field["active"]}
    rrefs = {r: set(item["questions"].get(r, {}).get("refs", []))
             for h in hrefs for r in item["reasons"][h]["standards"]}
    options = []
    for code in sorted(axes):
        axis = axes[code]
        choices = {}
        for ref, original in item["passages"].items():
            quote = original["text"]
            matches = {term.casefold() for term in axis["terms"] if term.casefold() in quote.casefold()}
            if not matches:
                continue
            rank = (not any(ref in a for a in hrefs.values()), not any(ref in a for a in rrefs.values()),
                    -len(max(matches, key=len)), -len(matches), ref)
            choices[quote] = min(choices.get(quote, rank), rank)
        for *_, ref in sorted(choices.values())[:2]:
            options.append(dict(axis=code, ref=ref))
    payload = [[axes[o["axis"]]["name"], item["passages"][o["ref"]]["text"]] for o in options]
    key = fingerprint([topic, payload])
    require(options == result["proposals"] and key == result["request"], "反查候选遗漏或原文错位")
    picks = decisions.get(key)
    require(picks is None or (isinstance(picks, list) and all(type(i) is int and 0 < i <= len(options)
            for i in picks) and picks == sorted(set(picks))), "复核编号不合法")
    expected = {}
    for i, entry in enumerate(options, 1):
        if i in (picks or []):
            expected.setdefault(entry["axis"], entry["ref"])
    state = "supported" if expected else "not_supported" if picks == [] else "unresolved" if options else "no_match"
    require(result["state"] == state and result["paths"].keys() == expected.keys(), "遗漏、误增或未知升级")
    for code, ref in expected.items():
        hids = sorted(h for h, refs in hrefs.items() if ref in refs)
        rids = sorted(r for r, refs in rrefs.items() if ref in refs)
        joint = any(set(item["reasons"][h]["standards"]).intersection(rids) for h in hids)
        grade = "shared" if joint else "local" if hids or rids else "elsewhere"
        require(result["paths"][code] == dict(ref=ref, evidence_id=item["passages"][ref]["evidence_id"],
                reasons=hids, standards=rids, basis=grade), "利益错接其他对象、理由或证据")
    return key if options else None


def verify(graph, data, decisions, counts):
    view = graph["benefits"]
    axes, products = view["catalogue"], view["products"]
    require(axes == decisions["catalogue"] and set(products) == set(graph["products"])
            and set(view) == {"catalogue", "products", "by_axis", "pairs"}, "目录或产品缺失")
    topics, used = defaultdict(dict), {c: [] for c in axes}
    for c, axis in axes.items():
        q = axis["topic"]
        require(c == "VF-" + fingerprint([data["scope"], q, axis["name"]])[:20]
                and axis["name"].strip() and axis["terms"] and all(t.strip() for t in axis["terms"])
                and set(axis) == {"topic", "name", "terms"}, "比较方面跨范围或空白")
        topics[q][c] = axis
    require(topics.keys() == data["topics"].keys(), "比较目录不完整")
    reviewed, pairs = set(), {}
    counts["axes"] = len(axes)
    for s, item in sorted(graph["products"].items()):
        output = products[s]
        fields = output["fields"]
        require(output["local"] == data["local"][s] and set(output) == {"local", "fields", "reasons"}
                and fields.keys() == {q for q, f in item["fields"].items() if f["active"]}, "局部利益或用途丢失")
        reasons = set()
        for topic, row in fields.items():
            original = item["fields"][topic]
            require(set(row) == {"proposals", "request", "paths", "state"}, "分项越界")
            key = _review(item, original, topic, topics[topic], row, decisions["rows"])
            if key:
                reviewed.add(key)
            before = ("gap" if not original["paths"] else "direct" if any(
                p["basis"] == "standard" for p in original["paths"].values()) else "weak")
            counts[before + "_" + row["state"]] += 1
            counts["remaining"] += not (original["paths"] or row["paths"])
            for code, path in row["paths"].items():
                used[code].append(s)
                reasons.update(path["reasons"])
                counts["benefit_" + path["basis"]] += 1
        require(output["reasons"] == sorted(reasons), "整机购买理由重复或遗漏")
        counts["benefit_reasons"] += len(reasons)
        pairs[s] = {}
        for other in graph["pairs"][s]:
            right = products[other]["fields"]
            same = {q: sorted(c for c in fields[q]["paths"] if c in right[q]["paths"])
                    for q in fields.keys() & right.keys()}
            pairs[s][other] = {q: v for q, v in same.items() if v}
            counts["benefit_pairs"] += bool(pairs[s][other])
    require(view["pairs"] == pairs and view["by_axis"] == used and decisions["rows"].keys() == reviewed,
            "双端借证、反查不符或复核范围错")
