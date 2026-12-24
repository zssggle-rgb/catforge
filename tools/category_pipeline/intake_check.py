"""Check the durable category readback against the pinned, unmodified five-group evidence."""
from collections import Counter
from hashlib import sha256
import json

from run import fingerprint

GROUPS = {"facts", "product", "demand", "links", "reasons"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_source(data, scope, row, entry):
    identity = {**scope, **{k: row[k] for k in ("sku", "model", "brand")}}
    require(data["pipeline"] == "compact-v2" and data["test_view"] is None
            and data["review_status"] == "candidate", "未知单款版本、状态或扰动结果")
    g = data["groups"]
    require(set(g) == GROUPS and set(entry["groups"]) == GROUPS and entry["state"] == data["state"]
            and data["state"] in ("complete", "partial") and not entry["blocked"], "单款组数或状态不符")
    facts, product = g["facts"]["value"], g["product"]["value"]
    require(facts["identity"] == data["identity"] == product["identity"] == identity, "跨款或快照不符")
    encoded = json.dumps(facts, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
    evidence = sha256(encoded.encode()).hexdigest()
    require(evidence == data["evidence_sha256"] == g["facts"]["sha256"] == product["evidence_sha256"]
            and row["evidence_sha256"] in (None, evidence), "单款原始证据摘要不符")
    require(fingerprint(g) == data["result_sha256"], "五组结果摘要不符")
    require(g["facts"]["unknown"] == facts["unknown"] and not data["audit"].get("omitted")
            and g["reasons"]["view"]["complete"] is (data["state"] == "complete"), "缺失或可用状态不符")


def _passages(facts, passages):
    slots, params, origins = facts["source_slots"], facts["parameters"], facts["origins"]
    require(slots.keys() | params.keys() == origins.keys() and not facts["unknown"].keys() & origins.keys(),
            "原始材料缺失或未知项混入")
    expected = set()
    for key, source in origins.items():
        item = slots[key] if key in slots else params[key]
        require(item["evidence_id"] and source["source_file_id"] == facts["identity"]["manifest"]
                and source["node"], "原始凭据缺失")
        if key in params:
            expected_state = "explicit_negative" if item["raw"] is False or item["raw"] == "否" else "recorded"
            require(source["raw_row_id"] == facts["identity"]["sku"] and source["field"] == item["field"]
                    and source["state"] == expected_state, "参数来源或否定状态不符")
            continue
        require(source["raw_row_id"] == item["row_id"] and source["anchors"], "卖点行号或原文缺失")
        for n, (field, i, j, quote) in enumerate(source["anchors"], 1):
            ref = f"{key}.{n}"
            require(0 <= i < j <= len(item[field]) and item[field][i:j] == quote
                    and passages[ref] == [key, quote], f"原文位置或引文不符 {ref}")
            expected.add(ref)
    require(expected == passages.keys(), "引文有增减")


def _responses(g, passages, sections, products, audit):
    product = g["product"]["value"]
    points = product["points"]
    facts = g["facts"]["value"]
    slots = facts["source_slots"]
    dirs = g["demand"]["value"]["directions"]
    links = g["links"]["value"]
    rows = links["rows"]
    reverse = {s: {} for s in points}
    audiences = {k: {} for k, v in slots.items() if v["kind"] == "audience_text"}
    audience_refs = {k: [] for k in audiences}
    require(dirs.keys() == rows.keys() and points.keys() == products.keys(), "产品或需求遗漏")
    require(set(product["position"]["refs"]) <= passages.keys(), "定位原文缺失")
    for s, point in points.items():
        basis = point["basis"]
        require(basis and all(set(point[k]) <= passages.keys() for k in
                              ("basis", "lead", "technology", "function", "performance"))
                and set(point["parameters"]) <= facts["parameters"].keys()
                and point["links"].keys() <= set(point["parameters"]), f"产品引用越界 {s}")
        for param, role in point["links"].items():
            binding = product["bindings"][param]
            require(binding["anchor"] in basis and binding["scope"] == role == "同属性"
                    and facts["origins"][param]["state"] == "recorded", "参数关系失配")
        require(products[s] == [point["name"], point["benefit"], [passages[k][1] for k in basis]], "利益错位")
    for field, name in (("tasks", "task"), ("scenes", "scene"), ("criteria", "concern")):
        require(sections[field].keys() == {r for r, q in dirs.items() if q[name]}, "需求维度遗漏或臆补")
    for r, q in dirs.items():
        row = rows[r]
        require(q["refs"] and set(q["refs"]) <= passages.keys() and q["compare"] == row["standard"]
                and q["scene"] == row["context"], f"选择标准或场景错位 {r}")
        direct = {}
        for s, edge in row["edges"].items():
            pair = r + "/" + s
            anchors = set(edge["anchors"])
            role = edge["role"]
            require(s in points and pair not in links["held"] and anchors <= passages.keys()
                    and role in ("直接回应", "比较前提", "补充依据"), "关联无效或待核项混入")
            reverse[s][r] = role
            if role == "直接回应":
                basis = set(points[s]["basis"])
                if edge["origin"] == "定向复验":
                    require(audit["votes"].get(pair) == "OK" and audit["options"][pair]["agreed"]
                            and audit["boundary"][r] == "OK", "定向复验未通过")
                    basis.update(audit["options"][pair]["anchors"])
                refs = set(q["refs"])
                require(anchors & basis and anchors & refs and anchors <= basis | refs, "直接回应缺少双方证据")
                direct[pair] = [points[s]["name"], q["compare"]]
        for s, ids in row["supplemental"].items():
            require(s in points and ids and set(ids) <= passages.keys(), "补充依据越界")
        require(row["state"] == ("有厂家依据" if direct else "未核实"), "回应状态与直接证据不一致")
        for ref in q["audience"]:
            slot, text = passages[ref]
            audience_refs[slot].append([r, ref, text])
            audiences[slot].update(direct)
        for field, name in (("tasks", "task"), ("scenes", "scene"), ("criteria", "concern")):
            if q[name]:
                text, question, evidence, context, support = sections[field][r]
                require((text, question) == (q[name], q["question"]) and support == direct
                        and evidence == [passages[k][1] for k in q["refs"]]
                        and context == [question, q["compare"], row["state"]], "品类输入证据或问题错位")
    require(audiences == {k: x[-1] for k, x in sections["audiences"].items()}, "客群漏挂或扩大")
    require(audience_refs == {k: x[3] for k, x in sections["audiences"].items()}, "客群引文错位")
    require(reverse == links["reverse"], "两画像正反向关系不一致")
    require(set(g["links"]["unpaired"]) == {r for r in rows if rows[r]["state"] == "未核实"}, "待核方向遗漏")
    for alias, target in links["aliases"].items():
        require(alias != target and target not in links["aliases"] and rows[alias]["edges"] == rows[target]["edges"]
                and all(dirs[alias][k] == dirs[target][k] for k in ("compare", "scene"))
                and set(dirs[alias]["refs"]) == set(dirs[target]["refs"]), "选择标准别名错连")
    return {s: {r for r, role in entries.items() if role == "直接回应" and r not in links["aliases"]}
            for s, entries in reverse.items()}


def _whole(g, reverse, linked):
    points = g["product"]["value"]["points"]
    final = g["reasons"]["value"]
    detail, whole, drivers = final["reasons"], final["whole"], final["drivers"]
    for key, role in (("primary", "核心"), ("other", "重要"), ("supporting", "辅助")):
        require(g["reasons"]["view"][key] == {k: v for k, v in whole.items() if v["role"] == role},
                "整机理由主次不符")
    require(len(detail) == len(points) and {x["point"] for x in detail.values()} == points.keys(), "逐项利益遗漏")
    for item in detail.values():
        s = item["point"]
        require(item["text"] == points[s]["benefit"] and item["sources"] == points[s]["basis"]
                and set(item["standards"]) == linked[s], "单项理由错位")
    expected, support = {s: set() for s in points}, {}
    for h, item in whole.items():
        picks = item["points"]
        require(picks and [detail[k]["point"] for k in item["details"]] == picks
                and set(item["sources"]) == {k for s in picks for k in points[s]["basis"]}
                and set(item["standards"]) == {r for s in picks for r in linked[s]}, "整机理由支撑错位")
        for s in picks:
            expected[s].add(h)
            for r in linked[s]:
                support.setdefault(r, {}).setdefault(h, set()).add(s)
    require({s: set(ids) for s, ids in reverse.items()} == expected and drivers.keys() == support.keys(),
            "整机反查或候选范围错位")
    for r, d in drivers.items():
        row = g["links"]["value"]["rows"][r]
        members = {s for ids in support[r].values() for s in ids}
        require(d["criterion"] == row["standard"] and set(d["reasons"]) == support[r].keys()
                and set(d["points"]) == members
                and set(d["anchors"]) == {k for s in members for k in row["edges"][s]["anchors"]},
                "候选因素扩大、缩减或错连")


def check(source, doc, checksum):
    from semantic import material
    g = source["groups"]
    require(doc["identity"] == source["identity"] and fingerprint(doc["groups"]) == source["result_sha256"]
            and doc["source_sha256"] == checksum and doc["provenance"]["audit_sha256"] == fingerprint(source["audit"])
            and all(doc["provenance"][k] == v for k, v in source.items() if k not in ("identity", "groups", "audit")),
            "接入改写原件或审核状态")
    f, p, d, links, reasons = (g[k]["value"] for k in ("facts", "product", "demand", "links", "reasons"))
    require(not source["pending"].keys() & (p["points"].keys() | d["directions"].keys() | reasons["whole"].keys()),
            "被隔离项流入可用结果")
    _passages(f, doc["passages"])
    conflicts = doc["provenance"]["source_conflicts"]
    refs = doc["passages"].keys() | f["parameters"].keys()
    require(conflicts == source["audit"]["conflicts"] and all(a in refs and b in refs for a, b in conflicts),
            "资料待核对丢失或跨款")
    sections, products = material(doc)
    linked = _responses(g, doc["passages"], sections, products, source["audit"])
    _whole(g, doc["point_whole"], linked)
    counts = Counter({key: len(val) for key, val in sections.items()})
    counts.update(slots=len(f["source_slots"]), selling=sum(x["kind"] == "selling_point"
                  for x in f["source_slots"].values()), parameters=len(f["parameters"]), unknown=len(f["unknown"]),
                  passages=len(doc["passages"]), points=len(products), directions=len(d["directions"]),
                  audience_refs=sum(bool(q["audience"]) for q in d["directions"].values()),
                  direct=sum(e["role"] == "直接回应" for row in links["rows"].values() for e in row["edges"].values()),
                  supplemental=sum(len(x["supplemental"]) for x in links["rows"].values()),
                  held=len(links["held"]), unpaired=len(g["links"]["unpaired"]),
                  source_conflicts=len(conflicts), pending=len(source["pending"]),
                  whole=len(reasons["whole"]), drivers=len(reasons["drivers"]),
                  whole_standards=sum(len(x["standards"]) for x in reasons["whole"].values()))
    return dict(counts)
