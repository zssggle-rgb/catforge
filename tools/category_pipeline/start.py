"""Provision a category's configured GBrain and run the standard resumable pipeline."""
import argparse
import json
import os
import time
from pathlib import Path

from prepare_plan import prepare, read
from run import Pipeline, digest, write_state
from graph_stage import run_graph_json as run_json
from review import load_config


def await_pool_order(deployment, request, expected, timeout=600):
    """A one-shot gateway job permits only one pre-registered pool deployment."""
    action = read(deployment).get("action")
    if not request or action not in ("review_model_pool", "publish_purchase_graph") or digest(deployment) != expected:
        raise ValueError("等待任务单须指定已登记的机型池部署和摘要")
    deadline = time.monotonic() + timeout
    while not request.is_file():
        if time.monotonic() >= deadline:
            raise TimeoutError("等待 OpenClaw 机型池任务单超时")
        time.sleep(1)
    if request.is_symlink() or digest(deployment) != expected:
        raise ValueError("任务单路径或登记部署发生变化")
    # Only the operator-pinned deployment chooses between review and publication.
    if action == "publish_purchase_graph":
        from purchase_release import run_release
        return run_release(deployment, request, expected=expected)
    from pool_job import run_pool
    return run_pool(deployment, request)


def pool_result(result):
    if result.get("published") is True:
        print(json.dumps(result, ensure_ascii=False))
        return result
    print(json.dumps({k: result[k] for k in ("run_id", "status", "subjects", "below_minimum", "zero",
                                             "unblocked_below_minimum", "unblocked_zero") if k in result}))
    if graph := result.get("purchase_graph"):
        print(json.dumps({k: graph[k] for k in ("subjects", "edges", "below_three", "zero", "coverage_met")}))
    if result["status"] == "blocked":
        raise SystemExit(2)
    return result


def board_module():
    import sys
    root = Path(__file__).resolve().parents[2]
    for folder in (root, root / "tools/sku_profiles", root / "tools/category_research"):
        if str(folder) not in sys.path:
            sys.path.append(str(folder))
    import peer_bootstrap
    return peer_bootstrap


def start(deployment, until=None, request=None, resume_review=None):
    settings = read(deployment)
    if settings.get("action") == "build_product_board":
        if until or resume_review:
            raise ValueError("品类竞品须使用独立任务单")
        receipt = board_module().start(deployment, request, settings)
        print(json.dumps(receipt, ensure_ascii=False))
        return receipt
    if settings.get("action") in ("publish_purchase_graph", "build_sku_profiles", "intake_sku_profiles",
                                   "induce_common_claims"):
        raise ValueError("发布须使用已登记摘要和 OpenClaw 任务单")
    if settings.get("action") == "review_model_pool":
        from pool_job import run_pool
        if until or resume_review:
            raise ValueError("全机型池任务须使用独立批次")
        return pool_result(run_pool(deployment, request))
    work = (deployment.parent / settings["workspace"]).resolve()
    work.mkdir(parents=True, exist_ok=True)
    template = (deployment.parent / settings["target"]).resolve()
    config = read(template)
    if request is not None:
        expected_order = dict(action="build_category_graph", run_id=settings["run_id"],
                              target=config["name"], category_code=settings["research_scope"]["category_code"])
        if "claim_seed" in settings:
            seed = (deployment.parent / settings["claim_seed"]).resolve()
            from claim_catalogue import verified_candidate
            candidate_path = seed.parent / "claim-catalogue-candidate.json"
            candidate = verified_candidate(candidate_path)
            approval = read(seed.parent / "claim-approval.json")
            expected_order["claim_review_sha256"] = digest(candidate_path)
            if (read(seed) != dict(candidate, review_status="approved")
                    or approval.get("candidate_sha256") != expected_order["claim_review_sha256"]
                    or approval.get("decision") != "approved" or candidate.get("level") != "primary"
                    or candidate.get("category_code") != expected_order["category_code"]
                    or candidate.get("project_id") != settings["research_scope"]["project_id"]):
                raise ValueError("复用目录与业务确认的版本、品类或项目不符")
        if read(request) != expected_order:
            raise ValueError("OpenClaw 任务与批次、实例或确认版本不符")
    pinned = work / "graph-target.json"
    resuming = pinned.exists()
    if resuming:
        previous = read(pinned)
        if (any(previous.get(k) != v for k, v in config.items())
                or set(previous) - set(config) != ({"expected_brain_id"} - set(config))):
            raise ValueError("该批次的测试脑配置已变化")
    entry = "tools/team_brain/brain.py"
    created = run_json(entry, "ensure", "--config", pinned if resuming else template)
    expected = (previous if resuming else config).get("expected_brain_id", created["brain_id"])
    if expected != created["brain_id"]:
        raise ValueError("建脑实例和配置不一致")
    write_state(pinned, dict(config, expected_brain_id=expected))
    proof = work / "brain-verify.json"
    if resuming and proof.is_file():
        verified = read(proof)["proof"]
        if created["action"] != "reuse" or verified["brain_id"] != expected or verified["source"] != config["source"]:
            raise ValueError("断点回执与复用的测试脑不符")
    else:
        reused = run_json(entry, "ensure", "--config", pinned)
        if reused["action"] != "reuse" or reused["brain_id"] != expected:
            raise ValueError("第二次建脑没有复用同一个实例")
        verified = run_json(entry, "verify", "--config", pinned)
        if verified["brain_id"] != expected or verified["source"] != config["source"]:
            raise ValueError("测试脑回读实例或来源不符")
        write_state(proof, dict(name=config["name"], ensure=created["action"], repeat=reused["action"], proof=verified))
    facts, _ = load_config((deployment.parent / settings["fact_config"]).resolve())
    os.environ[facts["publish"]["target_config_env"]] = str(pinned)
    if until or resume_review:
        pipeline = Pipeline(prepare(deployment, pinned_target=pinned))
        result = pipeline.run(until, resume_review) if resume_review else pipeline.run(until)
        if until not in (None, "competitors", "claims-evidence", "acceptance"):
            return result
        return board_module().finish_category(deployment, settings, work, result)
    from quality_recovery import prepare_quality
    previous_attempt = None
    while True:
        correction = prepare_quality(deployment, work, pinned)
        marker = work / "quality-input.json"
        attempt = digest(marker) if correction else None
        try:
            result = Pipeline(prepare(correction or deployment, pinned_target=pinned)).run()
        except RuntimeError:
            next_correction = prepare_quality(deployment, work, pinned)
            next_attempt = digest(marker) if next_correction else None
            if next_attempt in (None, attempt, previous_attempt):
                raise
            previous_attempt = attempt
            continue
        return board_module().finish_category(deployment, settings, work, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("--until")
    parser.add_argument("--request", type=Path)
    parser.add_argument("--await-pool-order", metavar="DEPLOYMENT_SHA256")
    parser.add_argument("--await-sku-order", metavar="DEPLOYMENT_SHA256")
    parser.add_argument("--await-intake-order", metavar="DEPLOYMENT_SHA256")
    parser.add_argument("--await-claim-order", metavar="DEPLOYMENT_SHA256")
    parser.add_argument("--verify-purchase", action="store_true")
    parser.add_argument("--resume-review")
    args = parser.parse_args()
    if args.await_claim_order:
        if (args.await_intake_order or args.await_sku_order or args.verify_purchase or args.await_pool_order
                or args.until or args.resume_review or not args.request):
            parser.error("通用卖点候选须单独执行登记的任务单")
        from claim_order import worker
        report = worker(args.deployment.resolve(), args.await_claim_order, args.request.absolute())
        print(json.dumps(report, ensure_ascii=False))
        raise SystemExit(0 if report["status"] == "candidate" else 2)
    elif args.await_intake_order:
        if (args.await_sku_order or args.verify_purchase or args.await_pool_order or args.until
                or args.resume_review or not args.request):
            parser.error("品类接入须单独执行已登记的任务单")
        from intake import execute
        result = execute(args.deployment.resolve(), args.await_intake_order, args.request.absolute())
        print(json.dumps(result, ensure_ascii=False))
        raise SystemExit(0 if result["status"] == "verified" else 2)
    elif args.await_sku_order:
        if args.verify_purchase or args.await_pool_order or args.until or args.resume_review or not args.request:
            parser.error("单款画像批次只能使用已登记任务单")
        import subprocess
        import sys
        runner = Path(__file__).resolve().parents[1] / "sku_profiles/sku_batch.py"
        raise SystemExit(subprocess.call([sys.executable, "-B", str(runner), str(args.deployment.resolve()),
                                          args.await_sku_order, str(args.request.absolute())]))
    elif args.verify_purchase:
        if args.await_pool_order or args.until or args.resume_review:
            parser.error("只读复验不可与其他动作同时使用")
        from purchase_release import run_release
        pool_result(run_release(args.deployment.resolve(), args.request, verify_only=True))
    elif args.await_pool_order:
        if args.until or args.resume_review:
            parser.error("等待机型池任务单时不可指定其他阶段")
        pool_result(await_pool_order(args.deployment.resolve(), args.request, args.await_pool_order))
    else:
        start(args.deployment.resolve(), args.until, args.request, args.resume_review)
