"""Create the next immutable factory input using the complete, checked category fact graph."""
from pathlib import Path
import shutil

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require
from .engine import digest, write
from .material_factory import checked, profile_order, rebuild, stamp
from .sources import read


def freeze(site, frozen, target, products, changes):
    """Pin the same source rows for changed-only and full construction."""
    code = frozen.scope["category_code"]
    old = frozen.originals()
    require(old.keys() <= products.keys() and products.keys() - old.keys() <= changes.keys()
            and changes and all(products.get(k) == row for k, row in changes.items()),
            "Missing category product, removed SKU or mismatched evidence")
    home = Path(frozen.plan("chain")["facts"]).parents[1]
    audit = rebuild(site, home, target / "comparison", code, changes)
    full = target / "comparison/control"
    require(stamp(checked(full)) == audit["checksums"], "Unverified category facts")
    shutil.copytree(full, target / "input")
    rows = {k: {field: row[field] for field in ("brand", "model", "own", "in_pool")}
            for k, row in sorted(products.items())}
    for sku, doc in old.items():
        require(rows[sku]["model"] == doc["identity"]["model"]
                and rows[sku]["brand"].casefold() == doc["identity"]["brand"].casefold(), "Identity change")
        rows[sku]["brand"] = doc["identity"]["brand"]
    write(target / "scope.json", rows)
    write(target / "facts-check.json", dict(audit, input=audit["control"],
          products={k: hash_of(row) for k, row in rows.items()}, changed=sorted(changes)))
    return digest(target / "facts-check.json")


def seed(job, frozen):
    """Copy only a verified predecessor's receipts. A request must also match before reuse."""
    from intake import identifier, read as pinned
    from run import fingerprint

    ref = frozen.manifests["intake"]
    folder = Path(frozen.assets["intake"]["manifest"]).parents[2]
    plan = folder / "plan.json"
    if not plan.exists():
        plan = folder / "intake.json"
    intake = pinned(plan, ref["order"]["deployment_sha256"])
    source = (folder / intake["source"]).resolve() / "candidates" / identifier(intake["source_run"])
    manifest = source / "report.json"
    report = pinned(manifest, intake["report_sha256"])
    require(report["finished"] and ref["order"]["report_sha256"] == intake["report_sha256"]
            and report["order"]["run_id"] == source.name, "Wrong input profile report")
    dest = job / "candidates" / source.name
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(manifest, dest / "report.json")
    for sku, doc in frozen.originals().items():
        entry = report["results"][sku]
        old = source / identifier(sku)
        receipt = read(old / "receipt.json")
        require(fingerprint(receipt) == entry["receipt"] and receipt["order"] == report["order"]
                and entry["sha256"] == doc["source_sha256"] == receipt["sha256"] == digest(old / "bundle.json"),
                "Wrong prior SKU evidence")
        cache = dest / sku
        (cache / "calls").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(old / "receipt.json", cache / "receipt.json")
        write(cache / "origin.json", dict(identity=doc["identity"], receipt=entry["receipt"]))
        for k in receipt["steps"]:
            name = identifier(k) + ".json"
            shutil.copyfile(old / "calls" / name, cache / "calls" / name)
    return source.name


def prepare(job, frozen, name, engine, audit):
    require(digest(job / "facts-check.json") == audit, "Unpinned facts")
    proof = read(job / "facts-check.json")
    require(proof["category_code"] == frozen.scope["category_code"]
            and stamp(checked(job / "input")) == proof["checksums"], "Mixed category input")
    parent = seed(job, frozen)
    products = read(job / "scope.json")
    excluded = set(frozen.snapshot["coverage"]["market_only"]) - products.keys()
    return profile_order(job, products, name, engine, previous=parent, market_only=excluded)
