"""Resolve one accepted lineage. Never discover upstream runs by date or by directory search."""
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

import chain_inputs
import role_emerging_order as supply
import segment_verify
from intake import identifier, read, require
from run import digest, fingerprint


class Asset(TypedDict):
    manifest: str
    sha256: str
    run: str
    program: str
    files: dict[str, str]


@dataclass
class Sources:
    scope: dict
    assets: dict[str, Asset]
    basis: dict
    supply: dict
    intake: dict
    roster: dict
    markets: dict
    purposes: dict
    peers: dict
    facts: dict
    roles: dict
    differences: dict
    weekly_rows: int
    limits: dict[str, list[str]]

    def edition(self):
        # Transport paths, audit sample and dispatch ID are not the business version.
        return fingerprint([self.scope, {key: {k: v for k, v in entry.items() if k != "manifest"}
                                         for key, entry in self.assets.items()}])


# Child plan field, upstream output directory. The old chain contributes ONLY values and markets.
PARENTS = (
    ("plan", "differences"), ("plan", "roles"), ("plan", "facts"), ("plan", "comparisons"),
    ("plan", "grounding"), ("peer_plan", "peers"), ("field_plan", "purposes"),
    ("evidence_plan", "comparison"), ("baseline", "chain"), ("needs", "needs"),
)


def _asset(path, sha, report, parts, plan):
    name = identifier(report["order"]["run_id"])
    require(name == plan["run_id"] and path.parent.name == name, "版本清单与批次不符")
    files = report.get("files", {})
    pins = {k: files[k] if k in files else report[k + "_sha256"] for k in parts}
    return Asset(manifest=str(path), sha256=sha, run=name, program=plan["program_sha256"], files=pins)


def _raw_asset(plan: dict, kind: str) -> Asset:
    pin = plan[kind + "_sha256"]
    source = read(Path(plan[kind]), pin)
    run = source.get("event") or source.get("batch_key")
    # A verified, unpublished ledger has no release event. Identify the exact
    # manifest, including reconciliation and file hashes, without minting one.
    if (not run and kind == "metrics" and source.get("published") is False
            and source.get("status") == "verified"):
        run = "verified-" + pin
    require(isinstance(run, str) and run.strip(), "原始资料缺少可追溯的批次")
    return Asset(manifest=plan[kind], sha256=pin, files={}, run=run, program="")


def _parents(plan):
    for link, stage in PARENTS:
        key = "report_sha256" if stage == "needs" else (
            link.removesuffix("plan") + "manifest_sha256" if link.endswith("_plan") else "manifest_sha256")
        pin = plan[key]
        path = Path(plan[link])
        plan_sha = plan[link + "_sha256"]
        plan = read(path, plan_sha)
        manifest = path.parent / stage / identifier(plan["run_id"]) / "manifest.json"
        report = read(manifest, pin)
        require(report["order"]["plan_sha256"] == plan_sha and report["order"]["action"] == plan["action"],
                "父阶段计划或动作不一致")
        yield stage, manifest, pin, report, plan


def _check(path, pin):
    require(not path.is_symlink() and digest(path) == pin, f"版本内容已变更 {path.name}")


def recheck(assets):
    for entry in assets.values():
        path = Path(entry["manifest"])
        _check(path, entry["sha256"])
        for key, sha in entry["files"].items():
            _check(path.parent / (key + ".json"), sha)


def limitations(doc):
    """Name the restrictions already present in compact-v2. Do not rescore a profile."""
    source, groups = doc["provenance"], doc["groups"]
    view = groups["reasons"]["view"]
    flags = {k: source.get(k) for k in ("pending", "unresolved", "removed_support", "source_conflicts")}
    flags.update({k: groups["product"].get(k) for k in ("unaccounted", "withheld_fields", "withheld")})
    flags.update(held=groups["links"]["value"]["held"], unpaired=groups["links"]["unpaired"],
                 unranked=view.get("uncovered_core"), disagreement=view.get("disagreements"),
                 core_without_standard=any(not x["standards"] for x in groups["reasons"]["value"]["whole"].values()
                                           if x["role"] == "核心"))
    return sorted(k for k, v in flags.items() if v)


def load(ref, workspace) -> Sources:
    # Reuse the existing independent validators, receipts and per-SKU evidence checks.
    last, emerging, path = supply._accepted(ref, workspace, supply.ACTION, supply.CHECKS)
    plan = read(path.parents[2] / "plan.json", last["order"]["plan_sha256"])
    require(last["program_sha256"] == plan["program_sha256"] == supply.program_hash()
            and last["commit"] == plan["commit"] and last["skus"] == sorted(plan["skus"]),
            "末端程序或名单不符")
    data = supply.inputs(plan, workspace)
    basis = data["basis"]
    population = sorted(basis["profiles"])
    require(last["skus"] == population and last["scope"] == data["scope"]
            and last["source"] == data["pins"] and emerging["anchors"] == population
            and supply.audit.verify(emerging, data, population) == last["counts"], "新兴候选来源或复验不符")
    assets = {"emerging": _asset(path, read(Path(ref["path"]), ref["sha256"])["sha256"],
                                 last, ["graph"], plan)}
    proof = read(Path(plan["basis"]["path"]), plan["basis"]["sha256"])
    path = Path(proof["manifest"])
    report = read(path, proof["sha256"])
    prior = read(path.parents[2] / "plan.json", report["order"]["plan_sha256"])
    assets["basis"] = _asset(path, proof["sha256"], report, ["graph"], prior)
    graphs = {}
    for stage, manifest, pin, report, parent in _parents(prior):
        require(report["status"] == "candidate" and report["order"]["stage"] == "full"
                and report["scope"] == data["scope"] and report["skus"] == population
                and sorted(parent["skus"]) == population, "混入小样、异版或异范围 " + stage)
        parts = ("values", "markets") if stage == "chain" else ("graph",)
        assets[stage] = _asset(manifest, pin, report, parts, parent)
        if stage in {"peers", "purposes", "facts", "roles", "differences", "chain"}:
            part = "markets" if stage == "chain" else "graph"
            graphs[stage] = read(manifest.parent / (part + ".json"), assets[stage]["files"][part])
        if stage == "chain":
            baseline = parent
        if stage == "needs":
            needs = parent
    # These two audits are not implied by the latest comparison projection.
    inputs = chain_inputs.load(baseline)
    segment_verify.verify(graphs["chain"], inputs)
    require(inputs["scope"] == data["scope"] and inputs["weekly"] == data["weekly"]
            and sorted(inputs["docs"]) == population, "市场或单款来源不符")
    path = Path(needs["claims_manifest"])
    report = read(path, needs["claims_sha256"])
    claims = read(path.parents[2] / "plan.json", report["order"]["plan_sha256"])
    assets["claims"] = _asset(path, needs["claims_sha256"], report, ["graph"], claims)
    intake = read(Path(needs["manifest"]), needs["manifest_sha256"])
    assets["intake"] = _asset(Path(needs["manifest"]), needs["manifest_sha256"], intake, [], intake["order"])
    for kind in ("facts", "metrics"):
        # A raw fact snapshot and the projected competition facts are distinct assets.
        assets["raw_" + kind] = _raw_asset(baseline, kind)
    recheck(assets)
    return Sources(data["scope"], assets, basis, emerging, intake, inputs["roster"], graphs["chain"],
                   graphs["purposes"], graphs["peers"], graphs["facts"], graphs["roles"],
                   graphs["differences"], len(data["weekly"]),
                   {s: limitations(doc) for s, doc in inputs["docs"].items()})
