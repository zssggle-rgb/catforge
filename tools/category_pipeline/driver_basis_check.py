"""Check the evidence directory from the signed input, without reading generator decisions."""
from collections import Counter, defaultdict

from intake import require


def _profile(p, s, data, counts):
    n = data["facts"]["index"][s]
    doc = data["docs"][s]
    src = data["ground"]["products"][s]
    require(doc["identity"] == n["identity"] == src["identity"] and n["identity"]["sku"] == s
            and doc["source_sha256"] == src["source_sha256"] == n["source_sha256"], "来源错款")
    groups = {k: v["value"] for k, v in doc["groups"].items()}
    slots = groups["facts"]["source_slots"]
    own = {k: v for k, v in slots.items() if v["kind"] != "audience_text"}
    audience = {k: v for k, v in slots.items() if k not in own}
    product = groups["product"]
    expected = dict(n, points=product["points"], position=product["position"], sources=own,
                    audiences=audience, held_links=groups["links"]["held"])
    require(set(p) == set(expected) | {"demand", "cards", "unassigned", "claim_context"}
            and all(p[k] == v for k, v in expected.items()), "画像、来源、冲突或状态变化")
    for ref, v in n["passages"].items():
        slot = own.get(v["slot"])
        require(slot and v["evidence_id"] and v["evidence_id"] == slot["evidence_id"]
                and v["text"].strip() and list(doc["passages"][ref]) == [v["slot"], v["text"]], "引文串款或失真")
    require(set(p["demand"]) == set(n["standards"]) ==
            {s + "/" + k for k in groups["demand"]["directions"]}, "选择标准缺漏")
    by_factor = defaultdict(set)
    for key, need in groups["demand"]["directions"].items():
        sid = s + "/" + key
        answer = groups["links"]["rows"].get(key)
        std = n["standards"][sid]
        require(p["demand"][sid] == dict(need=need, response=answer)
                and std["question"] == need["question"] and std["compare"] == need["compare"]
                and set(std["refs"]) == set(need["refs"]) <= n["passages"].keys(), "标准原文错配")
        for point, edge in (answer or {}).get("edges", {}).items():
            require(point in p["points"] and set(edge["anchors"]) <= n["passages"].keys(), "回应缺少本款锚点")
        for k in std["codes"]:
            by_factor[k].add(sid)
    for item in p["points"].values():
        for key in ("technology", "function", "performance", "basis", "lead"):
            require(set(item[key]) <= n["passages"].keys(), "产品证据错位")
    require(p["cards"].keys() == src["factors"].keys() <= data["facts"]["drivers"].keys()
            and by_factor.keys() <= p["cards"].keys(), "驱动因素缺失或越界")
    linked = set()
    refs = {r for v in src["factors"].values() for r in v["claims"]}
    require(p["claim_context"].keys() == refs, "卖点反查遗漏")
    for ref in refs:
        codes = sorted(k for k, v in src["factors"].items() if ref in v["claims"])
        points = {}
        for k, v in p["points"].items():
            roles = [r for r in ("basis", "technology", "function", "performance") if ref in v[r]]
            if roles:
                points[k] = roles
        require(p["claim_context"][ref] == dict(factors=codes, points=points), "卖点共用或归属错误")
        counts["shared_claim_refs"] += int(len(codes) > 1)
    for k, card in p["cards"].items():
        base = src["factors"][k]
        paths = {q: v["paths"][k] for q, v in n["fields"].items() if k in v["paths"]}
        held = sorted(q for q, v in n["fields"].items() if k in v["held"])
        reasons = {h: [r for r in v["standards"] if r in by_factor[k]] for h, v in n["reasons"].items()}
        bridge = {h: ids for h, ids in reasons.items() if ids}
        linked.update(bridge)
        require(sorted(by_factor[k]) == sorted(base["standards"]) and set(base["claims"]) <= n["passages"].keys()
                and card == dict(standards=sorted(by_factor[k]), reasons=bridge, claim_leads=sorted(base["claims"]),
                                 paths=paths, held=held), "因素引用越界、待核提升或漏证")
        counts["standard_cards" if by_factor[k] else "claim_only_cards"] += 1
        if not by_factor[k] and base["claims"]:
            counts["only_shared_leads"] += int(all(len(p["claim_context"][r]["factors"]) > 1 for r in base["claims"]))
        counts["outside_paths"] += int(not paths)
    for q, field in n["fields"].items():
        require((field["paths"].keys() | set(field["held"])) <= p["cards"].keys(), "战场无因素来源")
    unassigned = dict(standards=sorted(r for r, v in n["standards"].items() if not v["codes"]),
                      reasons=sorted(n["reasons"].keys() - linked))
    require(p["unassigned"] == unassigned, "未归类内容缺失")
    counts.update(cards=len(p["cards"]), standards=len(n["standards"]), reasons=len(n["reasons"]),
                  unassigned_reasons=len(unassigned["reasons"]), unassigned_standards=len(unassigned["standards"]),
                  conflict_skus=int(bool(n["conflicts"])), held_links=len(p["held_links"]))


def _indices(node):
    """Reverse the join. Only a local standard and a grounded, active path can form a route."""
    routes, benefits = {}, {}
    for q, field in node["fields"].items():
        if not field["active"]:
            continue
        for code, path in field["paths"].items():
            if path["basis"] != "standard":
                continue
            ids = {r for r, v in node["standards"].items() if code in v["codes"]
                   and r in path["standards"] and set(v["refs"]).intersection(node["passages"])}
            if ids:
                routes[q, code] = ids
        for k, e in node["benefits"].get(q, {}).get("paths", {}).items():
            ref = node["passages"].get(e["ref"])
            if (e["basis"] == "shared" and ref and e["anchor"] and e["anchor"] in ref["text"]
                    and ref["evidence_id"] == e["evidence_id"]):
                benefits[q, k] = e
    return routes, benefits


def _pair(pair, s, t, data, indices, counts):
    facts = data["facts"]
    left, right = (facts["index"][k] for k in (s, t))
    old = data["diff"]["products"][s]["peers"][t]
    origin = facts["products"][s]["comparisons"][t]
    active, lead = [], []
    for n in (left, right):
        active.append({q for q, f in n["fields"].items() if f["active"]})
        lead.append({q for q in active[-1] if n["fields"][q]["level"] == "lead"})
    keys = {h for h, v in left["reasons"].items() if v["role"] == "核心"}
    require(pair["reasons"].keys() == keys == old["reasons"].keys()
            and pair["union"] == sorted(set().union(*(data["ground"]["products"][x]["factors"] for x in (s, t))))
            and pair["relation"] == old["relation"] and pair["registration"] == old["registration"]
            and pair["counter"] == origin["counter"]
            and pair["left_only_topics"] == sorted(lead[0] - active[1])
            and pair["right_only_topics"] == sorted(lead[1] - active[0]), "比较方向、对手侧价值或反例遗漏")
    counts["right_only_pairs"] += int(bool(pair["right_only_topics"]))
    a, x = indices[s]
    b, y = indices[t]
    found = False
    for h, row in pair["reasons"].items():
        topics = sorted(q for q in active[0] & active[1] if h in left["fields"][q]["active"])
        routes = []
        for q, k in sorted(a.keys() & b.keys()):
            own = a[q, k].intersection(left["reasons"][h]["standards"])
            if q in topics and own and h in left["fields"][q]["paths"][k]["reasons"]:
                routes.append(dict(topic=q, code=k, left=sorted(own), right=sorted(b[q, k])))
        benefits = [dict(topic=q, benefit=k, left=x[q, k]["ref"], right=y[q, k]["ref"])
                    for q, k in sorted(x.keys() & y.keys()) if q in topics and h in x[q, k]["reasons"]]
        previous = old["reasons"][h]
        trial = origin["reasons"][h]
        prior = None
        if previous["evidence_pair"]:
            prior = {}
            for side, node in (("left", left), ("right", right)):
                values = previous["evidence_pair"][side]
                require(values and all(node["passages"][v["ref"]]["evidence_id"] == v["source"]
                        and node["passages"][v["ref"]]["text"] == v["text"] for v in values), "旧引文不可定位")
                prior[side] = [v["ref"] for v in values]
        tier = next(k for k, v in (("prior", prior), ("standard", routes), ("benefit", benefits),
                                   ("topic", topics), ("unknown", True)) if v)
        local = []
        anchors = {v["right"] for v in benefits}
        standards = left["reasons"][h]["standards"]
        codes = {c for r in standards for c in left["standards"][r]["codes"]}
        for code in sorted(codes):
            ids = [r for r in standards if code in left["standards"][r]["codes"] and left["standards"][r]["refs"]]
            matches = sorted(r for r, v in right["standards"].items() if code in v["codes"] and v["refs"])
            if ids and matches:
                local.append(dict(code=code, left=ids, right=matches))
                anchors.update(r for rid in matches for r in right["standards"][rid]["refs"])
        outside = sorted(r for r in set(trial["refs"]) if r not in anchors)
        require(row == dict(tier=tier, prior=prior, inherited=previous["inherited"], routes=routes,
                            benefits=benefits, topics=topics, rates=previous["rates"], review=previous["review"],
                            check=trial["check"], previous_refs=trial["refs"], context_leads=previous["context_leads"],
                            local_standards=local, unaligned_refs=outside,
                            needs_context=bool(prior and (outside or not routes and not benefits))), "跨题强配、旧结论变化或误判")
        counts[tier] += 1
        counts["prior_needs_context"] += int(row["needs_context"])
        counts["extra_local_leads"] += int(bool(local and tier in ("topic", "unknown")))
        found |= bool(prior or routes or benefits)
    counts["pairs_with_material"] += int(found)


def verify(graph, data, skus):
    facts = data["facts"]
    require(graph["schema"] == "driver-basis-v1" and graph["scope"] == data["scope"]
            and graph["source"] == data["pins"] and graph["review_status"] == "candidate"
            and graph["confidence"] == "material_only" and graph["catalogue"] == facts["drivers"]
            and graph["topics"] == facts["topics"] and graph["benefits"] == data["ground"]["benefits"]["catalogue"],
            "来源、定义或候选边界变化")
    peers = {s: data["diff"]["products"][s]["peers"] for s in skus}
    required = set(skus).union(*peers.values())
    require(graph["comparisons"].keys() == peers.keys() and graph["profiles"].keys() == required, "小样或全量越界")
    counts = Counter(skus=len(peers), profiles=len(required), pairs=sum(map(len, peers.values())))
    indices = {}
    for s in sorted(required):
        _profile(graph["profiles"][s], s, data, counts)
        indices[s] = _indices(facts["index"][s])
    for s, rows in graph["comparisons"].items():
        require(rows.keys() == peers[s].keys(), "漏主榜对手")
        for t, row in rows.items():
            _pair(row, s, t, data, indices, counts)
    return dict(counts)
