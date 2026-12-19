"""Candidate graph projection and independent reconstruction of its membership and proof."""
from collections import Counter, defaultdict
from intake_check import require
from run import fingerprint


def claim_code(scope, name):
    return "CC-" + fingerprint([scope["project_id"], scope["category_code"], name])[:20]


def project(scope, sources, decisions, aliases):
    slots, catalogue = {}, {}
    for key, src in sorted(sources.items()):
        decision = decisions[key]
        slots[key] = dict(input_sha256=fingerprint(src), decision=decision,
                          point_refs=sorted(src["points"]), question_refs=sorted(src["questions"]),
                          evidence_id=src["evidence"]["evidence_id"])
        for n, claim in enumerate(decision["claims"]):
            name = claim.get("use", aliases[claim["name"]])
            code = claim_code(scope, name)
            node = catalogue.setdefault(code, dict(name=name, members={}))
            node["members"].setdefault(key, []).append(n)
    for node in catalogue.values():
        rows = [sources[k] for k in node["members"]]
        skus = sorted({r["identity"]["sku"] for r in rows})
        brands = sorted({r["identity"]["brand"] for r in rows})
        coverage = "跨品牌" if len(brands) > 1 else "单品牌多款" if len(skus) > 1 else "单款"
        node.update(skus=skus, brands=brands, coverage=coverage)
    return dict(scope=scope, slots=slots, catalogue=catalogue, aliases=aliases,
                review_status="candidate", confidence="厂家宣传，非实测或用户认可")


def summarize(graph, mapping):
    """Collect the union of SKUs for a use without merging its source rows."""
    graph["comparisons"] = {}
    for code, item in graph["catalogue"].items():
        name = mapping.get(item["name"], item["name"])
        group = graph["comparisons"].setdefault(claim_code(graph["scope"], name),
                                               dict(name=name, children=[], skus=set(), brands=set()))
        group["children"].append(code)
        for field in ("skus", "brands"):
            group[field].update(item[field])
    for group in graph["comparisons"].values():
        for field in ("skus", "brands", "children"):
            group[field] = sorted(group[field])


def verify_summary(graph, counters):
    seen = set()
    for code, group in graph["comparisons"].items():
        require(code == claim_code(graph["scope"], group["name"]) and group["children"], "汇总名称或编号错误")
        members = [graph["catalogue"][c] for c in group["children"]]
        for c in group["children"]:
            require(c not in seen, "同一细项重复汇总")
            seen.add(c)
        if len(members) > 1:
            require(all(n["coverage"] == "跨品牌" for n in members), "单品牌或单款特色被吞并")
            counters["joined"] += 1
        else:
            require(group["name"] == members[0]["name"], "孤立标题被替换")
        for field in ("skus", "brands"):
            require(group[field] == sorted({k for n in members for k in n[field]}), "机型或品牌汇总错误")
        counters["comparison_members"] += len(group["skus"])
    require(seen == graph["catalogue"].keys(), "汇总遗漏")
    counters["comparisons"] = len(graph["comparisons"])


def verify(graph, docs, expected_scope):
    """Start from each signed slot, never from the list the generator chose to output."""
    require(graph["scope"] == expected_scope and graph["review_status"] == "candidate", "范围或审批状态不符")
    source, expected, names = {}, defaultdict(lambda: defaultdict(list)), set()
    counters = Counter()
    for doc in docs:
        require(all(doc["identity"][k] == v for k, v in expected_scope.items()), "跨品类或快照")
        sku = doc["identity"]["sku"]
        g = doc["groups"]
        f = g["facts"]["value"]
        for k, slot in f["source_slots"].items():
            if slot["kind"] != "selling_point":
                continue
            key = sku + "/" + k
            require(key not in source, "原栏重复")
            source[key] = doc["identity"]
            item = graph["slots"][key]
            origin = f["origins"][k]
            quotes = {}
            for i, (field, start, end, literal) in enumerate(origin["anchors"], 1):
                require(slot[field][start:end] == literal and literal, "引文位置错位")
                quotes[str(i)] = literal
            points = {s: p for s, p in g["product"]["value"]["points"].items()
                      if any(ref.split(".")[0] == k for ref in p["basis"])}
            questions = {r: g["links"]["value"]["rows"][r]["state"]
                         for r, q in g["demand"]["value"]["directions"].items()
                         if any(ref.split(".")[0] == k for ref in q["refs"])}
            data = dict(identity=doc["identity"], slot=k, evidence=slot, origin=origin, quotes=quotes,
                        points=points, questions=questions, input_sha256=doc["source_sha256"])
            require(item["input_sha256"] == fingerprint(data), "原栏或同款单品依据变更")
            require(item["point_refs"] == sorted(points) and item["question_refs"] == sorted(questions)
                    and item["evidence_id"] == slot["evidence_id"], "原有关系丢失或跨栏")
            counters["point_refs"] += len(points)
            counters["question_refs"] += len(questions)
            decision = item["decision"]
            status = decision["status"]
            require(status in {"有承诺", "背书", "参数", "空泛", "待核"}
                    and bool(decision["claims"]) == (status == "有承诺"), "失败或空结果不能算作已归类")
            counters[status] += 1
            counters["withheld"] += len(decision["withheld"])
            for pos, claim in enumerate(decision["claims"]):
                name = claim["name"]
                names.add(name)
                target = claim.get("use", graph["aliases"][name])
                if graph.get("schema") == "checked-claims-v2":
                    require(claim.get("use") and graph["aliases"][name] == name, "缺少本栏的最终用途")
                require(name.strip() and target.strip() and claim["ref"] in quotes, "原文承诺无法定位")
                for role in ("method", "measure"):
                    literal = claim[role]
                    require(isinstance(literal, str) and any(literal in x for x in quotes.values()), "实现或数值越出原栏")
                    counters[role] += bool(literal)
                expected[claim_code(expected_scope, target)][key].append(pos)
                counters["claims"] += 1
    require(source.keys() == graph["slots"].keys() and names == graph["aliases"].keys()
            and expected.keys() == graph["catalogue"].keys(), "目录、细项或原栏遗漏")
    for code, node in graph["catalogue"].items():
        require(code == claim_code(expected_scope, node["name"]) and node["members"] == expected[code],
                "正反向成员不一致")
        identities = [source[k] for k in expected[code]]
        brands = {i["brand"] for i in identities}
        skus = {i["sku"] for i in identities}
        coverage = "单款" if len(skus) == 1 else "单品牌多款" if len(brands) == 1 else "跨品牌"
        require(node["brands"] == sorted(brands) and node["skus"] == sorted(skus)
                and node["coverage"] == coverage, "覆盖范围或计数不符")
        counters[coverage] += 1
        counters["members"] += len(skus)
    counters.update(slots=len(source), names=len(names), catalogue=len(expected))
    verify_summary(graph, counters)
    return dict(counters)


def verify_review(graph, audit):
    """Verify complete review and replay only the permitted, evidence-bound changes."""
    slots = graph["slots"]
    require(audit["reviewed"] == sorted(slots), "原栏没有全部复核")
    if "comparisons" in graph:
        grouped = {graph["catalogue"][child]["name"]: group["name"]
                   for group in graph["comparisons"].values() for child in group["children"]
                   if graph["catalogue"][child]["name"] != group["name"]}
        require(grouped == audit.get("comparison_names", {}), "用途汇总未经核对")
        require(all(parent in child for child, parent in grouped.items()), "汇总扩大原义")
    for field in ("changes", "hints", "held"):
        require(audit[field].keys() <= slots.keys(), "复核记录越界")
    for key, item in slots.items():
        final = item["decision"]
        change = audit["changes"].get(key)
        initial = change["before"] if change else final
        for claim in initial["claims"]:
            name = claim["name"]
            require(claim["use"] in (name, audit["topics"][name]), "未经核对的用途")
        for pos, name, _ in audit["held"].get(key, []):
            require(initial["claims"][pos]["name"] == initial["claims"][pos]["use"] == name, "暂缓项被扩大")
        if change:
            require(initial["status"] == "有承诺" and final == change["after"], "误补空栏或复核记录不一致")
            claims = list(initial["claims"])
            for action in change["actions"]:
                name = action["use"]
                require(name in audit["hints"][key], "没有原文线索")
                if action["accepted"]:
                    require(all(c["use"] != name for c in claims), "重复补录")
                    claims.append(dict(name=name, ref=action["ref"], method="", measure="", use=name))
            require(final == dict(initial, claims=claims), "本款原始承诺或依据被修改")


def evidence(doc, graph):
    """Expand per-slot claims against the intake, leaving other evidence on its original scope."""
    from claim_source import from_intake
    for key, src in from_intake(doc):
        record = graph["slots"][key]
        require(fingerprint(src) == record["input_sha256"], "查询材料已变更")
        for n, claim in enumerate(record["decision"]["claims"]):
            name = claim.get("use", graph["aliases"][claim["name"]])
            ref = src["slot"] + "." + claim["ref"]
            code = claim_code(graph["scope"], name)
            require(n in graph["catalogue"][code]["members"][key], "失去反向引用")
            require(sorted(src["points"]) == record["point_refs"]
                    and sorted(src["questions"]) == record["question_refs"], "单款关系变更")
            def positions(field):
                text = claim[field]
                return [src["slot"] + "." + i for i, q in src["quotes"].items() if text and text in q]

            yield dict(sku=src["identity"]["sku"], key=key, code=code, name=name, detail=claim["name"],
                       ref=ref, evidence_id=src["evidence"]["evidence_id"], quote=src["quotes"][claim["ref"]],
                       method=claim["method"], measure=claim["measure"],
                       method_refs=positions("method"), measure_refs=positions("measure"),
                       source_title=src["evidence"]["title"], source_description=src["evidence"]["description"],
                       same_slot_points={s: dict(name=p["name"], benefit=p["benefit"], basis=p["basis"],
                                                 whole=doc["point_whole"][s]) for s, p in src["points"].items()},
                       same_slot_questions=src["questions"],
                       shared_passage=[s for s, p in src["points"].items() if ref in p["basis"]])
