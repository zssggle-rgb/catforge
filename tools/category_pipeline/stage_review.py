"""Read-only checks of one generated CatForge stage, with structured feedback."""

import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys

from acceptance import candidate_coverage, candidate_table, competitor_shortfalls, read, require, same_ids, table, verify_live
from run import Pipeline, digest, write_state
from stages import CODE
from audit import read_verified_sku
from business_names import validate_names
from parameter_edges import check_parameter_edges
from semantic import material, validate

GRAPHS = {
    "fact-graph": "facts", "industry-graph": "industry", "parsed-graph": "parsed",
    "common-claims": "claims", "audiences": "audiences", "scenes": "scenes",
    "tasks": "tasks", "criteria": "criteria", "battle": "battle",
}
STAGES = (*GRAPHS, "profiles", "semantic", "competitors", "claim-details")


def review_claim_details(definition, checkpoint, replay):
    from claim_catalogue import draft_output, read_draft_failure, verified_candidate, CLAIM_LIMIT_RULE

    options = definition["claim_detail"]
    folder = Path(options["folder"])
    limit = read(Path(options["options"])).get("catalogue_policy", {}).get("max_detail", 50)
    if checkpoint["status"] == "verified":
        candidate = verified_candidate(folder / "claim-catalogue-candidate.json")
        require(1 <= len(candidate["categories"]) <= limit, "卖点细项超过发布配置上限")
        return dict(status="passed", checks={"details": len(candidate["categories"]), "limit": limit})
    failure = read_draft_failure(checkpoint)
    if not failure:
        return dict(status="blocked", reason="卖点生成未提供已登记的修正反馈")
    require(failure["limit"] == limit, "卖点归并反馈与配置上限不一致")
    target = {key: failure[key] for key in ("actual", "limit", "phase", "draft_sha256")}
    if replay is None:
        return dict(status="needs_repair", rule=CLAIM_LIMIT_RULE, targets=[target],
                    reason=f"卖点草稿 {failure['actual']} 项，允许最多 {limit} 项")
    receipt = read(replay)
    revised = draft_output(folder, failure["draft_sha256"])
    data = read(revised)
    require(receipt["feedback_sha256"] == digest(replay.parent / "review.json")
            and receipt["output_sha256"] == digest(revised)
            and data["input_signature"] == checkpoint["signature"]
            and data["draft_sha256"] == failure["draft_sha256"]
            and 1 <= len(data["categories"]) <= limit,
            "卖点归并结果与定向修正回执或当前上限不符")
    return dict(status="passed", checks={"before": failure["actual"], "after": len(data["categories"]),
                                          "limit": limit})


def check_skus(work, stage):
    cfg = read(work / "profile-config.json")
    profile_dir = work / cfg["output"]
    products = read(work / "inventory.json")["products"]
    manifest = read(profile_dir / "运行清单.json")
    same_ids(products, (p.parent.name for p in profile_dir.glob("*/五维分析.json")), "SKU 画像")
    if stage == "semantic":
        decisions = read(work / "semantic-verify.json")["decisions"]
        catalogue = read(work / "semantic-catalogues.json")["catalogues"]
        same_ids(products, decisions, "SKU 归属")
    checked = []
    for sku, product in sorted(products.items()):
        profile_path = profile_dir / sku
        doc, _, _ = read_verified_sku(profile_path, sku, product, cfg, manifest)
        check_parameter_edges(doc)
        validate_names(doc, cfg.get("label_boundaries", []))
        if stage == "semantic":
            path = work / "semantic" / (sku + ".json")
            require(digest(path) == decisions[sku], sku + " 归属文件摘要有变")
            assignment = read(path)
            require(assignment["source"] == digest(profile_path / "五维分析.json"), sku + " 归属未使用当前画像")
            sections, _ = material(doc)
            validate(assignment["result"], sections, catalogue)
        checked.append(sku)
    return {"skus": len(checked)}


def verify_prices(work, folder, selected):
    """Recalculate price columns from the frozen weekly observations for affected pairs."""
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))
    from tools.value_battlefields.markets import cutpoints, read_market_facts
    from tools.sku_competition.matching import budget

    market = read(work / "market-criteria.json")
    scope = read(work / "excel-scope.json")
    release = read(folder / "运行摘要.json")
    fact_scope = {key: release[key] for key in ("category_code", "snapshot")}
    attrs, prices, _, evidence, stamp, _ = read_market_facts(
        work / "facts", fact_scope, set(scope["anchors"] + scope["candidates"]), market)
    require(release["period"] == market["period"] and release["input_hashes"]["fact_nodes"] == stamp,
            "竞品价格对应的零售期间或事实版本不符")
    market_names = {tuple(spec): m["name"] for m in market["base_markets"] for spec in m["specs"]}
    by_market = defaultdict(list)
    for sku, fields in attrs.items():
        by_market[market_names[tuple(fields[k] for k in market["spec_fields"])]].append(sku)
    price_bands = {name: cutpoints([[prices[sku, c] for sku in skus if (sku, c) in prices]
                                   for c in market["channels"]], market) for name, skus in by_market.items()}
    require(price_bands == release["price_bands"], "竞品价带与本批源事实复算结果不同")
    checked = 0
    conflicts = []
    for row in table(candidate_table(folder)):
        home, candidate = row["本品SKU"], row["候选SKU"]
        if home not in selected:
            continue
        for channel in market["channels"]:
            left, right = prices.get((home, channel)), prices.get((candidate, channel))
            outcome = budget(left, right, price_bands[row["基础市场"]], market)[2]
            expected = {
                channel + "预算": outcome,
                channel + "本品价": "" if left is None else f"{left:.2f}",
                channel + "候选价": "" if right is None else f"{right:.2f}",
                channel + "本品价格依据": evidence.get((home, channel), ""),
                channel + "候选价格依据": evidence.get((candidate, channel), ""),
            }
            mismatches = [key for key, value in expected.items() if row[key] != value]
            if mismatches:
                conflicts.append(dict(sku=home, candidate=candidate, channel=channel, fields=mismatches))
            checked += 1
    return dict(channel_checks=checked, conflicts=conflicts)


def review_competition(work, checkpoint, replay):
    if replay is not None:
        receipt = read(replay)
        feedback = replay.parent / "review.json"
        require(receipt["feedback_sha256"] == digest(feedback)
                and read(feedback)["input_signature"] == checkpoint["signature"], "重算回执与反馈不一致")
        details = []
        scope = read(work / "excel-scope.json")
        for item in receipt["rankings"]:
            folder = Path(item["folder"])
            summary = read(folder / "运行摘要.json")
            require(summary["selected_anchor_skus"] == item["skus"], "定向重算型号集合不符")
            rows = table(folder / "本品汇总.csv")
            same_ids(item["skus"], (row["本品SKU"] for row in rows), "定向竞品本品")
            current = folder / item["binding"].replace("rank-", "competitor-", 1)
            ranking = table(folder / "逐款竞品全榜.csv")
            checked = candidate_coverage(work, current, scope, rows, ranking)
            prices = verify_prices(work, folder, item["skus"])
            details.append(dict(brand=item["brand"], skus=item["skus"], prices=prices,
                below_minimum=summary["below_minimum"], counts={r["本品SKU"]: int(r["认定"]) for r in rows},
                candidates=summary["candidates"], statuses=summary["statuses"], scope=checked))
        require(details, "没有任何定向竞品结果")
        status = "blocked" if any(r["below_minimum"] or r["prices"]["conflicts"] for r in details) else "passed"
        return dict(status=status, checks={"replay": details},
                    reason="定向复算后仍有未达标本品或价格证据不符" if status == "blocked" else "")

    receipt = work / "competitors-verify.json"
    if not receipt.is_file():
        return dict(status="needs_repair", reason="竞品回执缺失")
    delivery = read(receipt)
    if delivery["status"] == "verified":
        selected = [p.name.removesuffix("-bind.json") for p in sorted(work.glob("competitor-brand-*-bind.json"))]
        require(selected, "竞品发布绑定缺失")
        checked = {}
        verify_live(work, checked, selected=selected)
        return dict(status="passed", checks=checked)
    require(receipt.stat().st_mtime >= datetime.fromisoformat(checkpoint["started_at"]).timestamp(),
            "竞品短缺回执来自更早的一轮")
    brands = delivery["brands"]
    pending = {brand: item["review"] for brand, item in brands.items()
               if item["status"] == "blocked_by_purchase_reasons"}
    if pending:
        return dict(status="blocked", reason="竞品购买理由或修正后的数量仍未通过", checks={"rank_review": pending})
    shortfalls = competitor_shortfalls(work, brands)
    require(shortfalls, "竞品尚未生成有效的短缺明细")
    checks, targets = {}, []
    for path in sorted(work.glob("rank-brand-*-bind.json")):
        binding = read(path)
        brand = binding["brand"]
        if brand not in shortfalls:
            continue
        skus = sorted(shortfalls[brand]["by_sku"])
        folder = Path(binding["output"])
        checks[brand] = verify_prices(work, folder, skus)
        targets.append(dict(brand=brand, skus=skus, binding=path.name,
                            audit_sha256=shortfalls[brand]["audit_sha256"]))
    return dict(status="needs_repair", reason="部分本品未达到最低竞品数", targets=targets,
                checks={"prices": checks, "shortfalls": shortfalls})


def run(plan, stage, replay=None):
    pipeline = Pipeline(plan)
    state = pipeline.status()
    checkpoint = state["stages"].get(stage, {})
    report = dict(run_id=state["run_id"], stage=stage, input_signature=checkpoint.get("signature"))
    work = pipeline.workspace
    try:
        if stage == "competitors":
            result = review_competition(work, checkpoint, replay)
        elif stage == "claim-details":
            definition = next(item for item in pipeline.stages if item["name"] == stage)
            result = review_claim_details(definition, checkpoint, replay)
        elif stage == "battle" and checkpoint.get("status") != "verified" and (work / "battle-coverage-feedback.json").is_file():
            feedback = read(work / "battle-coverage-feedback.json")
            result = dict(status="needs_repair", rule="battlefield_coverage",
                          reason="按未覆盖型号的直接证据重新均衡战场名额 " + digest(work / "battle-coverage-feedback.json"),
                          checks={"uncovered_priority": len(feedback["skus"])})
        elif checkpoint.get("status") != "verified":
            result = dict(status="needs_repair", reason="没有可复核的生成回执")
        elif stage in GRAPHS:
            checked = {}
            verify_live(work, checked, selected=[GRAPHS[stage]])
            result = dict(status="passed", checks=checked)
        else:
            result = dict(status="passed", checks=check_skus(work, stage))
        return dict(report, **result)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as exc:
        return dict(report, status="needs_repair" if replay is None else "blocked",
                    reason=str(exc))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("plan", "report", "replay"):
        cli.add_argument("--" + arg, type=Path, required=arg != "replay")
    cli.add_argument("--stage", required=True, choices=STAGES)
    args = cli.parse_args()
    write_state(args.report, run(args.plan, args.stage, args.replay))
