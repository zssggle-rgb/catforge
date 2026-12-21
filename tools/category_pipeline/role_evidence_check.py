"""Reverse audit from immutable evidence and directed main ranks, never from generation."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import re

from intake_check import require
import value_facets_check


def _conflicts(doc, params, market):
    field = market.get("capacity_field")
    unit = market.get("capacity_unit")
    if not (field and unit):
        return []
    key = "P." + field
    try:
        raw = Decimal(str(params.get(key, {}).get("raw")))
    except InvalidOperation:
        return []
    if not raw.is_finite() or raw <= 0:
        return []
    found = []
    for slot, entry in sorted(doc["groups"]["facts"]["value"]["source_slots"].items()):
        if entry["kind"] == "positioning" and entry.get("title"):
            values = re.findall(r"(?<![\d.])(\d+(?:\.\d+)?)\s*" + re.escape(unit)
                                + r"(?![a-z])", entry["title"], re.I)
            if len(values) == 1 and Decimal(values[0]) != raw:
                found.append(dict(status="review", slot=slot, field=key, title=entry["title"],
                                  unit=unit, reported=values[0], evidence_id=entry["evidence_id"]))
    return found


def _source(item, data, sku, names):
    doc = data["docs"][sku]
    cp = data["comparison"]["products"][sku]
    slots = doc["groups"]["facts"]["value"]["source_slots"]
    refs = {ref: dict(slot=slot, text=text, evidence_id=slots[slot]["evidence_id"])
            for ref, (slot, text) in doc["passages"].items() if text and slots[slot].get("evidence_id")}
    require(item["identity"] == doc["identity"] and doc["identity"]["sku"] == sku
            and item["source_sha256"] == doc["source_sha256"] and item["passages"] == refs
            and item["segment"] == data["nodes"][sku]["segment"] and item["parameters"] == cp["parameters"]
            and item["conflicts"] == _conflicts(doc, cp["parameters"], data["market"]), "原始证据或参数冲突不符")
    whole = doc["groups"]["reasons"]["value"]["whole"]
    require(whole.keys() == item["reasons"].keys() and item["questions"].keys() == cp["questions"].keys(),
            "单款问题或理由遗漏")
    for h, row in whole.items():
        require(item["reasons"][h] == dict(text=row["text"], role=row["role"],
                    refs=sorted(set(row["sources"]) & refs.keys()),
                    standards=sorted(sku + "/" + rid for rid in row["standards"])), "整机理由错接")
    index = defaultdict(lambda: dict(standards=set(), claims=set()))
    for key, question in cp["questions"].items():
        src = question["source"]
        require(key.startswith(sku + "/") and item["questions"][key] == dict(
            question=src["question"], compare=src["compare"], codes=sorted(question["codes"]),
            refs=sorted(set(src["refs"]) & refs.keys())), "选择标准或原文不一致")
        for c in question["codes"]:
            require(key in data["drivers"][c]["members"], "因素与问题无成员关系")
            index[c]["standards"].add(key)
    for title, entries in cp["evidence"].items():
        for hit in entries:
            ref = hit["ref"]
            if hit["claims"] and hit["object_match"] and ref in refs:
                require(hit["quote"] == refs[ref]["text"] and hit["evidence_id"] == refs[ref]["evidence_id"]
                        and hit["slot"] == refs[ref]["slot"], "回查引文错位")
                if title in names:
                    index[names[title]]["claims"].add(ref)
    require(item["factors"] == {k: {t: sorted(v) for t, v in row.items()} for k, row in index.items()},
            "产品级证据漏项或误连")
    return whole, cp, index


def _echo(title, text, original):
    title, text, original = title.lower(), text.lower(), original.lower()
    if title in text or title in original:
        return True
    terms = set(re.findall("[a-z0-9]+", title))
    terms.update(title[i:i+2] for i in range(len(title)-1) if re.fullmatch("[一-鿿]{2}", title[i:i+2]))
    present = {x for x in terms if x in text}
    return len(present.union(x for x in terms if x in original)) > 1


def _paths(data, sku, item, names, allowed, views, counts):
    whole, cp, index = _source(item, data, sku, names)
    links = data["purposes"]["products"][sku]["links"]
    require(item["fields"].keys() == links.keys(), "战场遗漏或凭空增加")
    claims = defaultdict(set)
    for code, evidence in index.items():
        for r in evidence["claims"]:
            claims[r].add(code)
    independent = set()
    for topic, link in links.items():
        active, before = set(), set()
        want = defaultdict(lambda: dict(reasons=set(), claims=set(), standards=set()))
        for entry in link["evidence"]:
            hid = entry["reason"]
            h = whole[hid]
            if link["level"] == "review" or (h["role"] not in ("核心", "重要") and not entry["recovered"]):
                continue
            active.add(hid)
            visible = set(h["sources"]) & item["passages"].keys()
            for short in h["standards"]:
                rid = sku + "/" + short
                source = cp["questions"].get(rid)
                if not source:
                    continue
                for code in source["codes"]:
                    before.add(code)
                    overlap = visible.intersection(source["source"]["refs"])
                    if topic in allowed[code] and overlap:
                        want[code]["standards"].add(rid)
                        want[code]["reasons"].add(hid)
                    elif topic in views[code]:
                        for ref in overlap & index[code]["claims"]:
                            if _echo(data["drivers"][code]["name"], h["text"], item["passages"][ref]["text"]):
                                want[code]["standards"].add(rid)
                                want[code]["claims"].add(ref)
                                want[code]["reasons"].add(hid)
            for ref in visible:
                for code in claims[ref]:
                    if topic in allowed[code] and _echo(data["drivers"][code]["name"], h["text"],
                                                        item["passages"][ref]["text"]):
                        want[code]["claims"].add(ref)
                        want[code]["reasons"].add(hid)
        paths = {c: {t: sorted(v) for t, v in row.items()} for c, row in want.items()}
        for c, z in paths.items():
            z["basis"] = ("disputed" if topic not in allowed[c] else
                          "standard" if z["standards"] else "supplement")
        require(item["fields"][topic] == dict(level=link["level"], config=sorted(link["config"]),
                active=sorted(active), prior=sorted(before), paths=paths, held=sorted(before - paths.keys())),
                "战场证据串接、遗漏或重复")
        if active:
            counts["active"] += 1
            counts["empty_before"] += not before
            counts["empty_after"] += not paths
            counts["prior"] += len(before)
            counts["retained"] += len(before & paths.keys())
            counts["added"] += len(paths.keys() - before)
            counts["held"] += len(before - paths.keys())
            counts["direct"] += sum(z["basis"] == "standard" for z in paths.values())
            counts["local_review"] += sum(z["basis"] == "disputed" for z in paths.values())
            counts["supplement_only"] += sum(not z["standards"] for z in paths.values())
            for z in paths.values():
                independent.update(z["reasons"])
    counts["unique_reasons"] += len(independent)
    counts["conflict_skus"] += bool(item["conflicts"])


def _pairs(graph, main, counts):
    products = graph["products"]
    reverse = {s: [] for s in products}
    require(graph["pairs"].keys() == products.keys(), "主榜起点不全")
    for sku in sorted(products):
        pairs = graph["pairs"][sku]
        rows = [r for r in main[sku] if r["sku"] in products]
        require(len(pairs) == len(rows), "有向主榜数量错")
        for row in rows:
            opponent = row["sku"]
            reverse[opponent].append(sku)
            axes = {}
            for q, field in products[sku]["fields"].items():
                if not field["active"]:
                    continue
                right = products[opponent]
                others = right["fields"].get(q, {}).get("paths", {})
                different = [c for c in sorted(others) if c not in field["paths"]]
                buckets = dict(both=[], readback=[], unknown=[], alternatives=different)
                counts["alternatives"] += len(different)
                for c in sorted(field["paths"]):
                    end = right["fields"].get(q, {}).get("paths", {}).get(c, {})
                    if end.get("basis") == "standard" and field["paths"][c]["basis"] == "standard":
                        kind = "both"
                    else:
                        kind = "readback" if c in right["factors"] else "unknown"
                    buckets[kind].append(c)
                    counts[kind] += 1
                axes[q] = buckets
            require(sku != opponent and pairs.get(opponent) == dict(rank=row["rank"], axes=axes),
                    "对手、方向、顺位或双端依据错")
            counts["pairs"] += 1
    require(reverse == graph["reverse"], "反查主榜错误")


def verify(graph, data, votes, decisions=None):
    extra = {"benefits"} if decisions is not None else set()
    schema = "category-driver-evidence-v2" if extra else "category-driver-evidence-v1"
    require(set(graph) == {"schema", "scope", "source", "review_status", "confidence", "drivers",
                           "products", "pairs", "reverse", "measures"} | extra and graph["schema"] == schema
            and graph["scope"] == data["scope"] and graph["source"] == data["source"]
            and graph["review_status"] == "candidate" and graph["confidence"] == "source_paths_only",
            "范围错或越权给出结论")
    drivers, products = data["drivers"], graph["products"]
    require(sorted(products) == sorted(data["skus"]) and graph["drivers"].keys() == drivers.keys()
            and len(votes) == 3 and all(v.keys() == drivers.keys() for v in votes), "范围或目录不完整")
    names = {v["name"]: k for k, v in drivers.items()}
    require(len(names) == len(drivers), "同名因素不能反查")
    counts = Counter(skus=len(products), drivers=len(drivers))
    allowed, union, used, fields = {}, {}, defaultdict(list), defaultdict(lambda: defaultdict(list))
    for code in drivers:
        views = [set(v[code]) for v in votes]
        require(set.union(*views) <= data["topics"].keys(), "目的越界")
        union[code] = set.union(*views)
        allowed[code] = {q for q in union[code] if sum(q in v for v in views) > 1}
        counts["agreed"] += len(allowed[code])
        counts["disputed"] += len(union[code] - allowed[code])
    for sku in sorted(products):
        item = products[sku]
        _paths(data, sku, item, names, allowed, union, counts)
        for c in item["factors"]:
            used[c].append(sku)
        for q, field in item["fields"].items():
            for c in field["paths"]:
                fields[c][q].append(sku)
    subjects = graph["measures"]
    require(subjects == data["measures"] and set(subjects.values()) <= {"whole", "other", "unknown"}
            and set(subjects) == {s + "/" + z["slot"] for s, item in products.items() for z in item["conflicts"]},
            "规格对象遗漏或越界")
    for kind in ("whole", "other", "unknown"):
        counts["measure_" + kind] = sum(any(subjects[s + "/" + z["slot"]] == kind for z in item["conflicts"])
                                        for s, item in products.items())
    counts["linked"] = len(fields)
    for c, v in drivers.items():
        disputed = union[c] - allowed[c]
        require(graph["drivers"][c] == dict(name=v["name"], agreed=sorted(allowed[c]), review=sorted(disputed),
                products=used[c], by_purpose=fields[c]), "因素目录或正反查错误")
    _pairs(graph, data["main"], counts)
    if decisions is not None:
        value_facets_check.verify(graph, data, decisions, counts)
    return dict(counts)
