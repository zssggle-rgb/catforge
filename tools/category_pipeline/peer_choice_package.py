"""Reproduce the reviewed candidates, check both endpoints, and bind a separate signed increment."""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path

from acceptance import read, require
from own_choice_package import check_edge
from peer_choices import candidates, external
from purchase_graph import build_relations
from run import digest, fingerprint, write_state


def package(root: Path, baseline_sha256: str, output: Path):
    baseline = root / "baseline.json"
    require(digest(baseline) == baseline_sha256, "Wrong frozen baseline")
    output.mkdir(exist_ok=False)
    report = dict(mode="peer_purchase_increment", baseline_sha256=baseline_sha256, categories={})
    rows, targets, by_code, index = [], set(), {}, {}
    for code, old in sorted(read(baseline).items()):
        if not old["targets"]:
            continue
        source = root / "source" / (code + ".json")
        data = read(source)
        folder = root / "calc" / code
        scope = data["scope"]
        require(digest(source) == old["input"] and data["approval_scope"] == old["targets"]
                and data["release"] == old["release"] and code == scope["category_code"], "Changed scope")
        summary = read(folder / "运行摘要.json")
        receipt = read(folder / "review.json")
        offers, retrieve, _ = candidates(data)
        require(summary["source_sha256"] == fingerprint(data) and summary["minimum_competitors"] == 3
                and summary["version"] == data["version"] and all(summary[k] == scope[k] for k in
                ("project_id", "category_code", "snapshot", "period"))
                and summary["choice_candidates_sha256"] == fingerprint(offers)
                and digest(folder / "运行摘要.json") == receipt["summary_sha256"]
                and receipt["choice_review_sha256"] == digest(folder / "选购方案复核.json"),
                "Review not bound to the active material")
        supplements = read(folder / "选购方案复核.json")["supplement"]
        for sku, pool in retrieve(supplements).items():
            actual = supplements[sku]["offers"]
            require(all(item in pool for item in actual), "Unknown task evidence")
        counts = {r["sku"]: r["choice_pass"] for r in receipt["rows"]}
        require(len(receipt["rows"]) == len(counts) and counts.keys() == offers.keys(), "Subject drift")
        rows.extend(receipt["rows"])
        targets.update((code, k) for k in data["products"])
        info = dict(counts=counts, snapshot=scope["snapshot"], ranking=str(folder.resolve()),
                    choice_review_sha256=receipt["choice_review_sha256"])
        report["categories"][code] = dict(brands={"peers": info}, release=old["release"],
                                          summary_sha256=receipt["summary_sha256"], previous=old["base_hash"])
        roster = {k: dict(model_name=v["model"]) for k, v in data["products"].items()}
        by_code[code] = data, roster, {n["id"]: n["data"] for n in data["weekly"]}
        index[code] = dict(outgoing={k: [] for k in counts}, incoming=defaultdict(list))
    require(rows, "Empty supplement")
    build_relations(output, report, rows, peer_scope=targets)
    with (output / "pool-relations.jsonl").open() as stream:
        for edge in map(json.loads, stream):
            c, a, b = edge["category_code"], edge["anchor"], edge["peer"]
            ix = index[c]
            data, roster, weekly = by_code[c]
            members = data["products"]
            require(a in ix["outgoing"] and b not in ix["outgoing"][a]
                    and external(members[a], members[b], data["policy"]["brand_groups"]), "Invalid peer")
            check_edge(edge, roster, weekly, set())
            ix["outgoing"][a].append(b)
            ix["incoming"][b].append(a)
    for c, ix in index.items():
        require({k: len(v) for k, v in ix["outgoing"].items()} ==
                report["categories"][c]["brands"]["peers"]["counts"], "Index mismatch")
    write_state(output / "index.json", index)
    report.update(index_sha256=digest(output / "index.json"), status="pending_business_review")
    write_state(output / "pool-report.json", report)
    return report


def approved(root: Path, baseline_sha256: str, output: Path, approval: dict):
    report = package(root, baseline_sha256, output)
    require(approval["decision"] == "approved" and approval["reference"].strip()
            and report["purchase_graph"]["coverage_met"] and not report["purchase_graph"]["below_three"]
            and approval["relations_sha256"] == digest(output / "pool-relations.jsonl")
            and approval["report_sha256"] == digest(output / "pool-report.json"), "Batch approval mismatch")
    index = read(output / "index.json")
    edges = defaultdict(list)
    with (output / "pool-relations.jsonl").open() as stream:
        for edge in map(json.loads, stream):
            edges[edge["category_code"]].append(edge)
    result = {}
    for c, item in report["categories"].items():
        data = read(root / "source" / (c + ".json"))
        scope = {k: data["scope"][k] for k in ("category_code", "project_id", "snapshot", "period")}
        result[c] = dict(schema="peer-purchase-v1", scope=scope, version=data["version"],
                         previous=item["previous"], release=item["release"], approval=approval,
                         index=index[c], edges=edges[c])
    return result
