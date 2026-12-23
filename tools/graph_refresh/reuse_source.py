"""Read-only, version-pinned inputs for a candidate profile overlay."""
from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import TypedDict

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.sources import require

from .engine import bundle, digest
from .impact_check import check
from .impact_source import Case, batches
from .profile_impact import assess
from .sources import read


class Baseline(TypedDict):
    source: dict
    impact: dict
    before: dict
    product: dict
    facts: list[dict]
    definitions: list[dict]
    direct: list[dict]
    points: dict
    choices: list[dict]
    expert: dict | None


def _sha(path):
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def _rows(path, keys):
    tokens = tuple(k.encode() for k in keys)
    if tokens:
        with path.open("rb") as fh:
            for line in fh:
                if any(t in line for t in tokens):
                    yield json.loads(line)


def _layers(folder, release):
    layers = {}
    spec = dict(release["knowledge"], choice=release["choices"],
                facts=dict(package=release["facts"], manifest_sha256=release["scope"]["fact_manifest_hash"]))
    for name, binding in spec.items():
        layer = folder / binding["package"]
        manifest = read(layer / "manifest.json")
        require(hash_of(manifest) == binding["manifest_sha256"], "Unbound graph layer")
        for key, sha in manifest["output_sha256"].items():
            # The approved comparison export carries only directed edges.
            if name == "choice" and key != "edges.jsonl":
                continue
            if key in ("nodes", "edges") or key.endswith(".jsonl"):
                path = layer / (key if key.endswith(".jsonl") else key + ".jsonl")
                require(_sha(path) == sha, "Changed graph layer")
        layers[name] = layer
    return layers


def _pack(path, expected, selected):
    require(_sha(path) == expected, "Wrong expert edition")
    manifest = read(path)
    category = manifest["category_code"]
    require(category in selected and manifest["schema"] == "category-expert-v1", "Unexpected pack")

    def layer(name):
        file = path.parent / name
        require(_sha(file) == manifest["files"][name], "Changed expert layer")
        return read(file)

    snapshot = layer("snapshot.json")
    basis = layer("basis.json")
    require(snapshot["edition"] == manifest["edition"] and basis["scope"] == snapshot["scope"]
            and all(snapshot["scope"][k] == manifest[k] for k in ("category_code", "project_id", "version")),
            "Mixed expert editions")
    result = {}
    for sku in selected[category]:
        if sku in snapshot["products"]:
            card = snapshot["products"][sku]
            profile = basis["profiles"][sku]
            require(profile["source_sha256"] == card["source"], "Wrong basis")
            result[sku] = dict(pack=expected, card=card, profile=profile)
    return category, result


def _take(folder, layers, group, cases, expert):
    picked = {r["sku"]: r for r in group["rows"] if r["action"] in ("reuse", "local_evidence")}
    facts, points = defaultdict(list), defaultdict(dict)
    for n in _rows(layers["facts"] / "nodes.jsonl", picked):
        s = n["data"].get("model_code")
        if s in picked and (n["kind"] in ("sku", "parameter") or "slot" in n["data"]):
            facts[s].append(n)
    changed = {n["id"]: s for s in picked for n in facts[s]
               if n["kind"] == "parameter" and n["data"]["field"] in picked[s]["fields"]}
    for n in _rows(layers["parsed"] / "nodes.jsonl", picked):
        s = n["data"].get("sku")
        if s in picked:
            points[s][n["id"]] = n["data"]
    definitions, direct = defaultdict(list), defaultdict(list)
    for name, layer in layers.items():
        if name == "facts":
            continue
        for edge in _rows(layer / "edges.jsonl", changed):
            for key in (k for k in changed if k in canonical(edge)):
                target = definitions if name == "industry" and edge["from"] == key else direct
                target[changed[key]].append(dict(layer=name, parameter=key, edge=edge))
    index = {k: v for rows in points.values() for k, v in rows.items()}
    for edge in _rows(layers["parsed"] / "edges.jsonl", {i.split("-")[0] for i in index}):
        if edge["from"] not in index:
            continue
        for ev in edge["evidence"]:
            if ev.get("relation") == "提炼自":
                # A repeated snippet can have multiple independent selling point consumers.
                index[edge["from"]].setdefault("_references", []).append(ev)
    pairs = {tuple(p) for r in picked.values() for p in r["existing_directions"]}
    ids = [n["id"] for s in picked if picked[s]["fields"] for n in facts[s] if n["kind"] == "sku"]
    own = read(folder / "own-choices.json")
    choices = own["edges"] + own.get("peer_increment", {}).get("edges", [])
    choices.extend(ev["detail"] for edge in _rows(layers["choice"] / "edges.jsonl", ids)
                   for ev in edge["evidence"] if "detail" in ev)
    directions = [x for x in choices if (x["anchor"], x["peer"]) in pairs]
    directions.sort(key=lambda x: (x["anchor"], x["peer"], x["channel"], hash_of(x)))
    for s, impact in picked.items():
        case: Case = cases[s]
        yield Baseline(source=group["source"], impact=impact, before=case.before, product=case.product,
                       facts=facts[s], points=points[s], definitions=definitions[s], direct=direct[s],
                       choices=[x for x in directions if s in (x["anchor"], x["peer"]) and impact["fields"]],
                       expert=expert.get(s))


def freeze(config: Path, batch: Path, plan: dict, packs=()):
    """Bind both the previous decision and the actual release, including non-targets."""
    site = read(config)
    checkpoint = Path(site["state"]) / "checkpoint.json"
    start = digest(checkpoint)
    active = (Path(site["app"]) / "active").resolve()
    groups = plan["categories"]
    cases = {}
    for proof, items in batches(config, batch):
        code = proof["category_code"]
        rows = groups[code]["rows"]
        check(proof, items, rows)
        require(canonical(groups[code]) == canonical(dict(source=proof, rows=[assess(c) for c in items])),
                "Decision no longer reproducible")
        cases[code] = {c.sku: c for c in items}
    totals = Counter(r["action"] for g in groups.values() for r in g["rows"])
    require(plan["counts"] == dict(totals) and plan["batch"] == batch.name and plan["schema"] == "profile-impact/v1"
            and plan["review_status"] == "pending" and cases.keys() == groups.keys(), "Wrong impact plan")
    bindings, experts = {}, {}
    for path, sha in packs:
        code, profiles = _pack(Path(path), sha, cases)
        require(code not in experts, "Duplicate expert edition")
        bindings[code], experts[code] = sha, profiles
    roots, products = {}, []
    for code in sorted(site["markets"]):
        folder = bundle(site, code).resolve()
        release = read(folder / "release.json")
        scope = release["scope"]
        layers = _layers(folder, release)
        weekly = folder / "metric-weekly.json"
        require(scope["category_code"] == code and _sha(weekly) == release["metric_weekly_sha256"]
                and digest(folder / "own-choices.json") == release["own_choices_sha256"], "Changed release")
        roots[code] = dict(release=digest(folder / "release.json"), count=len(read(weekly)["roster"]))
        if code in groups:
            require(scope["instance"] == groups[code]["source"]["instance"], "Wrong instance")
            products.extend(_take(folder, layers, groups[code], cases[code], experts.get(code, {})))
    require(digest(checkpoint) == start and (Path(site["app"]) / "active").resolve() == active,
            "Release changed during extraction")
    return dict(schema="reuse-input/v1", batch=batch.name, impact=hash_of(plan), checkpoint=start,
                packs=bindings, roots=roots, products=products)
