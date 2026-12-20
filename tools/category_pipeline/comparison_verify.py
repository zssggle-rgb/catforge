"""Independent source-to-output reconciliation, including absent and overstated conclusions."""
from collections import Counter, defaultdict

from intake_check import require


def verify(graph, docs, claims, old, audit):
    """Reconstruct a reverse view by scanning the sources, independent of generated links."""
    cat = audit["catalog"]
    topics = cat["topics"]
    require(graph["scope"] == old["scope"] == claims["scope"] and graph["review_status"] == "candidate"
            and graph["catalog"] == cat and graph["schema"] == "comparison-evidence-v3"
            and graph["confidence"] and graph["products"].keys() == docs.keys(), "比较批次或范围变更")
    titles = {v["name"] for v in old["drivers"].values()}
    require(set(topics.values()) == set(cat["terms"]) == titles and len(topics) == len(titles)
            and len(titles) == len(old["drivers"]), "原价值目录遗漏或重名")
    previous = defaultdict(list)
    for k, question in old["questions"].items():
        for code in question["codes"]:
            require(code in old["drivers"], "问题指向不存在的价值")
            previous[k.partition("/")[0], code].append(k)
    by_word = defaultdict(list)
    for i, title in topics.items():
        require(title in cat["terms"][title], "原词丢失")
        for term in cat["terms"][title]:
            by_word[term].append((i, title))
    reverse, uses, slots = defaultdict(list), defaultdict(list), set()
    counts = Counter(skus=len(docs), topics=len(titles), pending=len(cat["pending"]),
                     anchors=0, additions=0, review=0, quoted=0, related=0, unmatched=0,
                     literal=0, object_pending=0, original=0, claims=0, parameters=0)
    for sku in sorted(docs):
        product = graph["products"][sku]
        doc = docs[sku]
        require(doc["identity"]["sku"] == sku and product["source_sha256"] == old["sources"][sku]
                == doc["source_sha256"], "源机型或版本错误")
        facts = doc["groups"]["facts"]["value"]
        require(product["parameters"] == facts.get("parameters", {}), "配置参数未原样保留")
        counts["parameters"] += len(product["parameters"])
        evidence, unmatched, held = defaultdict(list), [], defaultdict(list)
        reasons = doc["groups"].get("reasons", {}).get("value", {}).get("whole", {})
        questions = {}
        for key, q in old["questions"].items():
            if not key.startswith(sku + "/"):
                continue
            passages = {r: doc["passages"][r][1] for rs in q.get("direct", {}).values() for r in rs}
            questions[key] = dict(codes=q["codes"], source=q.get("source", {}), passages=passages,
                                  reasons={h: reasons[h] for h in q.get("whole", [])})
        require(questions == product["questions"], "原问题或整机理由丢失")
        counts["questions"] += len(questions)
        for e, row in sorted(facts["source_slots"].items()):
            if row["kind"] != "selling_point":
                continue
            key = sku + "/" + e
            slots.add(key)
            slot = claims["slots"][key]
            require(slot["evidence_id"] == row["evidence_id"], "证据错栏")
            quotes = {r: p[1] for r, p in doc["passages"].items() if p[0] == e and p[1]}
            phrases = defaultdict(dict)
            context = list(quotes.values())
            for pos, c in enumerate(slot["decision"]["claims"]):
                ref = e + "." + c["ref"]
                require(ref in quotes, "证据跨栏")
                uses[c["use"]].append(dict(sku=sku, slot=e, ref=ref, claim=pos,
                                      name=c["name"], quote=quotes[ref], evidence_id=row["evidence_id"]))
                phrases[ref][pos] = (c["name"], c["use"])
                context.extend(phrases[ref][pos])
                counts["claims"] += 1
            expected = []
            for term, owners in by_word.items():
                if not any(term in s for s in context):
                    continue
                for ref, quote in quotes.items():
                    ids = [j for j, pair in phrases[ref].items() if any(term in s for s in pair)]
                    if term not in quote and not ids:
                        continue
                    for i, title in owners:
                        expected.append([i, ref, term])
                        objects = cat["guards"][title].get(term, [])
                        scoped = not objects or any(obj in s for s in context for obj in objects)
                        extra = []
                        if not scoped:
                            for q, info in questions.items():
                                if ref in info["passages"] and any(
                                        obj in s for s in info["source"].values()
                                        if isinstance(s, str) for obj in objects):
                                    extra.append(q)
                        scoped = scoped or bool(extra)
                        link = dict(evidence_id=row["evidence_id"], slot=e, ref=ref, quote=quote,
                                    context_questions=sorted(extra),
                                    term=term, literal=term in quote, claims=ids, object_match=scoped)
                        if scoped:
                            evidence[title].append(link)
                            counts["literal"] += int(term in quote)
                            counts["context"] += int(bool(extra))
                            counts["anchors"] += 1
                        elif ids and link not in held[term]:
                            held[term].append(link)
                            counts["object_pending"] += 1
            require(sorted(expected) == audit["decisions"].get(key), "原文命中与检索记录不符")
            if not expected:
                unmatched.append(e)
        require(unmatched == product["unmatched"] and evidence.keys() == product["evidence"].keys(),
                "遗漏原文或生成额外结果")
        counts["unmatched"] += len(unmatched)
        require(held.keys() == product["pending"].keys() and all(
            sorted(items, key=lambda item: item["ref"]) == sorted(product["pending"][term],
                  key=lambda item: item["ref"]) for term, items in held.items()), "待核对象失真")
        for title, rows in evidence.items():
            reverse[title].append(sku)
            require(sorted(rows, key=lambda r: (r["slot"], r["ref"], r["term"])) == product["evidence"][title],
                    "线索与证据归属不符")
        drivers = {}
        for code, node in old["drivers"].items():
            keys = sorted(previous[sku, code])
            rows = evidence.get(node["name"], [])
            if not keys and not rows:
                continue
            quoted = any(r["literal"] and node["name"] == r["term"] for r in rows)
            state = "quoted" if quoted else "related" if rows else "review"
            counts[state] += 1
            counts["original" if keys else "additions"] += 1
            refs = {r["ref"] for r in rows}
            missing = [k for k in keys if not refs.intersection(questions[k]["passages"])]
            counts["prior_unverified"] += len(missing)
            drivers[code] = dict(state=state, previous=keys, terms=sorted({r["term"] for r in rows}),
                                 unverified=missing,
                                 prior_refs={k: old["questions"][k].get("direct", {}) for k in keys})
        require(drivers == product["drivers"], "旧问题丢失或相关片段被升级为完整结论")
    require(reverse == graph["index"] and uses == graph["source_terms"]
            and slots == audit["decisions"].keys(), "反查索引不完整")
    return dict(counts, slots=len(slots))
