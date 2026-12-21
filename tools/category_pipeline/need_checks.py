"""Read back candidate needs from the sealed SKU records, independently of induction."""
from collections import Counter, defaultdict

from intake_check import require
from run import fingerprint


DIMENSIONS = ("audiences", "tasks", "scenes", "concerns", "standards")


def _codes(values, key):
    require(isinstance(values, list) and all(isinstance(v, str) and v.strip() for v in values)
            and values == sorted(set(values)), f"目录归属重复、乱序或为空值 {key}")
    return values


def _claims(sku, slots, passages, cc):
    """Only match exact passages. A matching claim does not establish a response."""
    by_ref = defaultdict(list)
    for slot, source in slots.items():
        if source["kind"] != "selling_point":
            continue
        key = sku + "/" + slot
        item = cc["slots"][key]
        require(item["evidence_id"] == source["evidence_id"], f"卖点证据错位 {key}")
        for pos, claim in enumerate(item["decision"]["claims"]):
            ref = slot + "." + claim["ref"]
            require(ref in passages and passages[ref][0] == slot, f"卖点引用越界 {key}")
            by_ref[ref].append((key, pos))
    return by_ref


def _response(key, item, question, row, points, passages, claims, counts):
    require(item["source"] == question and item["links"] == row
            and question["compare"] == row["standard"] and question["scene"] == row["context"],
            f"购买问题、标准或关联变更 {key}")
    refs = set(question["refs"])
    require(refs and refs <= passages.keys(), f"问题引文越界 {key}")
    direct = 0
    for point, edge in row["edges"].items():
        anchors = set(edge["anchors"])
        require(point in points and anchors <= passages.keys()
                and edge["role"] in ("直接回应", "比较前提", "补充依据"), f"产品或证据越界 {key}")
        if edge["role"] == "直接回应":
            require(anchors & refs, f"直接回应缺少问题依据 {key}")
            direct += 1
    require(row["state"] == ("有厂家依据" if direct else "未核实"), f"待核状态与回应不符 {key}")
    matches = defaultdict(list)
    for ref in refs:
        for slot, pos in claims.get(ref, ()):
            matches[slot].append(pos)
    expected = {slot: sorted(indices) for slot, indices in matches.items()}
    require(item["claims"] == expected and all(type(i) is int for ids in item["claims"].values() for i in ids),
            f"同片段卖点漏挂或错挂 {key}")
    counts.update(direct=direct, unpaired=int(not direct), claim_refs=sum(map(len, expected.values())))


def _product(doc, graph, cc, assignments, counts):
    identity = doc["identity"]
    sku = identity["sku"]
    product = graph["products"][sku]
    require(product["identity"] == identity and product["source_sha256"] == doc["source_sha256"],
            f"机型或材料摘要不符 {sku}")
    groups, passages = doc["groups"], doc["passages"]
    slots = groups["facts"]["value"]["source_slots"]
    audiences = product["audiences"]
    require(audiences.keys() == {k for k, v in slots.items() if v["kind"] == "audience_text"},
            f"客群原栏遗漏或增补 {sku}")
    for slot, item in audiences.items():
        key = sku + "/" + slot
        require(item["source"] == slots[slot], f"客群原文变更 {key}")
        assignments[key] = {"audiences": _codes(item["codes"], key)}
        quotes = item["quotes"]
        raw = slots[slot]["description"] or slots[slot]["title"]
        require(quotes.keys() == set(item["codes"]) and all(
            isinstance(t, str) and t.strip() and t in raw for t in quotes.values()), f"客群依据缺失或越界 {key}")
    claims = _claims(sku, slots, passages, cc)
    points = groups["product"]["value"]["points"]
    directions = groups["demand"]["value"]["directions"]
    rows = groups["links"]["value"]["rows"]
    reasons = groups["reasons"]["value"]
    drivers = reasons["drivers"]
    benefits = product["benefits"]
    require(benefits.keys() == points.keys(), f"产品利益增减 {sku}")
    for s, point in points.items():
        expected = sorted(sku + "/" + r for r, row in rows.items()
                          if row["edges"].get(s, {}).get("role") == "直接回应")
        require(benefits[s] == dict(source=point, questions=expected), f"产品利益原文或问题错位 {sku}/{s}")
        counts.update(benefits=1, supply_only=int(not expected))
    require(directions.keys() == rows.keys() and drivers.keys() <= directions.keys(), f"购买问题有增减 {sku}")
    whole = defaultdict(set)
    for reason, value in reasons["whole"].items():
        for r in value["standards"]:
            require(r in directions, f"整机理由引用越界 {sku}/{reason}")
            whole[r].add(reason)
    for r, question in directions.items():
        key = sku + "/" + r
        item = graph["questions"][key]
        _response(key, item, question, rows[r], points, passages, claims, counts)
        require(item["whole"] == sorted(whole[r]) and item["driver"] == drivers.get(r),
                f"整机理由或候选因素错位 {key}")
        codes = item["codes"]
        require(codes.keys() == set(DIMENSIONS), f"需求维度有增减 {key}")
        for dim, values in codes.items():
            _codes(values, key)
        eligible = set()
        for ref in question["audience"]:
            slot = passages[ref][0]
            require(slot in audiences and ref.startswith(slot + "."), f"客群引文错位 {key}")
            eligible.update(c for c, t in audiences[slot]["quotes"].items() if t in passages[ref][1])
        require(set(codes["audiences"]) <= eligible, f"无依据扩大客群 {key}")
        require(question["scene"] or not codes["scenes"], f"缺失场景被补写 {key}")
        assignments[key] = codes
    counts.update(audience_slots=len(audiences), drivers=len(drivers), questions=len(directions))


def _catalogue(graph, assignments, counts):
    scope, catalogue = graph["scope"], graph["catalogue"]
    require(catalogue.keys() == set(DIMENSIONS), "目录维度有增减")
    for dim, nodes in catalogue.items():
        members, questions = defaultdict(set), defaultdict(set)
        for key, row in assignments.items():
            is_question = key in graph["questions"]
            for code in row.get(dim, ()):
                if is_question:
                    questions[code].add(key)
                    if dim == "audiences":
                        continue  # Audience members are source slots, even for linked questions.
                members[code].add(key)
        require(nodes.keys() == members.keys(), f"孤立或遗漏的目录项 {dim}")
        for code, node in nodes.items():
            name = node["name"]
            expected = "ND-" + fingerprint([scope["project_id"], scope["category_code"], dim, name])[:20]
            require(isinstance(name, str) and name.strip() and code == expected, f"名称或编号错误 {code}")
            skus = {key.split("/", 1)[0] for key in members[code]}
            brands = {graph["products"][sku]["identity"]["brand"] for sku in skus}
            require(node["members"] == sorted(members[code]) and node["questions"] == sorted(questions[code])
                    and node["skus"] == sorted(skus) and node["brands"] == sorted(brands),
                    f"目录成员、问题或覆盖范围错误 {code}")
        counts[dim] = len(nodes)


def _review(audit, graph, assignments):
    require(audit["products"] == sorted(graph["products"]) and audit["reviewed"] == sorted(graph["questions"])
            and isinstance(audit["decisions"], list), "复核清单不完整")
    seen = set()
    for decision in audit["decisions"]:
        key, dim, action = decision["key"], decision["dim"], decision["action"]
        require((key, dim) not in seen and dim in assignments.get(key, {})
                and action in ("hold", "remove", "replace", "add"), f"复核决定重复或越界 {key}")
        seen.add((key, dim))
        before, after = _codes(decision["before"], key), decision["after"]
        require(after == assignments[key][dim], f"复核决定与落图不一致 {key}")
        if action in ("hold", "remove"):
            require(set(after) <= set(before), f"待核或删除决定扩大归属 {key}")


def verify(graph, audit, docs, cc, scope):
    """Verify projections and coverage without inferring absent demand or forcing group sizes."""
    require(graph["schema"] == "category-needs-v1" and graph["scope"] == cc["scope"] == scope
            and graph["review_status"] == "candidate" and isinstance(graph["confidence"], str)
            and graph["confidence"].strip(), "品类、快照、审批状态或置信说明不符")
    skus, assignments, counts = set(), {}, Counter()
    for doc in docs:
        identity = doc["identity"]
        sku = identity["sku"]
        require(sku not in skus and all(identity[k] == v for k, v in scope.items()), f"重复或跨范围机型 {sku}")
        skus.add(sku)
        _product(doc, graph, cc, assignments, counts)
    require(skus and skus == graph["products"].keys() and counts["questions"] == len(graph["questions"]),
            "机型或购买问题增减")
    _catalogue(graph, assignments, counts)
    _review(audit, graph, assignments)
    counts.update(skus=len(skus), decisions=len(audit["decisions"]))
    return dict(counts)
