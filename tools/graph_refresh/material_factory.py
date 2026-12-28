"""Generate changed SKU facts with the original intake and check against a full category build."""
from __future__ import annotations

from collections import Counter, defaultdict
import json
import shutil

from tools.fact_graph.review import canonical, hash_of, load_config, materialize, review_sql
from tools.metric_graph.pool import fields
from tools.metric_graph.sources import configuration, require
from .engine import digest, write
from .sources import lines, pg, read


def selection(products):
    return {k: {f: item["profile"][f] for f in ("row_id", "period")} for k, item in products.items()}


def validate_rows(cfg, rows, products):
    """The look-up by row id must be the same evidence as the Saturday capture."""
    params, slots = fields(cfg)
    expected = {(kind, sku) for kind in ("sku_selling_points", "sku_attributes") for sku in products}
    for item in rows:
        kind, row = item["input"], item["row"]
        sku = row["model_code"]
        require((kind, sku) in expected, "Unexpected or duplicate product row")
        expected.remove((kind, sku))
        product = products[sku]
        profile = product["profile"]
        if kind == "sku_attributes":
            require({k: row[k] for k in params} == profile["attributes"], "Changed registered parameters")
        else:
            require((row["id"], row["data_period"], row["model_name"], row["brand"]) ==
                    (profile["row_id"], profile["period"], product["model"], product["brand"]),
                    "Changed product identity")
            for part in profile["claims"] + product["positioning"]:
                i = part["slot"]
                cols = slots.get(i, {"title": f"slot{i}_title", "description": f"slot{i}_desc", "tag": f"slot{i}_tag"})
                require(part == dict(slot=i, **{k: row[col] for k, col in cols.items()}), "Changed claim evidence")
            require({p["slot"] for p in profile["claims"]} == {i for i, cols in slots.items()
                    if any(str(row[cols[k]] or "").strip() not in ("", "-") for k in ("title", "description"))},
                    "Claim roster changed")
    require(not expected, "Missing material rows")


def _build(home, work, config, rows):
    work.mkdir(parents=True)
    shutil.copyfile(home / "field-dictionary.json", work / "field-dictionary.json")
    write(work / "fact-config.json", config)
    core = work / "core.jsonl"
    with core.open("x") as stream:
        for row in rows:
            stream.write(canonical(row) + "\n")
    return materialize(work / "fact-config.json", core, work / "facts")


def checked(work):
    manifest = read(work / "facts/manifest.json")
    require(digest(work / "core.jsonl") == manifest["source_sha256"], "Material source changed")
    data = []
    for kind, name in (("nodes", "nodes.jsonl"), ("edges", "edges.jsonl"), ("selling_points", "sku_selling_points.jsonl")):
        path = work / "facts" / name
        require(digest(path) == manifest["output_sha256"][kind], "Changed fact file")
        data.append(lines(path))
    nodes, edges, statements = data
    ids = {v["id"] for v in nodes}
    require(len(ids) == len(nodes) and all({e["from"], e["to"]} <= ids for e in edges)
            and Counter(n["kind"] for n in nodes) == manifest["nodes"]
            and Counter(e["kind"] for e in edges) == manifest["edges"]
            and len(statements) == manifest["selling_point_table_rows"], "Invalid fact graph")
    return data


def merge_graph(old, delta, changed):
    """Remove retired SKU evidence, rebind the batch and merge shared brands by key."""
    batch, = [v["id"] for v in delta[0] if v["kind"] == "batch"]
    before, = [v["id"] for v in old[0] if v["kind"] == "batch"]
    removed = {v["id"] for v in old[0] if v["data"].get("model_code") in changed}
    nodes = {v["id"]: v for v in old[0] if v["id"] not in removed | {before}}
    for v in delta[0]:
        require(nodes.get(v["id"], v) == v, "Conflicting shared node")
        nodes[v["id"]] = v
    links = defaultdict(dict)
    for source in (old, delta):
        for e in source[1]:
            if source is old and {e["from"], e["to"]} & removed:
                continue
            left = batch if e["from"] == before else e["from"]
            key = e["kind"], left, e["to"], e["name"]
            for ref in e["evidence"]:
                if source is delta or ref.get("model_code") not in changed:
                    links[key][canonical(ref)] = ref
    edges = [dict(kind=k, name=name, **{"from": a, "to": b}, evidence=sorted(refs.values(),
             key=lambda v: v.get("model_code", ""))) for (k, a, b, name), refs in links.items()]
    attached = {e[k] for e in edges for k in ("from", "to")}
    statements = [v for v in old[2] if v["model_code"] not in changed] + delta[2]
    return [[v for k, v in nodes.items() if k in attached], edges, statements]


def stamp(data):
    return [hash_of(sorted(map(canonical, part))) for part in data]


def rebuild(site, home, target, code, products):
    cfg, _ = load_config(home / "fact-config.json")
    require(products and cfg["category"]["code"] == code, "Invalid category material request")
    selected = selection(products)
    cfg["sku_scope"] = dict(cfg["sku_scope"], manufacturer_rows=selected)
    raw = pg(site, review_sql(cfg, selected=["sku_attributes", "sku_selling_points"]))
    rows = [json.loads(line, parse_float=str) for line in raw.splitlines()]
    validate_rows(configuration(code), rows, products)
    overlay = read(home / "fact-config.json")
    for key in ("extends", "graph_model"):
        overlay[key] = str((home / overlay[key]).resolve(strict=True))
    overlay["batch_version"] = "profile-" + hash_of([code, rows, digest(home / "facts/manifest.json")])[:24]
    scope = overlay["sku_scope"]
    delta = target / "input"
    full = target / "control"
    manifest = _build(home, delta, dict(overlay, sku_scope=dict(scope, manufacturer_rows=selected)), rows)
    prior = [json.loads(line, parse_float=str) for line in (home / "core.jsonl").read_bytes().splitlines()]
    retained = [v for v in prior if v["row"]["model_code"] not in selected]
    _build(home, full, dict(overlay, sku_scope=dict(scope, manufacturer_rows=scope["manufacturer_rows"] | selected)),
           retained + rows)
    incremental = merge_graph(checked(home), checked(delta), set(products))
    control = checked(full)
    hashes = stamp(incremental)
    require(hashes == stamp(control), "Incremental SKU facts differ from full graph")
    receipt = dict(category_code=code, project_id=cfg["project_id"], version=manifest["batch_key"],
                   source=digest(home / "facts/manifest.json"), input=digest(delta / "facts/manifest.json"),
                   control=digest(full / "facts/manifest.json"), checksums=hashes, counts=list(map(len, control)),
                   products={k: hash_of(v) for k, v in products.items()}, review_status="facts_verified")
    write(target / "facts-check.json", receipt)
    return receipt


def profile_order(target, products, run_id, engine, *, previous=None, market_only=()):
    """Bind a verified fact subset to the existing compact-v2 executor. No service grant."""
    from inventory import product_inputs
    from sku_checkpoint import program_hash
    from sku_batch import Batch
    from sku_chain import facts
    work = target / "input"
    nodes, links, _ = checked(work)
    manifest = read(work / "facts/manifest.json")
    receipt = read(target / "facts-check.json")
    require(products and digest(work / "facts/manifest.json") == receipt["input"]
            and all(receipt["products"][k] == hash_of(v) for k, v in products.items()),
            "Unverified material request")
    groups = defaultdict(list)
    for v in nodes:
        groups[v["kind"]].append(v["data"])
    roster, _, brands = product_inputs(groups)
    # Retain signed sales-only facts without manufacturing a profile for them.
    require(roster.keys() == receipt["products"].keys() | set(market_only)
            and not set(market_only).intersection(products), "Wrong candidate roster")
    write(work / "inventory.json", dict(snapshot=manifest["batch_key"], products=roster, brand_roster=brands))
    mk = hash_of(manifest)
    brain = "local-review-" + mk[:24]
    write(work / "facts-verify.json", dict(status="verified", backend="isolated-local-files", brain_id=brain,
          source="candidate", manifest_sha256=mk, published=False, nodes_verified=len(nodes),
          edges_verified=len(links), sku_verified=len(roster), verification="incremental and full facts"))
    order = dict(action="build_sku_profiles", engine=engine, program_sha256=program_hash(), run_id=run_id,
                 catalogue_sha256=None, reuse_from=previous,
                 pipeline=dict(version="compact-v2", scope_check=True, schema_repair=True),
                 scheduling=dict(initial_workers=2, max_workers=4, rate_limit_retries=2,
                                 rate_limit_wait_seconds=15, sku_retries=1),
                 input=dict(run="input", brain=brain, source="candidate", manifest=mk,
                            category=manifest["category"], dictionary=digest(work / "field-dictionary.json")),
                 scope=[dict(sku=k, brand=v["brand"], model=v["model"], evidence_sha256=None)
                        for k, v in sorted(products.items())])
    pre = target / "preflight.json"
    write(pre, order)
    batch = Batch(pre, digest(pre))
    for item in order["scope"]:
        raw, _ = batch.material(item["sku"])
        item["evidence_sha256"] = facts(raw, lambda _, fn: fn(None)).checksum
    path = target / "deployment.json"
    write(path, order)
    return digest(path)
