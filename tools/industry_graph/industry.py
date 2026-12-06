"""Build, publish or verify an industry knowledge release using a category research configuration."""

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import uuid
from collections import Counter
from pathlib import Path

from graph import Builder, Facts, Graph, RESEARCH_SECTIONS, require
from publish import Projection, canonical, deliver, digest, hash_of, literal, load_package
from team_mcp import check_page

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/category_research"))
from field_dictionary import load_dictionary


def read(path):
    return json.loads(path.read_text())


def paths(config, bindings, replay=False, research_only=False):
    category = read(config)
    options = read(config.parent / category["industry_graph"])
    local = read(bindings) if bindings else {}
    require(
        set(local) <= set(options) | {"target", "expected_target_name", "source_id"},
        "Unrecognized deployment binding",
    )
    options.update(local)
    scope = category["scope"]
    for k in ("research", "sku_index", "interpretation", "facts", "packages", "target"):
        if k in options:
            if (replay and k != "target") or (research_only and k != "research"):
                continue
            expanded = os.path.expandvars(options[k])
            require(expanded and "$" not in expanded, "Unresolved input location: " + k)
            value = expanded.format_map(scope)
            path = Path(value).expanduser()
            options[k] = path if path.is_absolute() else (bindings or config).parent / path
    options["graph_code"] = options["graph_code"].format_map(scope).lower()
    options["graph_name"] = options["graph_name"].format_map(scope)
    require(re.fullmatch("[a-z0-9-]+", options["graph_code"]), "Invalid graph code")
    return category, options


def review_template(config, bindings):
    category, options = paths(config, bindings, research_only=True)
    report = read(options["research"])
    require(
        report["schema_version"] == 2
        and all(report["scope"][k] == category["scope"][k] for k in ("project_id", "category_code", "version")),
        "Research scope or format differs",
    )
    records = [r["id"] for section in RESEARCH_SECTIONS for r in report[section]]
    require(len(records) == len(set(records)), "Duplicate research record")
    template = dict(
        run_id=report["run_id"],
        research_sha256=hash_of(report),
        edition=report["scope"]["version"],
        previous=None,
        records={rid: {"pending": True} for rid in records},
        mentions=[],
    )
    if "field_dictionary" in category:
        template["field_dictionary_version"] = read(config.parent / category["field_dictionary"])["version"]
    return template


def freeze(directory, files):
    directory.parent.mkdir(parents=True, exist_ok=True)
    if directory.exists():
        require(
            all((directory / k).is_file() and (directory / k).read_bytes() == v for k, v in files.items()),
            "Version already exists with different contents",
        )
        return
    with tempfile.TemporaryDirectory(dir=directory.parent) as tmp:
        stage = Path(tmp) / "release"
        stage.mkdir(mode=0o700)
        for name, content in files.items():
            (stage / name).write_bytes(content)
        try:
            stage.rename(directory)
        except OSError:
            if not directory.is_dir():
                raise
            freeze(directory, files)


def prepare(config, bindings):
    category, opt = paths(config, bindings)
    report, mapping = read(opt["research"]), read(opt["interpretation"])
    scope = report["scope"]
    require(
        report["schema_version"] == 2 and report["review_status"] in ("candidate", "approved"),
        "Unsupported research package",
    )
    require(
        all(scope[k] == category["scope"][k] for k in ("category_code", "project_id", "version")),
        "Research scope differs",
    )
    fact_cfg, fact_manifest, nodes, _ = load_package(ROOT / category["fact_config"], opt["facts"])
    require(
        fact_manifest["batch_key"] == scope["snapshot"]
        and fact_manifest["category"] == scope["category_code"]
        and fact_cfg["project_id"] == scope["project_id"],
        "Fact configuration or snapshot differs",
    )
    for source in report["sources"]:
        if source["location"].startswith("fact-pack:"):
            require(source["location"] == "fact-pack:" + scope["snapshot"], "Foreign fact source")
    with opt["sku_index"].open() as index:
        facts = Facts(fact_cfg, fact_manifest, nodes, index)
    version = mapping.get("edition", scope["version"])
    require(isinstance(version, str) and version.strip(), "Missing edition")
    g = Graph(scope, opt["graph_name"], facts, version)
    dictionary = None
    if "field_dictionary_version" in mapping:
        dictionary = load_dictionary(config, report, fact_cfg)
        require(dictionary.stamp["version"] == mapping["field_dictionary_version"], "Field dictionary version differs")
    audit = Builder(report, mapping, g, dictionary).build()
    metadata = dict(previous=mapping.get("previous"), review_status=report["review_status"],
                    run_id=report["run_id"], research_hash=hash_of(report), interpretation_hash=hash_of(mapping),
                    fact_manifest_hash=hash_of(fact_manifest), sku_index_hash=hashlib.sha256(opt["sku_index"].read_bytes()).hexdigest())
    if dictionary:
        metadata["field_dictionary"] = dictionary.stamp
    return freeze_graph(g, opt, fact_cfg, version, audit, metadata)


def freeze_graph(g, opt, fact_cfg, version, audit, metadata):
    scope, facts = g.scope, g.facts
    batch = hash_of([scope["project_id"], scope["category_code"], opt["graph_code"], version])
    cfg = projection_config(fact_cfg, opt)
    rows = sorted(g.nodes.values(), key=lambda n: n["id"])
    edges = [g.edges[k] for k in sorted(g.edges)]
    refs = sorted(facts.used.values())
    files = {
        k: "".join(canonical(row) + "\n" for row in values).encode()
        for k, values in (("nodes.jsonl", rows), ("edges.jsonl", edges), ("fact-references.jsonl", refs))
    }
    files["review.json"] = (canonical(audit) + "\n").encode()

    def sha(value):
        return hashlib.sha256(value).hexdigest()

    manifest = dict(
        schema_version=1,
        batch_key=batch,
        graph=opt["graph_code"],
        version=version,
        scope=scope,
        **metadata,
        nodes=dict(Counter(n["kind"] for n in rows)),
        edges=dict(Counter(e["kind"] for e in edges)),
        fact_references=len(refs),
        output_sha256={k: sha(v) for k, v in files.items()},
    )
    directory = opt["packages"] / opt["graph_code"] / batch
    files["manifest.json"] = (canonical(manifest) + "\n").encode()
    freeze(directory, files)
    return opt, cfg, manifest, make_projection(cfg, manifest, rows, edges, refs), directory


def projection_config(fact_cfg, opt):
    cfg = {
        **fact_cfg,
        "publish": {**fact_cfg["publish"], "graph_code": opt["graph_code"], "graph_name": opt["graph_name"]},
        "publication_scope": {**fact_cfg["publication_scope"], "native_link_source": opt["link_source"]},
    }
    for key in ("source_id", "expected_target_name"):
        if key in opt:
            cfg["publish"][key] = opt[key]
    return cfg


def make_projection(cfg, manifest, rows, edges, refs):
    p = Projection(cfg, manifest, rows, edges, refs)
    example = next((e for e in edges if any(v["relation"] == "对照款" for v in e["evidence"])), None)
    if example:
        p.example = [p.by_id[example[k]] for k in ("from", "to")]
    return p


def replay_package(config, bindings, directory):
    from review import load_config

    category, opt = paths(config, bindings, replay=True)
    cfg = projection_config(load_config(ROOT / category["fact_config"])[0], opt)
    return read_archive(category["scope"], opt, cfg, directory)


def read_archive(expected_scope, opt, cfg, directory):
    manifest = read(directory / "manifest.json")
    scope = manifest["scope"]
    require(
        scope["project_id"] == expected_scope["project_id"]
        and scope["category_code"] == expected_scope["category_code"]
        and manifest["graph"] == opt["graph_code"]
        and manifest["schema_version"] == 1
        and manifest["batch_key"]
        == hash_of([scope["project_id"], scope["category_code"], opt["graph_code"], manifest["version"]]),
        "Release belongs to a different graph",
    )
    contents = {}
    for filename in ("nodes.jsonl", "edges.jsonl", "fact-references.jsonl", "review.json"):
        raw = (directory / filename).read_bytes()
        require(
            hashlib.sha256(raw).hexdigest() == manifest["output_sha256"][filename], "Damaged package: " + filename
        )
        if filename.endswith(".jsonl"):
            contents[filename] = [json.loads(line) for line in raw.splitlines()]
    p = make_projection(
        cfg, manifest, contents["nodes.jsonl"], contents["edges.jsonl"], contents["fact-references.jsonl"]
    )
    return opt, cfg, manifest, p, directory


def changes(config, bindings, package, previous_package):
    """Compare stable business IDs and list SKU evidence directly associated with changed records."""
    require(package and previous_package, "Changes needs both package directories")
    editions = []
    for directory in (previous_package, package):
        _, _, manifest, _, _ = replay_package(config, bindings, directory)

        def rows(filename):
            with (directory / filename).open() as stream:
                return [json.loads(line) for line in stream]

        contents = rows("nodes.jsonl")
        root = next(n["id"] for n in contents if n["kind"] == "batch")
        nodes = {n["id"]: n for n in contents if n["id"] != root}
        edges = {(e["from"], e["to"]): e["evidence"] for e in rows("edges.jsonl") if e["from"] != root}
        editions.append((manifest, nodes, edges))
    (old, before, prior_edges), (new, after, new_edges) = editions
    require(
        old["batch_key"] == new["batch_key"] or new["previous"] == old["batch_key"],
        "Packages are not consecutive editions",
    )
    added, removed = after.keys() - before.keys(), before.keys() - after.keys()
    modified = {uid for uid in before.keys() & after.keys() if before[uid] != after[uid]}
    touched = added | removed | modified
    affected, observations = set(), []
    for pair in prior_edges.keys() | new_edges.keys():
        values = prior_edges.get(pair, []) + new_edges.get(pair, [])
        observations.extend(values)
        if touched.intersection(pair) or prior_edges.get(pair) != new_edges.get(pair):
            affected.update(v["record"] for v in values if "record" in v)
    return dict(
        previous=old["batch_key"],
        current=new["batch_key"],
        added=sorted(added),
        removed=sorted(removed),
        modified=sorted(modified),
        research_records=sorted(affected),
        directly_referenced_skus=sorted(
            {v["sku"] for v in observations if v.get("record") in affected and v.get("sku")}
        ),
    )


def activate(brain, client, projection, cfg, manifest, publish=True):
    """Switch the reader entry only after all versioned pages and edges passed readback."""
    name = cfg["publish"]["graph_code"]
    slug = "sources/" + cfg["project_id"] + "-" + name + "-current"
    sql = (
        "select json_build_array(frontmatter->>'catforge_graph',compiled_truth,deleted_at) from pages "
        f"where source_id={literal(projection.source)} and slug={literal(slug)}"
    )
    existing = brain.sql(sql)
    header = "# " + cfg["publish"]["graph_name"] + " · 当前版本"
    state = dict(
        graph=name,
        version=manifest["version"],
        entry=projection.root,
        batch=manifest["batch_key"],
        manifest_sha256=hash_of(manifest),
        review_status=manifest["review_status"],
    )
    body = header + "\n\n[[" + projection.root + "]]\n\n" + canonical(state)
    changed = True
    write_options = {}
    if existing:
        owner, old, deleted = json.loads(existing)
        require(owner == name and not deleted, "Current entry is owned by another graph")
        previous = json.loads(old.strip().split("\n\n")[-1])
        changed = previous != state
        if changed:
            prior = client.call("get_page", slug=slug, source_id=projection.source, include_content=True)
            check_page(prior, {"slug": slug, "source": projection.source, "body_sha256": digest(old.strip())})
            if not publish:
                return {"current_entry": slug, "is_current": False, "current_changed": False}
            require(prior.get("revision"), "Current entry revision missing")
            write_options["expected_revision"] = prior["revision"]
        require(
            not changed or previous["batch"] == manifest["previous"],
            "Current version changed; supply its batch as previous",
        )
    if changed:
        require(publish, "Current entry missing")
        content = (
            "---\ntype: "
            + canonical(cfg["publish"]["gbrain_page_type"])
            + "\ntitle: "
            + canonical(header[2:])
            + "\ncatforge_graph: "
            + canonical(name)
            + "\n---\n\n"
            + body
        )
        client.call(
            "put_page",
            source_id=projection.source,
            slug=slug,
            content=content,
            **write_options,
            request_id=str(
                uuid.uuid5(uuid.NAMESPACE_URL, hash_of([slug, manifest["batch_key"], hash_of(manifest), write_options]))
            ),
        )
    check_page(
        client.call("get_page", slug=slug, source_id=projection.source),
        {"slug": slug, "source": projection.source, "body_sha256": digest(body)},
    )
    return {"current_entry": slug, "is_current": True, "current_changed": changed}


def execute(action, config, bindings=None, package=None):
    if action == "review-template":
        require(package is None, "Review templates require a research input")
        return review_template(config, bindings)
    opt, cfg, manifest, projection, directory = (
        replay_package(config, bindings, package) if package else prepare(config, bindings)
    )
    if action == "build":
        return dict(package=str(directory), **manifest)
    receipt = deliver(
        action,
        cfg,
        manifest,
        projection,
        opt.get("target"),
        lambda brain, client, p: activate(brain, client, p, cfg, manifest, action == "publish"),
    )
    return dict(
        **receipt,
        fact_references_verified=manifest["fact_references"],
        version=manifest["version"],
        package=str(directory),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("review-template", "build", "publish", "verify", "changes"))
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--bindings", type=Path)
    parser.add_argument(
        "--package", type=Path, help="Replay a verified archive without re-reading research inputs"
    )
    parser.add_argument("--previous-package", type=Path, help="Predecessor archive for changes")
    args = parser.parse_args()
    if args.action == "changes":
        result = changes(args.config, args.bindings, args.package, args.previous_package)
    else:
        result = execute(args.action, args.config, args.bindings, args.package)
    print(canonical(result))
