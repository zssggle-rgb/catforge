"""Build blind evidence-use cases, independent of producer votes and filtered views."""
import re
from collections import Counter
from pathlib import Path
from typing import NotRequired, TypedDict

from intake import CategorySKU, identifier, read, require
from run import fingerprint


class Case(TypedDict):
    sku: str
    target: str
    triggers: list[str]
    source: str
    provenance: dict
    packet: dict
    level: NotRequired[str]
    recovered: NotRequired[list[str]]


# Recall hints only. No word, number or dictionary match is a business verdict.
CONDITION = re.compile(r"选配|另购|选购|加购|另售|另行购买|搭配.{0,15}使用|需搭配|选装|联动|需配合|外接|需自备")
BUNDLE = re.compile(r"套装|组合装|成套|套购|配套")
MEASURE = re.compile(r"\d+(?:\.\d+)?\s*([A-Za-z]+|[%％])")


def _hints(text):
    hits = []
    if CONDITION.search(text):
        hits.append("condition")
    units = Counter(x.lower() for x in MEASURE.findall(text))
    if any(n > 1 for n in units.values()) or re.search(r"[（(][^）)]{0,18}\d[%％]", text):
        hits.append("measurement")
    return hits


def _negative(v):
    return v is False or isinstance(v, str) and v.strip() in ("无", "否", "不支持", "未配备")


def _axes(topic, negative):
    description = " ".join(topic[k] for k in ("name", "question", "compare"))
    signals = {k for k, _ in topic.get("signals", [])}
    return [k for k, label in negative.items() if k in signals or
            (len(root := re.sub(r"^是否|(?:功能|方式|类型)$", "", label)) >= 2 and root in description)]


def collect(doc: CategorySKU, fields, topics, member) -> list[Case]:
    """Check every active path. Keep the whole original column, even for short citations."""
    groups = doc["groups"]
    facts = groups["facts"]["value"]
    points = groups["product"]["value"]["points"]
    reasons = groups["reasons"]["value"]["whole"]
    slots = facts["source_slots"]
    sku = doc["identity"]["sku"]
    params, negative = {}, {}
    for key, row in facts["parameters"].items():
        field = fields.get(row["field"], {})
        if field.get("status") != "已确认" or key in facts["unknown"]:
            continue
        params[key] = [field["label"], row["raw"]]
        if _negative(row["raw"]):
            negative[key] = field["label"]
    titles = {key: row["title"] or row["description"] or "" for key, row in slots.items()
              if row["kind"] == "positioning"}
    combined = any(BUNDLE.search(v) for v in titles.values())
    result = []

    def columns(refs):
        keys = set()
        for ref in refs:
            key, phrase = doc["passages"][ref]
            row = slots[key]
            require(ref.startswith(key + ".") and phrase and any(
                phrase in (row[k] or "") for k in ("title", "description")), "引文偏离原始栏")
            keys.add(key)
        return keys

    def record(target, triggers, keys, use, **context):
        if not triggers:
            return
        sources = {k: " ".join(str(slots[k][item] or "") for item in ("title", "description")).strip()
                   for k in sorted(keys)}
        lineage = {}
        for k in sorted(set(keys) | titles.keys() | params.keys()):
            origin = facts["origins"][k]
            line = slots[k] if k in slots else facts["parameters"][k]
            lineage[k] = dict(id=line["evidence_id"], file=origin["source_file_id"], row=origin["raw_row_id"])
        packet = dict(登记=params, 定位=titles, 原栏=sources, 用途=use, **context)
        result.append(Case(sku=sku, target=target, source=doc["source_sha256"], triggers=triggers,
                           provenance=lineage, packet=packet))

    # Independently index raw slots. A missing/rejected motive must not erase a condition.
    by_slot = {}
    for key, point in points.items():
        for slot in columns(point["basis"]):
            by_slot.setdefault(slot, {})[key] = point["benefit"]
    for slot, row in sorted(slots.items()):
        if row["kind"] != "selling_point":
            continue
        text = " ".join(row[k] or "" for k in ("title", "description"))
        hits = sorted(set(_hints(row["title"] or "") + _hints(row["description"] or "")))
        if combined or BUNDLE.search(text):
            hits.append("bundle")
        record(slot, hits, {slot}, "单款卖点", 利益=by_slot.get(slot, {}))

    for key, link in sorted(member["links"].items()):
        topic = topics[key]
        axes = _axes(topic, negative)
        evidence = {}
        refs = set()
        for edge in link["evidence"]:
            h = edge["reason"]
            r = reasons[h]
            require(set(edge["refs"]) <= set(r["sources"]), "战场引文脱离购买理由")
            evidence[h] = [r["text"], list(edge["refs"])]
            refs.update(edge["refs"])
        keys = columns(refs)
        record(key, ["parameter"] if axes else [], keys, "战场", 问题=topic["question"],
               比较=topic["compare"], 购买理由=evidence, 核对字段=axes, 片段={r: doc["passages"][r][1] for r in sorted(refs)})
        if axes:
            result[-1].update(level=link["level"], recovered=[e["reason"] for e in link["evidence"] if e["recovered"]])
    return result


def inventory(root: Path, pin: str, rebuild=None):
    """Read both local frozen layouts, including the optional independently sealed projection."""
    require(bool(pin), "缺来源摘要")
    snap = read(root / "snapshot.json", pin)
    scope, assets = snap["scope"], snap["assets"]
    dictionary = read(root / "fields.json", scope["dictionary_sha256"])
    require(all(dictionary[k] == scope[k] for k in ("project_id", "category_code", "version")), "字典错版")
    path = root / "intake"
    intake = read(path / "manifest.json", assets["intake"]["sha256"])
    require(intake["accepted"].keys() == snap["products"].keys(), "接入不完整")
    if rebuild:
        manifest, sha = rebuild
        log = read(Path(manifest), sha)
        require(bool(sha) and log["source"] == pin and log["scope"] == scope, "重算来源错版")
        layer = Path(manifest).with_name("purposes.json")
        proof = log["files"]["purposes"]
    else:
        layer = root / "purposes.json"
        proof = assets["purposes"]["files"]["graph"]
    require(bool(proof), "战场无摘要")
    graph = read(layer, proof)
    require(graph["scope"] == scope and graph["products"].keys() == snap["products"].keys(), "战场跨版")
    cases, coverage = {}, {}
    for sku, meta in sorted(intake["accepted"].items()):
        doc = read(path / ("sku-" + identifier(sku) + ".json"), meta["sha256"])
        member = graph["products"][sku]
        require(doc["identity"]["sku"] == sku and all(doc["identity"].get(k) == v for k, v in scope.items())
                and member["source_sha256"] == doc["source_sha256"] == snap["products"][sku]["source"],
                "证据与机型或当前战场不符")
        rows = collect(doc, dictionary["fields"], graph["topics"], member)
        coverage[sku] = dict(source=meta["sha256"], slots=len(doc["groups"]["facts"]["value"]["source_slots"]),
                             links=len(member["links"]), selected=len(rows))
        for row in rows:
            cases[fingerprint(row)] = row
    return dict(source=pin, scope=scope, edition=snap["edition"], purposes=proof,
                coverage=coverage, cases=cases)
