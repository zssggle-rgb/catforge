"""Deterministic review packages. Replay always uses the supplied frozen source, never a live DB."""

import hashlib
import json
import tempfile
from dataclasses import asdict
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from .availability import attach_availability
from .bands import attach_bands
from .bindings import tool_refs
from .evidence import Evidence, attach
from .graph import SIGNATURES, build_graph, coverage, trace
from .pool import attach_profiles
from .supplement import attach_supplement
from .indicators import CODES, SPECS, register
from .measures import results
from .sources import identities, require
from .weekly import observations


def _encode(name, data):
    if name.endswith(".jsonl"):
        return "".join(canonical(row) + "\n" for row in data).encode()
    return (canonical(data) + "\n").encode()


def compile_files(cfg, frozen, receipt=None, evidence: Evidence | None = None):
    roster = identities(frozen)
    weekly, ledger, counts = observations(cfg, frozen, roster)
    tools = tool_refs(cfg, frozen, roster, ledger, receipt)
    digest = evidence.digest if evidence else None
    pooled = evidence is not None and evidence.pool is not None
    if pooled:
        digest = hash_of([digest, [asdict(s) for s in SPECS]])
    graph = build_graph(cfg, frozen, roster, weekly, tools, digest)
    supplement = attach(graph, cfg, roster, ledger, evidence) if evidence else None
    if evidence and evidence.pool is not None:
        attach_profiles(graph, cfg, roster, evidence)
        attach_supplement(graph, evidence.pool)
        supplement["pool"] = evidence.pool["summary"]
        register(graph)
        basis = evidence.domain.get("segmentation")
        stamp = hash_of(basis) if basis else None
        require(stamp == supplement["pool"].get("market_basis_sha256"), "Changed price boundaries")
        if stamp:
            supplement["sources"]["members"]["market_basis_sha256"] = stamp
        attach_bands(graph, evidence.domain)
    if evidence and evidence.inventory is not None:
        supplement["sources"]["inventory"] = attach_availability(
            graph, cfg, roster, ledger, evidence.inventory, frozen.weeks, bool(evidence.domain))
    nodes, edges = graph.records()
    report = coverage(roster, frozen.weeks, ledger)
    records = {
        "nodes.jsonl": nodes, "edges.jsonl": edges, "weekly.jsonl": weekly,
        "reconciliation.jsonl": ledger, "roster.jsonl": list(roster.values()),
        "coverage.json": report, "tools.json": tools,
    }
    if supplement:
        records["evidence.json"] = supplement
    if pooled:
        records["measures.jsonl"] = results(graph, roster, ledger, evidence, frozen.weeks, supplement["sources"])
    files = {name: _encode(name, data) for name, data in records.items()}
    manifest = dict(**graph.scope, input_sha256=frozen.digest, catalog_digest=hash_of(cfg.catalog),
                    receipt_digest=hash_of(receipt) if receipt else None, weeks=frozen.weeks,
                    identities=report["identities"], weekly=counts, nodes=len(nodes), edges=len(edges),
                    evidence_id=frozen.digest, confidence_basis="identity_match_and_sql_reconciliation",
                    files={name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()})
    if digest:
        manifest["supplement_digest"] = evidence.digest
    if pooled:
        manifest["pool"] = evidence.pool["summary"]
        manifest["indicators"] = sorted(CODES)
        manifest["purchase_manifest"] = evidence.domain["manifest"]
    files["manifest.json"] = _encode("manifest.json", manifest)
    return files


def write_package(folder: Path, files):
    require(not folder.exists() and not folder.is_symlink(), "Output must be new")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        for name, raw in files.items():
            require(name == Path(name).name, "Invalid package entry")
            (Path(tmp) / name).write_bytes(raw)
        Path(tmp).rename(folder)


def _lines(data):
    return [json.loads(line) for line in data.splitlines()]


def validate_links(manifest, nodes, edges, ledger):
    """Check the serialized graph, independently of the builder's in-memory indices."""
    scope = ("project_id", "category_code", "version", "batch_id", "review_status")
    require(all(all(r[k] == manifest[k] for k in scope) for r in nodes + edges), "Graph scope mismatch")
    ids = {n["id"] for n in nodes}
    links = {(e["from"], e["kind"], e["to"]) for e in edges}
    require(len(ids) == len(nodes) == manifest["nodes"] and len(links) == len(edges) == manifest["edges"],
            "Graph count mismatch")
    require(all(a in ids and b in ids for a, _, b in links), "Dangling graph link")
    expected = set(SIGNATURES)
    if "pool" in manifest:
        require(set(manifest["indicators"]) == CODES, "Incomplete indicators")
        expected.update(CODES)
    require({n["id"] for n in nodes if n["kind"] == "metric"} == {"metric:" + k for k in expected},
            "Missing metric")
    for code in expected:
        prefix = "metric:" + code
        require(sum(a == prefix and kind == "defined_by" for a, kind, _ in links) == 1, "Invalid definition")
        lineage = trace(nodes, edges, prefix)
        require(any(n["id"] == "batch:input" for n in lineage["nodes"]), "Missing lineage")
    require(len(ledger) == manifest["weekly"]["groups"] ==
            len({(r["sku"], r["week"], r["channel"]) for r in ledger}), "Duplicate fact key")
    for row in ledger:
        require(("sku:" + row["sku"], "has_observation", "observation:" + row["evidence_id"]) in links,
                "Missing observation")


def verify(folder, cfg, frozen, receipt=None, evidence=None):
    expected = compile_files(cfg, frozen, receipt, evidence)
    require(not folder.is_symlink() and {p.name for p in folder.iterdir()} == expected.keys(),
            "Unexpected package contents")
    files = {}
    for name, raw in expected.items():
        path = folder / name
        require(path.is_file() and not path.is_symlink(), "Expected regular file")
        files[name] = path.read_bytes()
        require(files[name] == raw, "Replay mismatch: " + name)
    manifest = json.loads(files["manifest.json"])
    nodes, edges = (_lines(files[name + ".jsonl"]) for name in ("nodes", "edges"))
    ledger = _lines(files["reconciliation.jsonl"])
    validate_links(manifest, nodes, edges, ledger)
    return manifest, nodes, edges, ledger


def lineage(result, start, reverse=False, sku=None):
    manifest, nodes, edges, ledger = result
    graph = trace(nodes, edges, start, reverse)
    if sku:
        require(any(n["id"] == "sku:" + sku for n in nodes), "Unknown SKU")
        graph["observations"] = [r for r in ledger if r["sku"] == sku]
        graph["requested_weeks"] = manifest["weeks"]
        status = next((n for n in nodes if n["id"] == "availability:" + sku), None)
        if status:
            graph["availability"] = status["data"]
    return graph
