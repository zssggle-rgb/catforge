"""Read sealed membership and original passages independently of the decision reader."""
from collections import defaultdict
import re
from unicodedata import normalize

from check_sku_evidence import _evidence, require
from check_evidence_scope import expected as from_intake


def check_sources(product, profile, doc, dictionary, drivers):
    sku = product["sku"]
    require(doc["identity"]["sku"] == profile["identity"]["sku"] == sku and
            doc["source_sha256"] == profile["source_sha256"], "原始产品或版本不符")
    raw, group = doc["provenance"], doc["groups"]["reasons"]
    denied = raw["pending"]
    conflicts = profile.get("conflicts", [])
    withheld = {c["field"] for c in conflicts}
    disputed = {c["evidence_id"] for c in conflicts}
    sources = product["sources"]
    scope = from_intake(doc, conflicts) if "facts" in doc["groups"] else None
    quarantine = raw["unresolved"] or raw["source_conflicts"]
    if scope:
        withheld.update(scope.fields)
        quarantine = scope.quarantine
    if quarantine:
        require(not sources, "未定位冲突仍有资料")
        return
    invalid_scope = any(not re.fullmatch(r"[RSH][0-9]+|position", k) for k in denied)
    params = {}
    for ref, item in profile["parameters"].items():
        spec = dictionary.get(item["field"], {})
        if (ref not in withheld and spec.get("status") == "已确认" and spec.get("label") and
                item["raw"] is not None and str(item["raw"]).strip() not in ("", "-")):
            params[item["evidence_id"]] = (item["field"], spec["label"], str(item["raw"]), spec.get("boundary"))
    actual = {s["evidence_id"]: (s["field"], s["label"], s["value"], s["boundary"])
              for s in sources if s["kind"] == "parameter"}
    require(actual == params, "已确认登记项遗漏、改值或说明漂移")

    expected = defaultdict(dict)
    for key, row in profile["demand"].items():
        local = key.split("/")[-1]
        if local in denied:
            continue
        for point, edge in row.get("response", {}).get("edges", {}).items():
            if (point in denied or point not in profile["points"] or edge["role"] != "直接回应" or
                    local + "/" + point in profile.get("held_links", {})):
                continue
            for ref, (eid, text, reasons) in _evidence(profile, key, point).items():
                allowed = {h for h in reasons if h not in denied and h not in group["view"]["disagreements"]
                           and point in group["value"]["whole"][h]["points"]
                           and point not in raw["removed_support"].get(h, ())}
                if scope:
                    allowed = {h for h in reasons if scope.paths.get((h, local, point, ref)) == (eid, text)}
                if allowed and eid not in disputed and not invalid_scope:
                    expected[eid + "/" + ref][key, point] = (text, allowed)
    claims = {s["evidence_id"]: s for s in sources if s["kind"] == "claim"}
    require(len(claims) + len(actual) == len(sources) and claims.keys() == expected.keys(), "卖点原文增加、重复或遗漏")
    for eid, source in claims.items():
        links = source["links"]
        require({(v["standard"], v["point"]) for v in links} == expected[eid].keys() and
                len(links) == len(expected[eid]), "卖点与购买问题错配")
        for link in links:
            key, code = link["standard"], link["point"]
            text, allowed = expected[eid][key, code]
            point = profile["points"][code]
            fields = {profile["parameters"][p]["field"] for p in point["parameters"] if p in profile["parameters"]}
            standard = profile["standards"][key]
            require(text == source["value"] and allowed == set(link["reasons"]) and link["label"] == point["name"] and
                    fields == set(link["parameters"]) and set(link["axes"]) == drivers.keys() & set(standard["codes"])
                    and link["concern"] == (profile["demand"][key]["need"].get("concern") or standard["question"]),
                    "原文、支撑、配置或价值方向漂移")
        require(source["label"] in {profile["points"][v["point"]]["name"] for v in links}, "卖点名称漂移")


def _specific(codes, text, names):
    if len(codes) <= 1:
        return set(codes)
    actual = normalize("NFKC", text).lower()
    matches = set()
    for code in codes:
        title = normalize("NFKC", names.get(code, "")).lower()
        if any((x or y) in actual for x,y in re.findall(r"(?=([\u3400-\u9fff]{3}))|([a-z]{4,})", title)):
            matches.add(code)
    return matches if len(matches) == 1 else set()


def compatible_units(a, b):
    def units(text):
        return set(re.findall(r"\d+(?:\.\d+)?\s*([a-z°%]+|[\u3400-\u9fff]{1,2})",
                              normalize("NFKC", text).lower()))
    x, y = units(a), units(b)
    return not x or not y or bool(x & y)


def quote_axes(profile, ref, names):
    """Recover axes through direct, non-held source intersections, never from submitted labels."""
    result = set()
    for key, row in profile["demand"].items():
        for code, edge in row.get("response", {}).get("edges", {}).items():
            if (edge["role"] == "直接回应" and key.split("/")[-1]+"/"+code not in profile.get("held_links", {})
                    and code in profile["points"] and ref in _evidence(profile, key, code)):
                axis = set(profile["standards"][key]["codes"])
                result.update(_specific(axis, profile["passages"][ref]["text"], names))
    return result


def check_pair(inputs, decision, report=None):
    """Check completeness in both directions, including unmatched benefits and field evidence."""
    sku, peer = decision["scope"]["sku"], decision["selected"]["sku"]
    pair = decision.get("valueComparison")
    if sku == peer:
        require(pair is None, "观察动作捏造了对手")
        return
    require(pair and (pair["schema"], pair["sku"], pair["peer"], pair["edition"]) ==
            ("value-comparison-v1", sku, peer, inputs["edition"]), "对照对象或图版不符")
    by_axis, by_point, params = defaultdict(set), defaultdict(set), defaultdict(list)
    linked, source, points, direct = set(), {}, {}, defaultdict(set)
    for p in inputs["products"]:
        for row in p["sources"]:
            key = "V" + str(len(source)+1)
            source[key] = row
            s = p["sku"]
            if s not in (sku, peer):
                continue
            if row["kind"] == "parameter":
                params[s, row["field"]].append(key)
            for link in row["links"]:
                linked.update(link["parameters"])
                points[s, link["point"]] = link["label"]
                by_point[s, link["point"]].add(key)
                for code in link["axes"]:
                    by_axis[s, code].add(key)
                    if code in _specific(link["axes"], row["value"], inputs["axes"]):
                        direct[s, code].add(key)
    axes = {code for s, code in by_axis if s == sku and (peer, code) in by_axis}
    require(len(pair["shared"]) == len(axes) and {r["code"] for r in pair["shared"]} == axes,
            "共同价值方向遗漏或误配")
    for row in pair["shared"]:
        k = row["code"]
        require(inputs["axes"][k] == row["name"] and sorted(by_axis[sku, k]) == row["left"]
                and sorted(by_axis[peer, k]) == row["right"], "共同价值未绑定双方同题原文")
        eligible = {(a,b) for a in direct[sku,k] for b in direct[peer,k]
                    if compatible_units(source[a]["value"], source[b]["value"])}
        example = row["example"]
        require(tuple(example) in eligible if example else not eligible, "示例错题或漏掉可比较原文")
        if report is not None:
            detail = " / ".join(source[v]["value"] for v in example) if example else " / ".join(
                "、".join(sorted({source[v]["value"] for v in row[side]})) for side in ("left","right"))
            if not example:
                require("分项待核" in report, "复合标准未经核对")
            require(row["name"]+"　"+detail in report, "展示与同题证据不符")
    if decision["quotes"]:
        a, b = decision["quotes"]
        require(any(a["id"] in direct[sku,k] and b["id"] in direct[peer,k] for k in axes)
                and all(source[q["id"]]["evidence_id"] == q["evidence_id"] for q in [a,b]), "引文未进入同题比较")
    for side, s in (("left", sku), ("right", peer)):
        for row in pair[side]:
            refs = by_point.get((s, row["point"]))
            require(refs and sorted(refs) == row["refs"] and row["label"] == points[s, row["point"]],
                    "单方价值依据错配")
            if report is not None:
                require(any(row["label"]+"（"+source[v]["value"]+"）" in report for v in refs), "单方利益未展示")
        unique = {point for (who, point), ids in by_point.items() if who == s and not any(
            axes.intersection(v["axes"]) for k in ids for v in source[k]["links"] if v["point"] == point)}
        require({r["point"] for r in pair[side]} == unique and len(pair[side]) == len(unique), "单方利益遗漏或越界")
    fields = {f for _, f in params}
    require(len(fields) == len(pair["fields"]) and {f["field"] for f in pair["fields"]} == fields, "登记项遗漏")
    for item in pair["fields"]:
        key = item["field"]
        for side, s in (("left", sku), ("right", peer)):
            candidates = params[s, key]
            require(item[side] == (candidates[0] if len(candidates) == 1 else None), "登记项混款或强补未知")
        require(item["linked"] == (key in linked), "登记项与利益关系不符")
        if report is not None and item["linked"] and item["left"] and item["right"]:
            x,y = source[item["left"]],source[item["right"]]
            require(x["label"]+"　"+x["value"]+" / "+y["value"] in report, "登记项未按原值展示")
    # Reconstruct the cross-label cues without trusting the list sent by the reader.
    words, topics = {}, {}
    for p, label in points.items():
        raw = " ".join(normalize("NFKC", source[v]["value"]).lower() for v in by_point[p])
        words[p] = {x or y for x, y in re.findall(r"(?=([\u3400-\u9fff]{3}))|([a-z]{4,})",
                                                  normalize("NFKC", label).lower()) if (x or y) in raw}
        topics[p] = {code for v in by_point[p] for link in source[v]["links"]
                     if link["point"] == p[1] for code in link["axes"]}
    cues = {(a[1], b[1]) for a in points if a[0] == sku for b in points if b[0] == peer
            and words[a] & words[b] and not topics[a] & topics[b]}
    require(cues == {(r["left"],r["right"]) for r in pair["recheck"]} and len(cues) == len(pair["recheck"]),
            "跨标签线索遗漏或错配")
    for hint in pair["recheck"]:
        a, b = (sku, hint["left"]), (peer, hint["right"])
        require(hint["labels"] == [points[a], points[b]], "跨标签线索串款")
        if report is not None:
            require(" / ".join(hint["labels"]) in report, "跨标签线索未展示")


def _items(pair, sources):
    """Enumerate only rows already checked against both products by check_pair."""
    items = {}
    n = defaultdict(int)

    def put(group, title, ids):
        n[group] += 1
        key = group + str(n[group])
        items[key] = (ids, title+"（"+" / ".join(sources[v]["value"] for v in ids)+"）")

    for topic in pair["shared"]:
        if topic["example"]:
            put("C", topic["name"], topic["example"])
    for field in pair["fields"]:
        a, b = field["left"], field["right"]
        if a and b:
            group = "S" if sources[a]["value"] == sources[b]["value"] else "D"
            put(group, sources[a]["label"], [a, b])
    for side, group in (("left", "A"), ("right", "B")):
        for item in pair[side]:
            put(group, item["label"], [min(item["refs"], key=lambda v: (
                -len(sources[v]["value"]), sources[v]["evidence_id"]))])
    return items


def check_review_evidence(inputs, decision, report):
    """Cross-check the model's choice, the displayed basis and the opposing view."""
    sources = {"V"+str(i): value for i, value in enumerate(
        (s for p in inputs["products"] for s in p["sources"]), 1)}
    pair = decision.get("valueComparison")
    used = decision["final"]["basis"]
    items = _items(pair, sources) if pair else {}
    proof = decision["reasoning"]
    evidence = proof["evidence"] if proof else []
    require(used == [row["id"] for row in evidence] and len(used) == len(set(used)) <= 5,
            "裁决与交付的价值依据不一致")
    common = next((k for k in used if k.startswith("C")), None)
    require("C1" not in items or common, "忽略共同价值")
    require(decision["final"]["quotes"] == (items[common][0] if common in items else []),
            "裁决未引用所选共同价值")
    for row in evidence:
        require(items.get(row["id"]) == (row["refs"], row["text"]) and row["text"] in proof["text"]
                and row["text"] in report, "引用的利益或配置与实际证据不符")
    challenge, first = decision["challenge"], decision["diagnosis"]
    test, counter = challenge["test"], decision["objectionSource"]
    initial = next((r for r in decision["limits"] if r["id"] == first["support"]), None)
    require(initial is not None, "初判反查对象缺失")
    observation = initial["sku"] == decision["scope"]["sku"]
    tested_ref = challenge["ref"] if observation and test else first["support"]
    target = next((r for r in decision["limits"] if r["id"] == tested_ref), None)
    require(target, "反方没有对应的核查对象")
    if target["sku"] != decision["selected"]["sku"]:
        original = decision.get("testedComparison")
        check_pair(inputs, dict(scope=decision["scope"], selected=target, valueComparison=original, quotes=[]))
        items = _items(original, sources) if original else {}
    initial_basis = first["basis"]
    require(all(k in items for k in initial_basis), "初判依据超出该组")
    require(not observation or not initial_basis, "观察动作不引入产品对照")
    if "C1" in items and not observation:
        require(test and any(k.startswith("C") for k in initial_basis), "初判或反方未核对选购依据")
    if test is None:
        require(counter is None, "无反方依据却附加引文")
    else:
        require(counter and counter["ref"] == tested_ref and counter["id"] == test and
                items.get(test) == (counter["refs"], counter["text"]) and counter["text"] in report,
                "反方价值依据错配")
