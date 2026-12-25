"""Read exactly one authorized SKU from a sealed category run. No graph writes."""

import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from analysis import digest, packed, require
from sku_identity import registered, same


class Identity(TypedDict):
    project_id: str
    category_code: str
    sku: str
    model: str
    brand: str
    fact_snapshot: str
    manifest: str
    brain_id: str
    source_id: str
    dictionary_sha256: str
    version: str


@dataclass(frozen=True)
class Material:
    identity: Identity
    mapping: dict
    fields: dict
    statements: dict
    attributes: dict
    nodes: dict
    product: dict
    duplicates: dict


def _stream(path, sha256, match):
    """Hash and select in one pass. Do not construct profiles for other SKUs."""
    sha = hashlib.sha256()
    selected = []
    with path.open("rb") as fp:
        for line in fp:
            sha.update(line)
            obj = json.loads(line, parse_float=str)
            if match(obj):
                selected.append(obj)
    require(sha.hexdigest() == sha256, f"{path.name} 摘要不符")
    return selected


def _one(rows, key):
    unique = {packed(r): r for r in rows}
    require(len(unique) == 1, f"{key} 原始行缺失或存在多个版本，待核")
    return next(iter(unique.values()))


def _source_rows(work, manifest, cfg, sku, brand, model):
    specs = cfg["inputs"]
    kinds = ("sku_selling_points", "sku_attributes")

    def matches(obj):
        name = obj["input"]
        return name in kinds and obj["row"][specs[name]["sku_field"]] == sku

    rows = _stream(work / "core.jsonl", manifest["source_sha256"], matches)
    chosen, duplicates = {}, {}
    for key in kinds:
        spec = specs[key]
        found = [o for o in rows if o["input"] == key]
        require(all(o["table"] == spec["table"] for o in found), "原表不符")
        row = _one([o["row"] for o in found], key)
        require(same(row[spec["model_field"]], model), f"{key} 完整型号不符")
        chosen[key] = row
        duplicates[key] = len(found) - 1

    sp, dim = (specs[k] for k in kinds)
    src, attr = (chosen[k] for k in kinds)
    names = {k: attr.get(v) for k, v in dim["brand_columns"].items()}
    require(same(src[sp["brand_field"]], brand) and registered(brand, names), "品牌冲突，待核")
    group = sp["category_filter"]
    require(src[group["field"]] in group["values"], "原文品类不符")
    period = src[sp["period_filter"]["field"]]
    row_id = src[sp["row_id"]]
    allowed = cfg["sku_scope"].get("manufacturer_rows")
    require(row_id is not None and period and
            (allowed.get(sku) == {"row_id": row_id, "period": period}
             if allowed is not None else period == cfg["periods"]["manufacturer"]), "原文行或期次不符")
    return src, attr, duplicates


def _graph(work, manifest, identity, cfg, model, src):
    sku = identity["sku"]
    hashes = manifest["output_sha256"]
    sp = cfg["inputs"]["sku_selling_points"]
    kinds = {g["output_kind"] for g in sp["slot_groups"]} | {"parameter", "sku"}
    nodes = _stream(work / "facts/nodes.jsonl", hashes["nodes"],
                    lambda n: n["kind"] in kinds and n["data"]["model_code"] == sku)
    prefix = [identity["project_id"], identity["category_code"]]
    product = _one([n for n in nodes if n["kind"] == "sku"], "SKU")
    require(product["key"] == prefix + [sku] and product["id"] == "sku-" + digest(packed(product["key"]).encode())
            and same(product["data"]["model_name"], identity["model"])
            and registered(identity["brand"], product["data"]["registered_brand"])
            and product["evidence"] == dict(table=sp["table"], row_ids=[src[sp["row_id"]]]), "图中 SKU 身份不符")
    targets = {n["id"] for n in nodes if n["kind"] != "sku"}
    relations = {key: spec["to"] for key, spec in model["edges"].items()
                 if spec["from"] == "sku" and spec["to"] in kinds}
    edges = _stream(work / "facts/edges.jsonl", hashes["edges"],
                    lambda e: (e["to"] in targets and e["from"].startswith("sku-"))
                    or (e["from"] == product["id"] and e["kind"] in relations))
    links = {e["to"]: e for e in edges}
    require(len(edges) == len(targets) and links.keys() == targets, "事实图关系缺失或不唯一")
    lookup = {}
    for n in nodes:
        if n["kind"] == "sku":
            continue
        data, kind, uid = n["data"], n["kind"], n["id"]
        if kind == "parameter":
            ref, tail = "P." + data["field"], [sku, data["field"]]
        else:
            ref, tail = f"E{data['slot']}", [sp["table"], src[sp["row_id"]], data["slot"]]
        require(ref not in lookup and n["key"] == prefix + tail and
                uid == kind + "-" + digest(packed(n["key"]).encode()), f"事实节点身份冲突 {ref}")
        require(links[uid]["from"] == product["id"] and relations.get(links[uid]["kind"]) == kind
                and links[uid]["evidence"] == [n["evidence"]],
                f"事实关系错款或来源不符 {ref}")
        lookup[ref] = n
    return lookup


def load_material(args) -> Material:
    # Use the same declarative field mapping as the upstream fact builder, not its output logic.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fact_graph"))
    try:
        from review import load_config
    finally:
        sys.path.pop(0)
    work = args.run
    cfg, model = load_config(work / "fact-config.json")
    manifest = json.loads((work / "facts/manifest.json").read_bytes())
    stamp = json.loads((work / "facts-verify.json").read_bytes())
    require(stamp["status"] == "verified" and stamp["brain_id"] == args.brain and stamp["source"] == args.source
            and digest(packed(manifest).encode()) == args.manifest == stamp["manifest_sha256"]
            and digest(packed([cfg, model]).encode()) == manifest["config_sha256"], "实例、配置或事实清单不符")
    require(manifest["category"] == cfg["category"]["code"] == args.category, "品类不符")
    dictionary = (work / "field-dictionary.json").read_bytes()
    require(digest(dictionary) == args.dictionary, "字典摘要不符")
    terms = json.loads(dictionary)
    dim = cfg["inputs"]["sku_attributes"]
    require(terms["project_id"] == cfg["project_id"] and terms["category_code"] == args.category
            and terms["source_table"] == dim["table"], "字典与配置来源不符")
    identity = Identity(project_id=cfg["project_id"], category_code=args.category, sku=args.sku,
                        model=args.model, brand=args.brand, fact_snapshot=manifest["batch_key"],
                        manifest=args.manifest, brain_id=args.brain, source_id=args.source,
                        dictionary_sha256=args.dictionary, version=terms["version"])
    src, attr, duplicates = _source_rows(work, manifest, cfg, args.sku, args.brand, args.model)
    nodes = _graph(work, manifest, identity, cfg, model, src)
    inventory = json.loads((work / "inventory.json").read_bytes())
    product = inventory["products"][args.sku]
    names = dict(brand_name=product["brand"], sub_brand_name=product.get("sub_brand"))
    require(inventory["snapshot"] == manifest["batch_key"] and same(product["model"], args.model)
            and registered(args.brand, names), "画像输入错款或错版")
    return Material(identity, cfg, terms["fields"], src, attr, nodes, product, duplicates)
