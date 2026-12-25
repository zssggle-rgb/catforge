"""Check the evidence directory from the signed input, without reading generator decisions."""
from collections import Counter, defaultdict

import choice_links_check
import driver_basis as reader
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


def _quotes(node, section, refs, hidden=()):
    passages = {r: node["passages"][r] for r in refs}
    slots = {p["slot"] for p in passages.values()}
    require(section["excerpts"] == passages and not section["unresolved"]
            and section["original"] == {k: node["sources"][k] for k in slots if k not in hidden}
            and section["conflicts"] == [c for c in node["conflicts"] if c["slot"] in slots],
            "读取遗漏原栏、冲突或引用错位")


def _read_reason(graph, s, t, h, summary, counts):
    # _pair has already checked all legacy paths against the signed upstream graphs.
    pair = graph["comparisons"][s][t]
    a, b = graph["profiles"][s], graph["profiles"][t]
    row = pair["reasons"][h]
    view = reader.compare_reason(graph, s, t, h)
    guide = view["reading"]
    require(view["left"]["identity"] == a["identity"] and view["right"]["identity"] == b["identity"]
            and view["material"] == row and view["question"] == a["reasons"][h]
            and view["scope"] == graph["scope"] and view["confidence"] == "material_only"
            and guide == pair["readings"][h], "读取串款、换题或证据等级漂移")
    citations = {side: {r[side][0] for r in row["rates"]} | {r[side] for r in row["benefits"]}
                 for side in ("left", "right")}
    criteria = []
    multiple = False
    for match in row["local_standards"]:
        group = dict(factor=graph["catalogue"][match["code"]])
        for side, node in (("left", a), ("right", b)):
            group[side] = {r: node["standards"][r]["compare"] for r in match[side]}
            multiple |= len(group[side]) > 1
            for sid in group[side]:
                citations[side].update(node["standards"][sid]["refs"])
        criteria.append(group)
    citations["left"].update(a["reasons"][h]["refs"])
    _quotes(a, view["left"]["evidence"], citations["left"])
    check = set(row["unaligned_refs"]) if row["prior"] else set(row["previous_refs"])
    citations["right"].update((row["prior"] or {}).get("right", []))
    held = {b["passages"][r]["slot"] for r in check}
    allowed = {r for r, p in b["passages"].items() if r not in check and
               (row["inherited"] != "撤回" or p["slot"] not in held)}
    visible = citations["right"] & allowed
    check.update(citations["right"] - allowed)
    _quotes(b, view["right"]["evidence"], visible, held)
    _quotes(b, view["right"]["review_only"], check)
    params = {k: reg for k, reg in pair["registration"].items()
              if any(h in a["fields"].get(q, {}).get("active", ()) for q in reg["topics"])}
    claims, topics, leads = defaultdict(list), {}, set()
    if not visible:
        # Reverse lookup from the source passages rather than the generated factor list.
        codes = {code for code, card in a["cards"].items() if h in card["reasons"]}
        for ref in sorted(allowed.intersection(b["claim_context"])):
            for code in codes.intersection(b["claim_context"][ref]["factors"]):
                claims[code].append(ref)
                leads.add(ref)
        for q in row["topics"]:
            for k in sorted(b["fields"][q]["active"]):
                refs = set(b["reasons"][k]["refs"])
                if refs and refs <= allowed:
                    topics.setdefault(q, []).append(k)
                    leads.update(refs)
    _quotes(b, view["right"]["leads"], leads, held)
    options = (("standard", row["routes"]), ("benefit", row["benefits"]), ("local", criteria),
               ("reported", row["rates"]), ("prior", row["prior"])) if visible else (
               ("claim", claims), ("configuration", params), ("topic", topics), ("unknown", True))
    basis = next(name for name, enabled in options if enabled)
    recheck = sorted(check.intersection(row["previous_refs"])) if (
        row["inherited"] in ("保留", "收窄") and not visible) else []
    require(guide == dict(basis=basis, refs=sorted(visible), claims=claims, parameters=sorted(params),
                          recheck=recheck,
                          related=topics, review=sorted(check), multiple=multiple)
            and view["criteria"] == criteria and view["registration"] == params,
            "比较依据缺漏、线索升级或多项标准被合并")
    focus = set().union(*claims.values())
    slots = {b["passages"][r]["slot"] for r in recheck}
    require(summary == dict(question=a["reasons"][h]["text"], basis=basis, multiple=multiple,
                            parameters=sorted(params), left_refs=a["reasons"][h]["refs"],
                            leads_only={r: b["passages"][r] for r in focus or leads},
                            recheck_only={slot: b["sources"][slot] for slot in slots},
                            right_refs=sorted(visible), lead_refs=sorted(leads),
                            rates=[m for m in row["rates"] if m["right"][0] in visible],
                            inherited=row["inherited"], check=row["check"],
                            review_required=bool(check or row["needs_context"])), "摘要与读取不符")
    counts["read_" + basis] += 1
    counts["read_multiple"] += int(multiple)
    counts["read_history"] += int(bool(check))


def _read_pair(graph, s, t, counts):
    pair = graph["comparisons"][s][t]
    brief = reader.compare_pair(graph, s, t)
    require(brief.get("choices") == pair.get("choices"), "补查结果读取不符")
    require(brief["scope"] == graph["scope"] and brief["confidence"] == "material_only"
            and brief["review_status"] == "candidate"
            and brief["reasons"].keys() == pair["readings"].keys() == pair["reasons"].keys()
            and all(brief[k] == pair[k] for k in ("relation", "registration", "counter")), "双品摘要错位")
    for side, sku in (("left", s), ("right", t)):
        node = graph["profiles"][sku]
        topics = brief[side + "_only"]
        require(brief[side] == {k: node["identity"].get(k) for k in ("sku", "model", "brand")}
                and brief["conflicts"][side] == node["conflicts"]
                and sorted(topics) == pair[side + "_only_topics"], "一侧主推、冲突或型号变化")
        for q, topic in topics.items():
            expected = {h: {k: node["reasons"][h][k] for k in ("text", "refs")}
                        for h in node["fields"][q]["active"]}
            require(topic["name"] == graph["topics"][q].get("name", q) and topic["reasons"] == expected,
                    "主推原文缺漏")
        raw = brief[side + "_sources"]
        refs = {r for x in brief["reasons"].values() for r in x[side + "_refs"]}
        hidden = {node["passages"][r]["slot"] for x in pair["readings"].values()
                  for r in x["review"]} if side == "right" else set()
        require(set(raw) == {node["passages"][r]["slot"] for r in refs}, "摘要原栏遗漏")
        for slot, item in raw.items():
            keys = sorted(r for r in refs if node["passages"][r]["slot"] == slot)
            text = None if slot in hidden else node["sources"][slot].get("description")
            require(item == dict(evidence_id=node["sources"][slot]["evidence_id"], refs=keys, text=text,
                                 excerpts={} if text else {k: node["passages"][k]["text"] for k in keys}),
                    "摘要材料串款或遗漏")
    for h, item in brief["reasons"].items():
        _read_reason(graph, s, t, h, item, counts)


def verify(graph, data, skus):
    facts = data["facts"]
    require(graph["schema"] == "driver-basis-v2" and graph["scope"] == data["scope"]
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
            _read_pair(graph, s, t, counts)
            require("needs" in data or "choices" not in row, "未绑定需求图")
    if "needs" in data:
        counts.update(choice_links_check.verify(graph, data["docs"], data["needs"], data.get("choice_reviews", {})))
    return dict(counts)
