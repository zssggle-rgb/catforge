"""Isolated OpenClaw candidate runs for consumer needs, gated by a reviewed pilot."""
import argparse
import fcntl
from pathlib import Path
import subprocess
import sys

import claim_checks
import claim_order
from claim_induction import packed
from intake import identifier, read, require, verified_materials
from run import digest, fingerprint, write_state
from sku_openclaw import submit

ACTION = "induce_common_needs"
CHECKS = ("audiences", "tasks", "scenes", "concerns", "standards", "links", "negative")
TASK = "品类消费者需求归纳"


def program_hash():
    folder = Path(__file__).resolve().parent
    modules = ("need_order", "need_material", "need_induction", "need_review", "need_checks",
               "claim_order", "claim_induction", "claim_review", "claim_checks", "claim_source",
               "scope", "intake", "intake_check", "run", "../fact_graph/review")
    hashes = {name: digest(folder / (name + ".py")) for name in modules}
    # sku_openclaw imports the batch engine and checkpoint helpers transitively.
    hashes.update({"sku_profiles/" + p.name: digest(p) for p in (folder.parent / "sku_profiles").glob("*.py")
                   if not p.name.startswith("test_")})
    return fingerprint(hashes)


def signature(cfg):
    return fingerprint({k: cfg[k] for k in ("program_sha256", "manifest_sha256", "claims_sha256", "model", "size")})


def gate(cfg, population):
    selected = set(cfg["skus"])
    require(selected and len(selected) == len(cfg["skus"]) and selected <= population, "批次范围无效")
    if selected != population:
        require(not cfg.get("pilot"), "小样不能冒用全量签收")
        return "pilot"
    approval = cfg.get("pilot")
    require(approval, "全量须先通过独立小样验收")
    record = read(Path(approval["path"]), approval["sha256"])
    require(record["decision"] == "pass" and record.get("reviewer")
            and all(record["checks"].get(k) is True for k in CHECKS), "小样未通过独立验收")
    path = Path(record["manifest"])
    report = read(path, record["sha256"])
    order = report["order"]
    require(order["action"] == ACTION and order["stage"] == "pilot" and report["status"] == "candidate"
            and order["pipeline"] == signature(cfg) and set(report["skus"]) < population
            and 2 <= len(set(report["skus"])) == len(report["skus"]) == order["count"]
            and len(set(report["brands"])) >= 2
            and digest(path.parent / "graph.json") == report["graph_sha256"]
            and digest(path.parent / "audit.json") == report["audit_sha256"], "小样范围、产物或运行条件已改变")
    return "full"


def prepare(path, checksum):
    cfg = read(path, checksum)
    session = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "版本或动作不符")
    cfg.setdefault("workers", 8)
    cfg.setdefault("size", 80)
    require(type(cfg["workers"]) is int and 1 <= cfg["workers"] <= 16
            and type(cfg["size"]) is int and 1 <= cfg["size"] <= 100, "并发或批大小无效")
    manifest = read(Path(cfg["manifest"]), cfg["manifest_sha256"])
    population = set(manifest["accepted"])
    claims = Path(cfg["claims_manifest"])
    source = read(claims, cfg["claims_sha256"])
    prior = source["order"]
    plan = read(claims.parent.parent.parent / "plan.json", prior["plan_sha256"])
    require(prior["action"] == plan["action"] == claim_order.ACTION and prior["stage"] == "full"
            and prior["run_id"] == plan["run_id"] == claims.parent.name
            and plan["manifest_sha256"] == cfg["manifest_sha256"] and prior["count"] == len(population)
            and source["skus"] == sorted(plan["skus"]) == sorted(population)
            and source["scope"] == manifest["scope"] and source["status"] == "candidate"
            and digest(claims.parent / "graph.json") == source["graph_sha256"], "通用卖点与接入批次不符")
    order = dict(run_id=session, action=ACTION, stage=gate(cfg, population), count=len(cfg["skus"]),
                 pipeline=signature(cfg), plan_sha256=checksum)
    return cfg, order, manifest["scope"], path.parent / "needs" / session


def materials(cfg, scope):
    claims = Path(cfg["claims_manifest"])
    report = read(claims, cfg["claims_sha256"])
    cc = read(claims.parent / "graph.json", report["graph_sha256"])
    docs = list(verified_materials(Path(cfg["manifest"]), cfg["manifest_sha256"]))
    require(claim_checks.verify(cc, docs, scope) == report["counts"], "通用卖点回验不符")
    selected = set(cfg["skus"])
    subset = [doc for doc in docs if doc["identity"]["sku"] in selected]
    require({doc["identity"]["sku"] for doc in subset} == selected, "缺少选定机型")
    return subset, cc


def prior_calls(cfg):
    cache = cfg.get("resume_calls")
    if not cache:
        return None
    index = Path(cache["path"])
    meta = read(index, cache["sha256"])
    order = read(index.parent / "order.json")
    old = read(index.parent.parent.parent / "plan.json", order["plan_sha256"])
    require(order["action"] == old["action"] == ACTION and order["run_id"] == old["run_id"] == index.parent.name
            and meta["manifest_sha256"] == old["manifest_sha256"] == cfg["manifest_sha256"]
            and old["claims_sha256"] == cfg["claims_sha256"]
            and meta["skus"] == sorted(old["skus"]) == sorted(cfg["skus"]), "缓存范围不符")
    # requester only reuses matching model + stage + full prompt with a pinned response digest.
    return index.parent / "calls", meta["requests"]


def isolated(folder):
    require(not folder.parent.is_symlink() and not folder.is_symlink(), "批次目录不可重定向")
    folder.mkdir(parents=True, exist_ok=True)
    lock = (folder / ".lock").open("a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        raise
    return lock


def worker(path, checksum, request):
    from need_induction import generate
    from need_checks import verify

    cfg, order, scope, out = prepare(path, checksum)
    require(read(request) == order, "任务单内容不符")
    with isolated(out):
        registration = out / "order.json"
        if registration.exists():
            require(read(registration) == order, "不可复用其他批次")
        else:
            require(set(out.iterdir()) == {out / ".lock"}, "输出目录已占用")
            write_state(registration, order)
        require(not (out / "manifest.json").exists(), "已封存")
        require(not (out / "calls").is_symlink(), "缓存目录不可重定向")
        docs, cc = materials(cfg, scope)
        ask = claim_order.requester(cfg["model"], out / "calls", prior_calls(cfg), cfg.get("approved_calls"))
        options = {}
        if order["stage"] == "full":
            approval = read(Path(cfg["pilot"]["path"]), cfg["pilot"]["sha256"])
            pilot = Path(approval["manifest"])
            sealed = read(pilot, approval["sha256"])
            options["seed"] = read(pilot.parent / "audit.json", sealed["audit_sha256"])["plan"]
        graph, audit = generate(scope, docs, cc, ask, cfg["workers"], cfg["size"], **options)
        for name, data in (("graph.json", graph), ("audit.json", audit)):
            target = out / name
            if target.exists():
                require(fingerprint(read(target)) == fingerprint(data), "批次结果已存在且不同")
            else:
                write_state(target, data)
        counts = verify(read(out / "graph.json"), read(out / "audit.json"), docs, cc, scope)
        report = dict(order=order, status="candidate", scope=scope, skus=sorted(cfg["skus"]),
                      brands=sorted({d["identity"]["brand"] for d in docs}), counts=counts,
                      graph_sha256=digest(out / "graph.json"), audit_sha256=digest(out / "audit.json"),
                      usage=claim_order.usage(out / "calls"))
        write_state(out / "manifest.json", report)
        return dict(status=report["status"], counts=counts, usage=report["usage"])


def execute(deployment, checksum, agent, workspace):
    from need_checks import verify

    cfg, order, scope, out = prepare(deployment, checksum)
    session = order["run_id"]
    folder = deployment.parent / "orders" / session
    with isolated(folder):
        request = submit(agent, workspace, folder, session, "order", order, task=TASK)
        path = out / "manifest.json"
        if not path.exists():
            subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), str(deployment),
                            checksum, "--worker", "--request", str(request)], check=True)
        require(prepare(deployment, checksum)[1] == order and read(out / "order.json") == order, "任务单改变")
        pin = digest(path)
        report = read(path, pin)
        docs, cc = materials(cfg, scope)
        require(report["order"] == order and report["scope"] == scope and report["skus"] == sorted(cfg["skus"])
                and report["brands"] == sorted({d["identity"]["brand"] for d in docs})
                and report["usage"] == claim_order.usage(out / "calls"), "批次回读失败")
        graph = read(out / "graph.json", report["graph_sha256"])
        audit = read(out / "audit.json", report["audit_sha256"])
        counts = verify(graph, audit, docs, cc, scope)
        require(counts == report["counts"] and report["status"] == "candidate", "回读结果改变")
        payload = dict(run_id=session, status=report["status"], manifest_sha256=pin, count=order["count"])
        submit(agent, workspace, folder, session, "ack", payload, task=TASK)
        print(packed(payload), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--request", type=Path)
    args = parser.parse_args()
    if args.worker and args.request:
        worker(args.deployment.resolve(), args.checksum, args.request)
    elif not args.worker and args.agent and args.workspace:
        execute(args.deployment.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
    else:
        parser.error("需提供 --worker --request 或 --agent --workspace")
