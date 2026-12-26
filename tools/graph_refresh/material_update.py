"""Reconcile the signed expert inputs, build changed facts and register checked profiles."""
from __future__ import annotations

import base64
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require
from .engine import digest, write
from .material_factory import checked, profile_order, rebuild
from .release import atomic
from .sources import read


def content(product):
    profile = product["profile"]
    return hash_of([product["model"], product["brand"], product["own"], product["in_pool"],
                    profile["sku"], profile["period"], profile["attributes"], profile["claims"],
                    product["positioning"]])


def meaning(nodes, skus, *, include_tags=True):
    result = {k: [] for k in skus}
    for n in nodes:
        data = n["data"]
        sku = data.get("model_code")
        if sku in result:
            ignored = {"source_time", "row_id"}
            if not include_tags and n["kind"] == "selling_point":
                ignored.add("tag")
            result[sku].append(hash_of([n["kind"], {k: v for k, v in data.items() if k not in ignored}]))
    return {sku: hash_of(sorted(rows)) for sku, rows in result.items() if rows}


def generate(cfg, folder, products):
    run = "weekly-" + hash_of([folder.name, folder.parents[1].name, digest(folder / "facts-check.json")])[:26]
    pin = profile_order(folder, products, run, cfg["engine"])
    files = [folder / "deployment.json", *(folder / "input").rglob("*")]
    payload = dict(deployment=pin, release=cfg["release"],
                   files={str(p.relative_to(folder)): base64.b64encode(p.read_bytes()).decode()
                          for p in files if p.is_file() and not p.is_symlink()})
    cmd = ["runuser", "-u", cfg["user"], "--", "/usr/bin/python3", "-I", "-B",
           str(Path(__file__).with_name("material_worker.py")), cfg["home"]]
    with (folder / "worker.log").open("xb") as log:
        data = subprocess.check_output(cmd, input=json.dumps(payload).encode(), stderr=log,
                                       cwd="/", timeout=2160)
    response = json.loads(data)
    verify_intake(folder, response, products, pin)
    write(folder / "profiles.json", response)
    return response


def verify_intake(folder, response, products, pin):
    from intake import project
    from intake_check import check, validate_source
    require(response["deployment"] == pin and response["checks"].keys() == products.keys()
            == response["bundles"].keys(), "Wrong profile receipt")
    raw = base64.b64decode(response.pop("report_bytes"), validate=True)
    report = json.loads(raw)
    require(sha256(raw).hexdigest() == response["report"] and report["finished"]
            and report["order"]["deployment_sha256"] == pin and report["results"].keys() == products.keys(),
            "Wrong model report")
    scope = read(folder / "deployment.json")
    manifest = read(folder / "input/facts/manifest.json")
    source = scope["input"]
    dictionary = read(folder / "input/field-dictionary.json")
    identity = dict(project_id=dictionary["project_id"], category_code=folder.name, version=dictionary["version"],
                    fact_snapshot=manifest["batch_key"], manifest=source["manifest"], brain_id=source["brain"],
                    source_id=source["source"], dictionary_sha256=source["dictionary"])
    originals = response.pop("sources")
    response["intake"] = {}
    for row in scope["scope"]:
        sku = row["sku"]
        item = response["bundles"][sku]
        rec = report["results"][sku]
        raw = base64.b64decode(originals[sku], validate=True)
        require(json.loads(raw) == item and sha256(raw).hexdigest() == rec["sha256"]
                and response["checks"][sku]["primary"], "Invalid profile result")
        validate_source(item, identity, row, rec)
        doc = project(item, rec["sha256"])
        response["intake"][sku] = dict(counts=check(item, doc, rec["sha256"]), document=doc)


def resolve(code, target, home, items, products, cfg, site):
    receipt = rebuild(site, home, target, code, products)
    old_nodes = checked(home)[0]
    new_nodes = checked(target / "input")[0]
    prior = meaning(old_nodes, products)
    current = meaning(new_nodes, products)
    require(current.keys() == products.keys(), "Missing product from material build")
    old_text = meaning(old_nodes, products, include_tags=False)
    new_text = meaning(new_nodes, products, include_tags=False)
    labels = {k for k in products if items[k]["route"] == "check_tags" and items[k]["in_expert"]
              and current[k] != prior.get(k) and old_text.get(k) == new_text[k]}
    changed = {k: v for k, v in products.items()
               if k not in labels and (current[k] != prior.get(k) or not items[k]["in_expert"])}
    response = generate(cfg, target, changed) if changed else None
    decisions = {}
    for sku, product in products.items():
        row = items[sku]
        generated = sku in changed
        action = "bind_evidence" if generated else "labels" if sku in labels else "reuse"
        if not row["in_grant"]:
            action = "factory_only"
        decisions[sku] = dict(content=content(product), route=row["route"], action=action,
                              generated=generated, evidence_id=row["evidence_id"],
                              previous=prior.get(sku), current=current[sku],
                              state=response["bundles"][sku]["state"] if generated else "existing")
    result = dict(category_code=code, project_id=receipt["project_id"], version=receipt["version"],
                  directory=str(target), facts=digest(target / "facts-check.json"),
                  profiles=digest(target / "profiles.json") if response else None, decisions=decisions)
    write(target / "resolution.json", result)
    return result


def process(site, plan, alignment, policy, run):
    from weekly_factory import inputs
    from weekly_inputs import pinned
    cfg = policy["materials"]
    index = Path(site["state"]) / "material-catalog.json"
    catalog = read(index) if index.exists() else {}
    folder = Path(plan["reports"]["path"]).parent
    reports = pinned(plan["reports"])
    work = run / "materials"
    work.mkdir()
    changes, pending = {}, {}
    for code, anchor in policy["categories"].items():
        row = alignment["categories"][code]
        items = {i["sku"]: i for i in row["pending"]}
        if not items:
            continue
        packet = read(folder / code / "review.json")
        require(digest(folder / code / "review.json") == reports[code]["review"]
                and packet["profiles"].keys() == items.keys(), "Changed review packet")
        existing = catalog.get(code, {})
        key = hash_of([anchor["graph"], row["grant"], cfg["release"], cfg["engine"]])
        delta = {k: v for k, v in packet["profiles"].items() if not reusable(existing.get(k), key, v)}
        if not delta:
            continue
        frozen, *_ = inputs(dict(plan, category_code=code, anchor=anchor))
        home = Path(frozen.plan("chain")["facts"]).parents[1]
        receipt = resolve(code, work / code, home, items, delta, cfg, site)
        changes[code] = receipt
        for k, decision in receipt["decisions"].items():
            if decision["action"] == "bind_evidence":
                pending.setdefault(code, {})[k] = dict(evidence=decision["evidence_id"],
                        source=receipt["directory"], prior=decision["previous"], candidate=decision["current"])
            catalog.setdefault(code, {})[k] = dict(key=key, content=decision["content"],
                    directory=receipt["directory"], sha256=digest(work / code / "resolution.json"))
    write(work / "results.json", changes)
    if pending:
        alerts = index.parent / "alerts"
        alerts.mkdir(exist_ok=True)
        atomic(alerts / (run.name + "-evidence.json"), dict(status="pending", category_evidence=pending))
        print("Pending new category evidence", sorted(pending), flush=True)
    write(work / "catalog.json", catalog)
    return catalog


def reusable(entry, key, product):
    if not entry or entry["key"] != key or entry["content"] != content(product):
        return False
    root = Path(entry["directory"])
    result = read(root / "resolution.json")
    require(digest(root / "resolution.json") == entry["sha256"]
            and result["decisions"][product["profile"]["sku"]]["content"] == entry["content"]
            and digest(root / "facts-check.json") == result["facts"]
            and (not result["profiles"] or digest(root / "profiles.json") == result["profiles"]),
            "Missing checked profile material")
    return True


def commit(site, catalog):
    atomic(Path(site["state"]) / "material-catalog.json", catalog)
