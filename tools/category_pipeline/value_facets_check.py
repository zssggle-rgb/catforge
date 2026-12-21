"""Check the evidence itself, not just the number of nonempty purchase purposes."""
from collections import defaultdict

from intake_check import require
from run import fingerprint


def _review(item, field, axes, result, topic, local, labels):
    # Rebuild the shortlist from the original passages, independent of the proposal code.
    hrefs = {h: set(item["reasons"][h]["refs"]) for h in field["active"]}
    rrefs = {r: set(item["questions"].get(r, {}).get("refs", []))
             for h in hrefs for r in item["reasons"][h]["standards"]}
    expected = {}
    # Verify object and outcome on the same quoted record, including omitted links.
    for code, axis in axes.items():
        choices = []
        for ref, original in item["passages"].items():
            quote = original["text"].casefold()
            terms = [term for term in axis["terms"] if term.casefold() in quote]
            if not terms or (axis["subjects"] and all(t.casefold() not in quote for t in axis["subjects"])):
                continue
            choices.append((not any(ref in a for a in hrefs.values()), not any(ref in a for a in rrefs.values()),
                            -len(max(terms, key=len)), -len(terms), ref))
        if choices:
            expected[code] = min(choices)[-1]
    require(result["paths"].keys().isdisjoint(result["leads"])
            and result["paths"].keys() | result["leads"].keys() == expected.keys(), "遗漏、误增或重复")
    inputs = {item["reasons"][h]["text"] for h in hrefs}
    for r in rrefs:
        if r in item["questions"]:
            inputs.add(item["questions"][r]["compare"])
            inputs.update(local.get(r, {}).get("benefits", []))
    title = topic["name"]
    segments = {title[i:k] for i in range(len(title)) for k in range(i + 2, len(title) + 1)}
    refs = set().union(*hrefs.values(), *rrefs.values())
    shared = {z: sorted(r for r in refs if z in item["passages"][r]["text"])
              for z in segments if any(z in t for t in inputs)}
    expected_notes = {z: hits for z, hits in shared.items() if hits
                      and not any(z != w and z in w and shared[w] for w in shared)}
    state = "supported" if result["paths"] else "review" if expected_notes or expected else "no_match"
    require(result["notes"] == expected_notes and result["state"] == state, "待核线索不符")
    for code, ref in expected.items():
        hids = sorted(h for h, refs in hrefs.items() if ref in refs)
        rids = sorted(r for r, refs in rrefs.items() if ref in refs)
        joint = any(set(item["reasons"][h]["standards"]).intersection(rids) for h in hids)
        grade = "shared" if joint else "local" if hids or rids else "elsewhere"
        quote = item["passages"][ref]
        context = [item["reasons"][h]["text"] for h in hids] + [item["questions"][r]["compare"] for r in rids]
        context.extend(t for r in rids for t in local.get(r, {}).get("benefits", []))
        words = [t for t in axes[code]["terms"] if t.casefold() in quote["text"].casefold()]
        overlap = [t for t in words if any(t.casefold() in x.casefold() for x in context)]
        attributes = [w for w in words if joint and w in topic["compare"] and w in axes[code]["name"]]
        anchor = max(overlap or attributes or words, key=len)
        title = axes[code]["name"]
        partial = any(t == anchor and t != title and t in title for t in labels)
        equivalent = joint and any(t.casefold() in x.casefold() for t in axes[code]["terms"] for x in context)
        supported = title in quote["text"] or (not partial and (overlap or attributes or equivalent))
        group = "paths" if (hids or rids) and supported else "leads"
        require(code in result[group] and result[group][code] == dict(ref=ref, evidence_id=quote["evidence_id"],
                reasons=hids, standards=rids, basis=grade, anchor=anchor),
                "利益错接其他对象、理由或证据")


def verify(graph, data, decisions, counts):
    view = graph["benefits"]
    axes, products = view["catalogue"], view["products"]
    require(axes == decisions["catalogue"] and set(products) == set(graph["products"])
            and set(view) == {"catalogue", "products", "by_axis", "pairs"}, "目录或产品缺失")
    topics, used = defaultdict(dict), {c: [] for c in axes}
    for c, axis in axes.items():
        q = axis["topic"]
        require(c == "VF-" + fingerprint([data["scope"], q, axis["name"]])[:20]
                and axis["name"].strip() and axis["terms"] and all(len(t.strip()) > 1 and not t.isdigit()
                for t in axis["terms"] + axis["subjects"])
                and set(axis) == {"topic", "name", "terms", "subjects"}, "比较方面跨范围或空白")
        topics[q][c] = axis
    require(topics.keys() <= data["topics"].keys()
            and decisions["pending"] == sorted(data["topics"].keys() - topics.keys()), "遗漏未决用途")
    counts["pending_topics"] = len(decisions["pending"])
    pairs = {}
    counts["axes"] = len(axes)
    for s, item in sorted(graph["products"].items()):
        output = products[s]
        fields = output["fields"]
        require(output["local"] == data["local"][s] and set(output) == {"local", "fields", "reasons"}
                and fields.keys() == {q for q, f in item["fields"].items() if f["active"]}, "局部利益或用途丢失")
        reasons = set()
        for topic, row in fields.items():
            original = item["fields"][topic]
            require(set(row) == {"paths", "leads", "notes", "state"}, "分项越界")
            _review(item, original, topics[topic], row, data["topics"][topic], data["local"][s],
                    {axis["name"] for axis in axes.values()})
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
            same = {q: sorted(c for c in fields[q]["paths"] if c in right[q]["paths"]
                              and fields[q]["paths"][c]["anchor"] == right[q]["paths"][c]["anchor"])
                    for q in fields.keys() & right.keys()}
            pairs[s][other] = {q: v for q, v in same.items() if v}
            counts["benefit_pairs"] += bool(pairs[s][other])
    require(view["pairs"] == pairs and view["by_axis"] == used,
            "双端借证、反查不符或复核范围错")
