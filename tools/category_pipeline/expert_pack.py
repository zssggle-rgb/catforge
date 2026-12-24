"""Build an immutable private reader bundle. Promotion is a separate operation."""
import argparse
import re
import shutil
import tempfile
from pathlib import Path
from typing import TypedDict

import snapshot_order
import evidence_scope
from intake import identifier, read, require
from run import digest, fingerprint, write_state
from snapshot_sources import recheck

SCHEMA = "category-expert-v1"
LAYERS = ("emerging", "basis", "differences", "roles", "facts", "comparisons", "grounding",
          "peers", "purposes", "comparison", "needs", "claims")
PARTS = {**{k: (k, "graph") for k in LAYERS}, "markets": ("chain", "markets"), "values": ("chain", "values")}


class Release(TypedDict):
    schema: str
    project_id: str
    category_code: str
    version: str
    edition: str
    commit: str
    packager_sha256: str
    acceptance_sha256: str
    source_sha256: str
    files: dict[str, str]


def verify(directory: Path, checksum: str) -> Release:
    """No source directories or database access needed after publication."""
    report = read(directory / "manifest.json", checksum)
    names = {"snapshot.json"} | {k + ".json" for k in PARTS}
    require(report["schema"] == SCHEMA and report["files"].keys() == names
            and {p.name for p in directory.iterdir()} == names | {"manifest.json"}, "Unexpected package files")
    graph = read(directory / "snapshot.json", report["files"]["snapshot.json"])
    require(graph["schema"] == "category-snapshot-v1" and graph["confidence"] == "evidence_only"
            and graph["review_status"] == "candidate" and graph["edition"] == report["edition"]
            == fingerprint([graph["scope"], graph["assets"]])
            and all(graph["scope"][k] == report[k] for k in ("category_code", "project_id", "version")),
            "Mixed edition or altered review boundary")
    coverage = graph["coverage"]
    require(len(graph["products"]) == coverage["profiles"] > 0
            and coverage["profiles"] + len(coverage["market_only"]) == coverage["roster"]
            and not graph["products"].keys() & set(coverage["market_only"]), "Incomplete candidate")
    for name, (layer, part) in PARTS.items():
        path = directory / (name + ".json")
        require(path.is_file() and not path.is_symlink() and digest(path) == report["files"][path.name]
                == graph["assets"][layer]["files"][part], "Layer mismatch " + name)
    return report


def decision_support(doc: dict) -> dict[str, list[str]]:
    """Retain only reviewed reason → point membership, never review prose or proposals."""
    review = doc["provenance"]
    reasons = doc["groups"]["reasons"]
    pending = set(review["pending"])
    if (review["source_conflicts"] or review["unresolved"] or
            any(k != "position" and not re.fullmatch("[RSH][0-9]+", k) for k in pending)):
        return {}
    accepted = {}
    for h, item in reasons["value"]["whole"].items():
        if h in pending or h in reasons["view"]["disagreements"]:
            continue
        points = set(item["points"]) - pending - set(review["removed_support"].get(h, ()))
        if points:
            accepted[h] = sorted(points)
    return accepted


def scope_products(graph: dict, path: Path, profiles=None) -> dict:
    """Materialise inside the signed snapshot. Readers never open a factory directory."""
    asset = graph["assets"]["intake"]
    source = read(path, asset["sha256"])
    require(source["order"]["run_id"] == asset["run"] and source["scope"] == graph["scope"],
            "接入批次或范围不符")
    products = {}
    for sku, row in graph["products"].items():
        identifier(sku)
        doc = read(path.with_name("sku-" + sku + ".json"), source["accepted"][sku]["sha256"])
        require(doc["identity"]["sku"] == sku and doc["source_sha256"] == row["source"] and
                all(doc["identity"].get(k) == v for k, v in graph["scope"].items()), "接入资料串款或混版")
        if profiles is None:
            products[sku] = dict(row, decision_support=decision_support(doc),
                                 decision_holds=sorted(doc["provenance"]["pending"]))
            continue
        b = profiles[sku]
        require(b["source_sha256"] == row["source"] and b["identity"] == doc["identity"], "证据范围混款")
        scope = evidence_scope.resolve(doc, b["conflicts"])
        products[sku] = dict(row, evidence_scope=scope, decision_support=evidence_scope.support(scope),
                             decision_holds=scope["holds"])
    return products


def build(proof_path: Path, checksum: str, workspace: Path, destination: Path) -> str:
    proof = read(proof_path, checksum)
    require(proof["decision"] == "pass" and proof["reviewer"]
            and all(proof["checks"].get(k) is True for k in snapshot_order.CHECKS), "Unaccepted source")
    path = Path(proof["manifest"])
    batch = read(path, proof["sha256"])
    require(batch["order"]["stage"] == "full" and re.fullmatch("[0-9a-f]{40}", batch["commit"]),
            "Full, versioned graph required")
    graph = snapshot_order.readback(path, proof["sha256"], workspace)
    assets = graph["assets"]
    recheck(assets)
    # The edition explicitly excludes filesystem pointers. Keep all 16 provenance pins.
    portable = {**graph, "assets": {k: {p: v for p, v in row.items() if p != "manifest"}
                                    for k, row in assets.items()}}
    if "intake" in assets:
        basis = assets["basis"]
        profiles = read(Path(basis["manifest"]).with_name("graph.json"), basis["files"]["graph"])["profiles"]
        portable["products"] = scope_products(graph, Path(assets["intake"]["manifest"]), profiles)
    scope = graph["scope"]
    require(not destination.exists() and not destination.is_symlink(), "Destination occupied")
    with tempfile.TemporaryDirectory(dir=destination.parent) as staging:
        folder = Path(staging) / "bundle"
        folder.mkdir()
        write_state(folder / "snapshot.json", portable)
        for name, (layer, part) in PARTS.items():
            src = Path(assets[layer]["manifest"]).with_name(part + ".json")
            require(src.is_file() and not src.is_symlink(), "Invalid layer")
            shutil.copyfile(src, folder / (name + ".json"))
        report = Release(schema=SCHEMA, edition=graph["edition"], project_id=scope["project_id"],
                         category_code=scope["category_code"], version=scope["version"],
                         commit=batch["commit"], packager_sha256=digest(Path(__file__)),
                         acceptance_sha256=checksum, source_sha256=proof["sha256"],
                         files={f.name: digest(f) for f in sorted(folder.iterdir())})
        write_state(folder / "manifest.json", report)
        pin = digest(folder / "manifest.json")
        verify(folder, pin)
        for f in folder.iterdir():
            f.chmod(0o400)
        folder.rename(destination)
        return pin


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proof", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("workspace", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    print(build(args.proof, args.sha256, args.workspace, args.destination))
