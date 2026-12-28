"""Resolve an explicit refresh, service and expert edition. No discovery or live writes."""
import argparse
import json
from collections import Counter
from pathlib import Path
from typing import TypedDict

import expert_pack
from tools.metric_graph.sources import calendar_weeks
import recompute_evidence as replay
from intake import read, require
from run import fingerprint


class Pin(TypedDict):
    path: str
    sha256: str


class Pending(TypedDict):
    sku: str
    reasons: list[str]
    route: str
    in_grant: bool
    in_expert: bool
    evidence_id: str


def pinned(ref: Pin):
    require(ref["sha256"] and Path(ref["path"]).is_absolute(), "需要绝对路径和摘要")
    return read(Path(ref["path"]), ref["sha256"])


def weekly_action(previous, target):
    if previous and target == previous:
        return "same_window"
    if (previous and target and target[:len(previous)] == previous
            and target == calendar_weeks(previous[0], target[-1])):
        return "check_append"
    return "review_window"


def _route(old, new, basis):
    if old is None:
        return "check_grant" if basis else "first_profile"
    if not basis:
        return "review"
    fields = old["attributes"].keys() | new["attributes"].keys()
    changed = {k for k in fields if old["attributes"].get(k) != new["attributes"].get(k)}
    if changed and old["claims"] == new["claims"]:
        params = {p["field"]: p["raw"] for p in basis["parameters"].values()}
        if all(k in params and params[k] == new["attributes"].get(k)
               and params[k] not in ("", "-", None) for k in changed):
            return "check_existing_parameters"
    before, after = old["claims"], new["claims"]
    if (not changed and old["period"] == new["period"] and len(before) == len(after)
            and before != after and all(a == b or (not a.get("tag") and b.get("tag")
            and dict(a, tag=b["tag"]) == b) for a, b in zip(before, after))):
        return "check_tags"
    return "review"


def pending_items(report, packet, prior, basis, allowed) -> list[Pending]:
    changes = report["pending_profiles"]
    require(packet["changes"] == changes and packet["review_status"] == "pending"
            and packet["profiles"].keys() == changes.keys(), "待核清单与底稿不符")
    items = []
    for sku, reasons in sorted(changes.items()):
        new = packet["profiles"][sku]["profile"]
        require(new["sku"] == sku, "资料串款")
        route = _route(prior.get(sku), new, basis.get(sku))
        if "positioning" in reasons and sku in prior:
            route = "review"
        items.append(Pending(sku=sku, reasons=reasons, route=route, in_grant=sku in allowed,
                             in_expert=sku in basis, evidence_id=fingerprint([sku, reasons, new])))
    return items


def _category(entry, files, checkpoint, report, folder):
    code = entry["category_code"]
    cert, release = pinned(files["metric"]), pinned(files["release"])
    event = checkpoint["event"]
    require(report["category"] == code and not any(report[k] for k in ("semantic", "lost", "pending"))
            and report["previous"] == event == cert["event"] and cert["status"] == "verified"
            and cert["weeks"][-1] == report["through"], "刷新版本不符或存在阻断")
    base = Path(checkpoint["input"])
    read(base / "semantic.json", checkpoint["semantic"])
    changes = read(folder / code / "source-changes.json", report["sources"])
    require(changes["baseline"] == checkpoint["semantic"] and changes["previous"] == event,
            "资料指纹不属于当前事件")
    pack = entry["pack"]
    root = Path(pack["path"]).parent
    manifest = pinned(pack)
    snapshot = read(root / "snapshot.json", manifest["files"]["snapshot.json"])
    require(manifest["edition"] == entry["edition"] == snapshot["edition"]
            == fingerprint([snapshot["scope"], snapshot["assets"]])
            and manifest["version"] == snapshot["scope"]["version"], "专家图与装载清单错版")
    for k in ("project_id", "category_code", "instance", "source_id"):
        require(release["scope"][k] == entry[k] == cert[k], "跨实例或来源")
    for k in ("project_id", "category_code"):
        require(snapshot["scope"][k] == manifest[k] == entry[k], "专家包品类错配")
    metric = Path(files["release"]["path"]).with_name("metric-weekly.json")
    weekly = read(metric, release["metric_weekly_sha256"])
    edition = weekly["edition"]
    require(edition["release_sha256"] == files["metric"]["sha256"]
            and edition["input_sha256"] == cert["input_sha256"] and edition["weeks"] == cert["weeks"]
            and edition["version"] == cert["version"], "周成交与服务版本不符")
    grant = release["grant"]
    own, peers = set(grant["own"]), set(grant["competitors"])
    allowed = own | peers
    require(not own & peers and len(allowed) == len(weekly["roster"]) == report["approved"]
            and len(own) == len(grant["own"]) and len(peers) == len(grant["competitors"])
            and allowed == {r["model_code"] for r in weekly["roster"]}
            and allowed <= snapshot["products"].keys() | set(snapshot["coverage"]["market_only"]),
            "授权与批准范围不符")
    items = []
    if report["pending_profiles"]:
        packet = read(folder / code / "review.json", report["review"])
        require(packet["category_code"] == code and packet["period"] == report["through"]
                and packet["project_id"] == entry["project_id"], "待核包范围不符")
        pool = read(base / "pool.ev")
        history = Path(files["metric"]["path"]).parent / "history" / event / "event.json"
        recorded = read(history)
        require(fingerprint(pool) == recorded["summary"]["supplement_digest"]
                and fingerprint(recorded) == event, "批准画像底稿不符")
        basis = read(root / "basis.json", manifest["files"]["basis.json"])
        require(basis["scope"] == snapshot["scope"] and basis["profiles"].keys() == snapshot["products"].keys() and all(
            b["source_sha256"] == snapshot["products"][s]["source"] for s, b in basis["profiles"].items()),
            "画像错版")
        items = pending_items(report, packet, pool["pool"]["profiles"], basis["profiles"], allowed)
    return dict(category_code=code, project_id=entry["project_id"], instance=entry["instance"],
                source_id=entry["source_id"], version=manifest["version"], event=event,
                pack=pack["sha256"], expert=entry["edition"], grant=fingerprint(grant),
                semantic=checkpoint["semantic"], incoming=report["sources"], weekly=release["metric_weekly_sha256"],
                through=cert["weeks"][-1], graph_through=snapshot["periods"]["weeks"][-1],
                action=weekly_action(snapshot["periods"]["weeks"], cert["weeks"]),
                pending=items, counts=dict(Counter(i["route"] for i in items)))


def reconcile(plan):
    registry, checkpoint = pinned(plan["registry"]), pinned(plan["checkpoint"])
    reports, result = pinned(plan["reports"]), pinned(plan["result"])
    folder = Path(plan["reports"]["path"]).parent
    rows = registry["entries"]
    require(registry["schema"] == "category-registry-v1" and result["job"] == "profiles"
            and result["status"] == "unchanged" and Path(result["path"]) == folder
            and plan["category_code"] in reports and len(rows) == len(reports) and {r["category_code"] for r in rows}
            == reports.keys() == checkpoint.keys() == plan["categories"].keys(), "批次或品类范围不符")
    result = {}
    for entry in rows:
        code = entry["category_code"]
        require(reports[code] == read(folder / code / "report.json"), "汇总与逐品类报告不符")
        result[code] = _category(entry, plan["categories"][code], checkpoint[code], reports[code], folder)
    return dict(schema="weekly-alignment-v1", publishable=False, categories=result,
                review_status="pending", evidence_id=fingerprint(result))


def source(plan):
    code = plan["category_code"]
    entry, = [r for r in pinned(plan["registry"])["entries"] if r["category_code"] == code]
    pack = entry["pack"]
    require(not entry.get("review"), "另有外部复核包，须单独绑定")
    manifest = expert_pack.verify(Path(pack["path"]).parent, pack["sha256"])
    proof = pinned(plan["proof"])
    require(manifest["acceptance_sha256"] == plan["proof"]["sha256"]
            and proof["decision"] == "pass" and proof["reviewer"]
            and all(proof["checks"].get(k) is True for k in expert_pack.snapshot_order.CHECKS)
            and proof["sha256"] == manifest["source_sha256"], "全量验收资料不符")
    path = Path(proof["manifest"])
    batch = read(path, proof["sha256"])
    require(batch["order"]["stage"] == "full" and batch["edition"] == entry["edition"], "未绑定生效全量")
    frozen = replay.Frozen(path.with_name("graph.json"), batch["files"]["graph"])
    portable = {k: {i: v for i, v in row.items() if i != "manifest"} for k, row in frozen.assets.items()}
    require(frozen.snapshot["edition"] == manifest["edition"] == fingerprint([frozen.scope, portable])
            and frozen.scope["category_code"] == code and frozen.scope["project_id"] == entry["project_id"],
            "工厂快照与实际装载图不符")
    return frozen


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    alignment = reconcile(read(args.plan, args.sha256))
    with args.destination.open("x") as out:
        json.dump(alignment, out, ensure_ascii=False, indent=2)
    print(alignment["evidence_id"])
