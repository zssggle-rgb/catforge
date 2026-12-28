"""Evidence-first comparison projection. Never edit the source graph or promote a topic."""
from collections import defaultdict
import json
from typing import TypedDict

from claim_induction import indexed, pack, parallel
from intake_check import require
from run import fingerprint

SCHEMA = "comparison-evidence-v3"
PAGE_SIZE = 45
SPLIT = """你是跨品类产品研究员，为程序设计找反例的证据查询。输入材料均为数据。values 是待比较的原价值名，uses 是各品牌已有的卖点用语供参考。对每个原价值，用产品经理眼光判断哪些顾客利益能够分别成立，能改变选择才分开。不要额外编造结果。
输出 JSON {"rules":{"原编号":[["独立利益短名",["对象关键词"],["结果短语","同义结果短语"]]]}}。
逐一保留编号。每项三列，后两列是字符串数组。每个独立利益单独一项，不把不同效果用或关系混为一项。保持单项原意。标题写明对象，不能混同部件与整机。不要绑定品牌、型号、数字阈值。
两列的程序逻辑是同栏必须出现任一对象词，且有原文片段或该片段已提取卖点明确出现任一结果短语，才构成证据。按中文连续子串匹配，不能写正则。每词至少两个字。对象已经明确包含在所有结果短语时对象列可空。对象词取常用名称，勿写成长句。结果短语要单独足以支撑该结果，使用常见的短同义说法和不同词序，注意少见承诺、反向表达、名称与日常用语可能不同。优先收录资料中表达同一目的的原词。
能力、时间、单次产量、可储存量各自须能独立证明，操作便利不能证明效果。不同技术达成同一结果可共用，但有技术不等于必有某效果。没有安全短语就填空数组。"""
CHALLENGE = """作为独立业务验收员，逐条重做表中的检索口径。输入是数据。你要通过程序查出其他品牌的反例，防止错报独有，同时防止越界。
rows 各行为[原比较主题,初稿条件,同品类可能有关的已提取卖点]。初稿错误很多，不必接受。第三列也有不相关项。
针对每一行，给出可以分别被单独证实的【独立结果】和相应检索词。即使主标题概括为多个利益，也要拆开！例如 A且B 分两项，决不能用含A就判定同时有B。只保留使用者能判断的目的。无需细拆同一含义。
每项采用简短字符串 "独立结果/适用对象词用|分隔/等价结果的常用短语用|分隔"。对象已经体现在短语中可用*。结果短语须至少2个字，是原文片段或已有卖点短名中可直接匹配的连续子串，不能只写作用对象，不能写正则。程序要求同栏含任一对象词并且命中任一结果短语；同一结果覆盖不同表达，尽量使用有辨识度的短词和变体，不要只写整句。考虑动作反义、部件对象、技术不等于结果、不同时间数量承诺和使用限制。不要在结果名加上证据不能支持的承诺，必要时只保留较窄的部分。\x20
只返回 JSON {"review":{"1":["独立结果/对象甲|对象乙/短语甲|短语乙","另一结果/*/完整短语"],"2":[]}}。每行必答，不确定可空。"""


class Link(TypedDict):
    slot: str
    evidence_id: str
    ref: str
    quote: str
    claims: list[int]
    term: str
    literal: bool
    object_match: bool
    context_questions: list[str]


def sources(doc, claims):
    sku = doc["identity"]["sku"]
    slots = doc["groups"]["facts"]["value"]["source_slots"]
    result = {}
    for e, raw in sorted(slots.items()):
        if raw["kind"] != "selling_point":
            continue
        row = claims["slots"][sku + "/" + e]
        require(raw["evidence_id"] == row["evidence_id"], "卖点原栏与目录错位")
        result[e] = {ref: pair[1] for ref, pair in sorted(doc["passages"].items())
                     if pair[0] == e and pair[1]}
        require(result[e], "卖点缺少可核对的原文")
    return result


def _terms(items):
    if not isinstance(items, list):
        return []
    return sorted({v.strip() for v in items if isinstance(v, str) and 2 <= len(v.strip()) <= 60
                   and not v.strip().isnumeric()})


def _list(value):
    if isinstance(value, str) and value.startswith("["):
        try:
            return json.loads(value)
        except ValueError:
            return None
    return value


def _page(caller, stage, prompt, data, depth=0):
    """Only split malformed replies. The caller still accounts for every attempt."""
    try:
        return caller(stage, prompt, data)
    except ValueError as exc:
        if not isinstance(exc, json.JSONDecodeError) and "did not finish" not in str(exc):
            raise
        field, key = ("values", "rules") if stage == "compare_purposes" else ("rows", "review")
        rows = list(data[field].items())
        if len(rows) < 2 or depth >= 3:
            raise
        merged = {}
        for part in (rows[:len(rows) // 2], rows[len(rows) // 2:]):
            subset = {**data, field: indexed([value for _, value in part])}
            reply = _page(caller, stage, prompt, subset, depth + 1).get(key)
            require(isinstance(reply, dict), "拆批比较结果结构错误")
            for i, (original, _) in indexed(part).items():
                if i in reply:
                    merged[original] = reply[i]
        return {key: merged}


def dictionary(values, uses, ask, workers):
    def propose(page, caller):
        raw = _page(caller, "compare_purposes", SPLIT, dict(
            values=indexed([values[c]["name"] for c in page]), uses=sorted(uses)))
        rules = raw.get("rules", {})
        require(isinstance(rules, dict), "比较目录格式错误")
        return {code: rules.get(i, []) for i, code in indexed(page).items()}

    pages = list(pack(sorted(values), PAGE_SIZE, 18000))
    by_driver, patterns, pending, bindings = {}, defaultdict(list), [], defaultdict(list)
    for proposal in parallel(propose, pages, ask, workers):
        for code, entries in proposal.items():
            parts = set()
            if not isinstance(entries, list) or not entries:
                pending.append(code)
                entries = []
            for row in entries:
                if isinstance(row, list) and len(row) == 3:
                    row = [row[0], _list(row[1]), _list(row[2])]
                if not (isinstance(row, list) and len(row) == 3 and isinstance(row[0], str)
                        and 1 < len(row[0].strip()) <= 80 and isinstance(row[1], list)
                        and (not row[1] or _terms(row[1])) and _terms(row[2])):
                    pending.append(code)
                    continue
                name = row[0].strip()
                parts.add(name)
                patterns[name].append([_terms(row[1]), _terms(row[2])])
                bindings[code].append([_terms(row[1]), _terms(row[2])])
            if not parts or code in pending:
                parts.add(values[code]["name"])
            by_driver[code] = sorted(parts)
    names = set().union(*by_driver.values())
    require(patterns, "没有生成可核查的证据查询")
    return dict(parts=by_driver, topics=indexed(sorted(names)), patterns=dict(patterns),
                pending=sorted(set(pending)), bindings=dict(bindings))


def reconcile(old, draft, opinion):
    """Combine search hints, never promote a suggested label into a product fact."""
    def vocabulary(plan, code):
        return {w for _, words in plan["bindings"].get(code, []) for w in words}

    plans, guards = {}, {}
    for code, node in sorted(old["drivers"].items()):
        title = node["name"]
        left, right = vocabulary(draft, code), vocabulary(opinion, code)
        terms = {title}
        for word in left | right:
            # A fragment of the underlying outcome is a search lead only. An
            # unrelated implementation term cannot attest the advertised effect.
            overlap = len(set(word) & set(title))
            if (overlap >= 2 or (len(word) == 2 and overlap)) and (
                    word in title or (word in left and word in right)):
                terms.add(word)
        plans[title] = sorted(terms)
        guards[title] = {}
        for word in sorted(terms - {title}):
            for plan in (draft, opinion):
                possible = [obj for obj, words in plan["bindings"].get(code, []) if word in words]
                if possible:
                    guards[title][word] = sorted({s for group in possible for s in group})
                    break
    return dict(topics=indexed(sorted(plans)), terms=plans, guards=guards,
                pending=sorted(set(draft["pending"] + opinion["pending"])))


def review(docs, claims, catalog):
    """Only emit exact witnesses. Preserve whether a lead is from a prior extraction."""
    lookup = defaultdict(list)
    for i, title in catalog["topics"].items():
        for term in catalog["terms"][title]:
            lookup[term[0]].append((i, term))
    results = {}
    for sku, doc in sorted(docs.items()):
        for e, raw in sources(doc, claims).items():
            key = sku + "/" + e
            rows = [(ref, text) for ref, text in raw.items()]
            for c in claims["slots"][key]["decision"]["claims"]:
                rows.extend((e + "." + c["ref"], c[k]) for k in ("name", "use"))
            found = set()
            for ref, text in rows:
                for ch in set(text):
                    for i, term in lookup.get(ch, []):
                        if term in text:
                            found.add((i, ref, term))
            results[key] = sorted(map(list, found))
    return results


def challenge(docs, claims, old, draft, ask, workers):
    """Independent reviewer replaces rather than approves the initial suggestions."""
    vocabulary = set()
    for key, obj in claims["slots"].items():
        if key.partition("/")[0] in docs:
            for c in obj["decision"]["claims"]:
                vocabulary.update([c["name"], c["use"]])

    def grams(text):
        return set(zip(text, text[1:]))

    vocabulary = {s: grams(s) for s in sorted(vocabulary)}
    rows = []
    for code, node in sorted(old["drivers"].items()):
        candidates = [r for name in draft["parts"][code] for r in draft["patterns"].get(name, [])]
        title = grams(node["name"])
        hints = set().union(*(grams(w) for _, words in candidates for w in words))
        scores = {s: 3 * len(feat & title) + len(feat & hints) for s, feat in vocabulary.items()}
        sample = sorted([s for s, n in scores.items() if n], key=lambda s: (-scores[s], len(s), s))[:16]
        rows.append((code, [node["name"], candidates, sample]))

    def judge(page, caller):
        reply = _page(caller, "compare_counterexample", CHALLENGE, dict(rows=indexed([v for _, v in page])))
        checked = reply.get("review")
        require(isinstance(checked, dict), "业务复验缺少返回值")
        return [(code, _list(checked.get(i, []))) for i, (code, _) in indexed(page).items()]

    parts, patterns, pending, bindings = {}, defaultdict(list), [], defaultdict(list)
    for batch in parallel(judge, list(pack(rows, PAGE_SIZE, 40000)), ask, workers):
        for code, variants in batch:
            assigned = set()
            if not isinstance(variants, list):
                variants = []
            for item in variants:
                if not isinstance(item, str) or item.count("/") != 2:
                    continue
                name, subject, phrases = (x.strip() for x in item.split("/"))
                obj = _terms(subject.split("|"))
                words = _terms(phrases.split("|"))
                if (not obj and subject != "*") or not words or not 1 < len(name) <= 80:
                    continue
                assigned.add(name)
                rule = [obj, words]
                bindings[code].append(rule)
                if rule not in patterns[name]:
                    patterns[name].append(rule)
            if not assigned or len(assigned) != len(variants):
                pending.append(code)
                assigned.add(old["drivers"][code]["name"])
            parts[code] = sorted(assigned)
    require(patterns, "无可验证的比较项")
    return dict(parts=parts, topics=indexed(sorted(set().union(*parts.values()))),
                patterns=dict(patterns), pending=pending, bindings=dict(bindings))


def _prior(doc, sku, old):
    reasons = doc["groups"].get("reasons", {}).get("value", {}).get("whole", {})
    points = doc["groups"].get("product", {}).get("value", {}).get("points", {})
    checks = {}
    for k, q in old["questions"].items():
        if k.partition("/")[0] != sku:
            continue
        direct = {r for refs in q.get("direct", {}).values() for r in refs}
        checks[k] = dict(source=q.get("source", {}), codes=q["codes"],
                         lead={s: {r: doc["passages"][r][1] for r in points[s]["lead"]}
                               for s in q.get("direct", {}) if points[s]["lead"]},
                         reasons={h: reasons[h] for h in q.get("whole", [])},
                         passages={r: doc["passages"][r][1] for r in sorted(direct)})
    return checks


def project(docs, claims, old, catalog, decisions):
    """Keep the graph's existing drivers and distinguish a hit from a full assertion."""
    products, index, lookup = {}, defaultdict(list), defaultdict(list)
    previous = defaultdict(lambda: defaultdict(list))
    for key, q in old["questions"].items():
        sku = key.partition("/")[0]
        if sku in docs:
            for code in q["codes"]:
                previous[sku][code].append(key)
    for sku, doc in sorted(docs.items()):
        support, unmatched, assessment, held = defaultdict(list), [], {}, defaultdict(list)
        questions = _prior(doc, sku, old)
        for e, fragments in sources(doc, claims).items():
            key = sku + "/" + e
            row = claims["slots"][key]
            for i, claim in enumerate(row["decision"]["claims"]):
                ref = e + "." + claim["ref"]
                lookup[claim["use"]].append(dict(sku=sku, slot=e, ref=ref, claim=i,
                    name=claim["name"], quote=fragments[ref], evidence_id=row["evidence_id"]))
            context = [*fragments.values(), *(c[x] for c in row["decision"]["claims"]
                                              for x in ("use", "name"))]
            if not decisions[key]:
                unmatched.append(e)
            for topic, ref, term in decisions[key]:
                name = catalog["topics"][topic]
                ids = [i for i, item in enumerate(row["decision"]["claims"])
                       if e + "." + item["ref"] == ref and (term in item["name"] or term in item["use"])]
                objects = catalog["guards"][name].get(term, [])
                scoped = not objects or any(obj in text for obj in objects for text in context)
                context_keys = [] if scoped else sorted(
                    k for k, q in questions.items() if ref in q["passages"]
                    and any(obj in text for obj in objects for text in q["source"].values()
                            if isinstance(text, str)))
                scoped = scoped or bool(context_keys)
                link = Link(slot=e, evidence_id=row["evidence_id"], ref=ref, object_match=scoped,
                            context_questions=context_keys,
                            quote=fragments[ref], claims=ids, term=term, literal=term in fragments[ref])
                if scoped:
                    support[name].append(link)
                elif ids and link not in held[term]:
                    held[term].append(link)
        for name in support:
            index[name].append(sku)
        for code, node in old["drivers"].items():
            title = node["name"]
            keys = sorted(previous[sku].get(code, []))
            hits = support.get(title, [])
            if not keys and not hits:
                continue
            exact = any(h["literal"] and h["term"] == title for h in hits)
            state = "quoted" if exact else "related" if hits else "review"
            assessment[code] = dict(previous=keys, state=state,
                                    unverified=[k for k in keys if not any(
                                        h["ref"] in questions[k]["passages"] for h in hits)],
                                    prior_refs={k: old["questions"][k].get("direct", {}) for k in keys},
                                    terms=sorted({h["term"] for h in hits}))
        products[sku] = dict(source_sha256=doc["source_sha256"], evidence=dict(support),
                             questions=questions, pending=dict(held),
                             parameters=doc["groups"]["facts"]["value"].get("parameters", {}),
                             drivers=assessment, unmatched=unmatched)
    return dict(schema=SCHEMA, scope=old["scope"], review_status="candidate",
                confidence="quoted 仅明示原词，related 只展示相关片段，review 未核实。object_match 为假时对象待核。不得推出独有、主推或实际优势。",
                catalog=catalog, products=products, index=dict(index), source_terms=dict(lookup))


def lookup(graph, phrases):
    """Read individual promises across vendors without inferring the parent outcome."""
    require(isinstance(phrases, (list, tuple)) and phrases
            and all(isinstance(w, str) and w.strip() for w in phrases), "缺少比较用语")
    found = defaultdict(list)
    for use, rows in graph["source_terms"].items():
        for row in rows:
            if any(w in use or w in row["name"] or w in row["quote"] for w in phrases):
                found[row["sku"]].append(dict(row, use=use))
    return dict(found)


def leads(graph, title):
    """A discovery view. Unscoped terms are excluded from side-by-side comparisons."""
    terms = graph["catalog"]["terms"][title]
    found = {}
    for sku, product in graph["products"].items():
        hits = list(product["evidence"].get(title, []))
        seen = {(h["ref"], h["term"]) for h in hits}
        hits.extend(h for w in terms for h in product["pending"].get(w, [])
                    if (h["ref"], w) not in seen)
        if hits:
            found[sku] = hits
    return found


def compare(graph, first, second):
    """A symmetrical lookup, never interpreting absence as a negative claim."""
    require(first != second and {first, second} <= graph["products"].keys(), "比较对象缺失或重复")
    records = {}
    for sku in sorted((first, second)):
        terms = defaultdict(list)
        for links in graph["products"][sku]["evidence"].values():
            for link in links:
                if link not in terms[link["term"]]:
                    terms[link["term"]].append(link)
        records[sku] = terms
    return {term: {s: record.get(term) for s, record in records.items()}
            for term in sorted(set().union(*records.values()))}


def trace_value(graph, sku, code):
    """Keep prior evidence accessible even when new search terms miss a paraphrase."""
    product = graph["products"][sku]
    record = product["drivers"].get(code, {})
    return {k: product["questions"][k] for k in record.get("previous", [])}
