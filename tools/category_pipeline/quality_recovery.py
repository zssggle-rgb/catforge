"""Prepare versioned, source-bound recovery after an actionable total acceptance result."""

import csv
import json
from collections import defaultdict
from pathlib import Path

from run import digest, fingerprint, write_state
from profile_quality import profile_targets
from semantic_repair import targets


def read(path):
    return json.loads(Path(path).read_bytes())


def verified_batch(receipt, target):
    data = read(receipt)
    manifest = read(Path(data["package"]) / "manifest.json")
    if (data["status"] != "verified" or not data.get("is_current")
            or (data["brain_id"], data["source"]) != (target["expected_brain_id"], target["source"])
            or data["manifest_sha256"] != fingerprint(manifest)):
        raise ValueError("总验收回滚点与已验证图谱、实例或版本不一致")
    return manifest["batch_key"]


def ranking_rejections(bound, flagged):
    binding = read(bound)
    folder = Path(binding["review"])
    proofs = {name:digest(folder / name) for name in ("运行摘要.json", "本品汇总.csv", "逐款竞品全榜.csv")}
    if fingerprint(proofs) != binding["approved_review_sha256"]:
        raise ValueError("竞品理由更正引用了不同版本的榜单")
    rejected = defaultdict(dict)
    with (folder / "逐款竞品全榜.csv").open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            key = (row["本品SKU"], row["候选SKU"])
            if key in flagged:
                details = json.loads(row["计分理由明细"])
                rejected[key[0]][key[1]] = [details[i-1]["id"] for i in flagged[key]]
    return dict(rejected)


def prepare_quality(deployment, work, pinned):
    report = work / "acceptance-report.json"
    checkpoint = work / "quality-input.json"
    effective = deployment.parent / f"{deployment.stem}-quality.json"
    old = read(checkpoint) if checkpoint.is_file() else {}
    strategy = fingerprint([digest(Path(__file__).with_name(name)) for name in
                            ("quality_recovery.py", "semantic_repair.py", "acceptance_business.py", "profile_quality.py")])
    if not report.is_file():
        return effective if checkpoint.is_file() else None
    data = read(report)
    if (data.get("checks", {}).get("readback") != "passed" and old.get("feedback")
            and strategy != old.get("strategy")):
        report = Path(old["feedback"])
        data = read(report)
    if (data["status"] not in ("failed", "needs_review")
            or data.get("checks", {}).get("readback") != "passed"):
        return effective if checkpoint.is_file() else None
    peers = [item for item in data.get("business", {}).get("flagged", [])
             if item["object"].startswith("rank/") and item.get("unsupported")]
    profiles = profile_targets(data)
    if profiles and check_profile_repair(work, report):
        profiles = {}
    if not targets(data) and not peers and not profiles:
        return effective if checkpoint.is_file() else None
    signature = fingerprint([targets(data), peers, profiles])
    attempts = old.get("attempt", 0) if strategy == old.get("strategy") else 0
    if (attempts and signature == old.get("signature")) or attempts >= 2:
        return effective if checkpoint.is_file() else None
    config = read(deployment)
    target = read(pinned)
    if data["run_id"] != config["run_id"]:
        raise ValueError("总验收修正回执与本批不符")
    kind = ("audiences", "scenes", "tasks", "criteria")
    previous = {key:verified_batch(work / f"{key}-verify.json", target) for key in kind}
    reproject_profiles = bool(profiles or old.get("reproject_profiles"))
    if reproject_profiles:
        previous.update(parsed=verified_batch(work / "parsed-verify.json", target),
                        claims=verified_batch(work / "claims-verify.json", target))
    competitors = {}
    rejected = {}
    earlier_rejections = read(old["ranking_rejections"]) if old.get("ranking_rejections") else {}
    pair_flags = {(item["object"].split("/")[1], item["check"]):item["unsupported"] for item in peers}
    for bound in sorted(work.glob("competitor-brand-*-bind.json")):
        brand = read(bound)["brand"]
        competitors[brand] = verified_batch(bound.with_name(bound.name.replace("-bind.json", "-verify.json")), target)
        rejected[brand] = ranking_rejections(bound, pair_flags)
    if {(sku,peer) for brand in rejected.values() for sku, pairs in brand.items() for peer in pairs} != pair_flags.keys():
        raise ValueError("竞品待修理由未定位到已发布榜单")
    for brand, items in rejected.items():
        for sku, pairs in earlier_rejections.get(brand, {}).items():
            existing = items.setdefault(sku, {})
            for peer, reasons in pairs.items():
                existing[peer] = sorted(set(existing.get(peer, ())) | set(reasons))
    archive = work / ("quality-feedback-" + digest(report)[:16] + ".json")
    rejection_file = archive.with_name(archive.stem + "-rankings.json")
    write_state(archive, data)
    write_state(rejection_file, rejected)
    write_state(effective, dict(config, previous_graphs=dict(config.get("previous_graphs", {}), **previous),
                                previous_battlefield=verified_batch(work / "battle-verify.json", target),
                                previous_competitors=competitors))
    write_state(checkpoint, dict(feedback=str(archive), ranking_rejections=str(rejection_file),
                                 profile_targets=sorted(profiles), reproject_profiles=reproject_profiles,
                                 signature=signature, strategy=strategy, attempt=attempts+1))
    return effective


def check_profile_repair(work, report):
    receipt_path = work / "profile-quality-verify.json"
    if not receipt_path.is_file():
        return False
    profile_config = work / "profile-config.json"
    receipt = read(receipt_path)
    origin = fingerprint([digest(report), digest(profile_config),
                          digest(Path(__file__).with_name("profile_quality.py"))])
    folder = work / read(profile_config)["output"]
    return (receipt["status"] == "verified" and receipt["signature"] == origin
            and all(digest(folder / sku / "五维分析.json") == record["output"]
                    for sku,record in receipt["skus"].items()))
