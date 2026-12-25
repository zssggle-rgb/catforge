"""Read a sealed category candidate. OpenClaw signs pilot and full runs separately."""
import argparse
from pathlib import Path
from threading import Lock

import chain_order
import claim_order
import comparison_evidence as evidence
from comparison_verify import readback, verify
from intake import identifier, read, require
from need_order import isolated
from run import digest, fingerprint, write_state
from sku_openclaw import submit

ACTION = "review_comparison_evidence"
TASK = "逐款价值证据回查"
CHECKS = ("sources", "counterexamples", "boundaries", "replay")


def program_hash():
    files = ("comparison_order", "comparison_evidence", "comparison_verify")
    return fingerprint([chain_order.program_hash(), {k: digest(Path(__file__).with_name(k + ".py")) for k in files}])


def inputs(cfg, workspace):
    plan = Path(cfg["baseline"])
    source = read(plan, cfg["baseline_sha256"])
    root = plan.parent / "chain" / identifier(source["run_id"])
    report = read(root / "manifest.json", cfg["manifest_sha256"])
    require(report["order"]["plan_sha256"] == cfg["baseline_sha256"] and report["order"]["stage"] == "full"
            and report["order"]["action"] == chain_order.ACTION and report["order"]["run_id"] == source["run_id"]
            and report["status"] == "candidate" and report["skus"] == sorted(source["skus"]), "原批次不符")
    require(read(workspace / (source["run_id"] + "-ack.json")) ==
            chain_order.receipt(report["order"], cfg["manifest_sha256"]), "原批次未核收")
    old = read(root / "values.json", report["files"]["values"])
    needs = Path(source["needs"])
    prior = read(needs, source["needs_sha256"])
    intake = Path(prior["manifest"])
    index = read(intake, prior["manifest_sha256"])
    path = Path(prior["claims_manifest"])
    cc = read(path, prior["claims_sha256"])
    claims = read(path.parent / "graph.json", cc["graph_sha256"])
    require(claims["scope"] == old["scope"] == index["scope"] == report["scope"]
            and set(report["skus"]) == old["sources"].keys(), "上游证据跨批次")
    selected = set(cfg["skus"])
    require(selected and len(selected) == len(cfg["skus"]) and selected <= old["sources"].keys(), "机型越界或重复")
    docs = {}
    for s in sorted(selected):
        doc = read(intake.parent / ("sku-" + identifier(s) + ".json"), index["accepted"][s]["sha256"])
        require(doc["identity"]["sku"] == s and all(doc["identity"][k] == v for k, v in old["scope"].items())
                and doc["source_sha256"] == old["sources"][s], "单款来源不一致")
        docs[s] = doc
    require(len({d["identity"]["brand"] for d in docs.values()}) > 1, "请先选跨品牌样本")
    return docs, claims, old, source["model"]


def receipt(order, checksum):
    return dict(run_id=order["run_id"], status="candidate", count=order["count"], manifest_sha256=checksum)


def approved(cfg, pipeline, full, workspace):
    proof = cfg.get("pilot")
    if not full:
        require(not proof, "小样不能引用审批")
        return None
    require(proof, "全量须先独立验收小样")
    review = read(Path(proof["path"]), proof["sha256"])
    require(review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in CHECKS), "小样未独立通过")
    path = Path(review["manifest"])
    rp = read(path, review["sha256"])
    order = rp["order"]
    require(order["stage"] == "pilot" and order["action"] == ACTION and order["pipeline"] == pipeline
            and set(rp["skus"]) < set(cfg["skus"]) and len(set(rp["skus"])) == order["count"]
            and rp["status"] == "candidate" and len(set(rp["brands"])) > 1, "版本或样本不符")
    require(read(workspace / (identifier(order["run_id"]) + "-ack.json")) == receipt(order, review["sha256"])
            and digest(path.parent / "graph.json") == rp["graph_sha256"]
            and digest(path.parent / "review.json") == rp["review_sha256"], "小样未核收或内容变化")
    return read(path.parent / "audit.json", rp["audit_sha256"]), rp


def budget_ceiling(driver_count: int) -> int:
    """Two passes over the catalogue, two sample readbacks, at most two attempts each."""
    pages = (driver_count + evidence.PAGE_SIZE - 1) // evidence.PAGE_SIZE
    return max(20, (2 * pages + 2) * 2)


def bounded(model, folder, limit, prior=None):
    """One budget per run, including failed attempts and resumed work."""
    from model_api import deepseek
    from claim_induction import packed
    from uuid import uuid4
    folder.mkdir(exist_ok=True)
    require(not folder.is_symlink(), "禁止重定向模型缓存")
    lock = Lock()
    available = limit - sum(not read(p).get("reused") for p in folder.glob("*.json"))

    def ask(stage, instruction, data):
        nonlocal available
        prompt = instruction + "\n" + packed(data)
        key = fingerprint([model, stage, prompt])
        target = folder / (key + ".json")
        if target.exists():
            item = read(target)
            require(item["prompt"] == key and item["sha256"] == fingerprint(item["answer"]), "请求摘要不符")
            return item["answer"]
        if prior and key in prior:
            entry = read(Path(prior[key]["path"]), prior[key]["sha256"])
            require(entry["prompt"] == key and entry["stage"] == stage
                    and entry["sha256"] == fingerprint(entry["answer"]), "复用请求不匹配")
            write_state(target, dict(entry, reused=True, usage={}))
            return entry["answer"]
        for attempt in range(2):
            with lock:
                if available <= 0 and stage == "compare_readback":
                    return {}
                require(available > 0, "达到品类模型预算，停止封存")
                available -= 1
            stats = {}
            record = dict(stage=stage, prompt=key, usage=stats)
            pending = folder / ("attempt-" + uuid4().hex + ".json")
            write_state(pending, dict(record, error="interrupted"))
            try:
                answer = deepseek(prompt, dict(model=model, timeout_seconds=240, max_output_tokens=12000,
                                               _usage=stats))
            except (ValueError, TimeoutError, RuntimeError, KeyError) as exc:
                write_state(pending, dict(record, error=type(exc).__name__))
                if attempt:
                    if stage == "compare_readback":
                        return {}
                    raise
                continue
            write_state(pending, dict(record, answer=answer, sha256=fingerprint(answer)))
            pending.replace(target)
            return answer
    return ask


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    run = identifier(cfg["run_id"])
    require(cfg["program_sha256"] == program_hash() and cfg["action"] == ACTION, "程序或动作变更")
    require(type(cfg["budget"]) is int and cfg["budget"] > 0
            and type(cfg["workers"]) is int and 1 <= cfg["workers"] <= 8, "并发或预算越界")
    docs, claims, old, model = inputs(cfg, workspace)
    require(cfg["budget"] <= budget_ceiling(len(old["drivers"])), "超出本版价值目录的回查预算")
    pipeline = fingerprint([cfg[k] for k in ("baseline_sha256", "manifest_sha256", "program_sha256", "budget")])
    full = docs.keys() == old["sources"].keys()
    seed = approved(cfg, pipeline, full, workspace)
    order = dict(action=ACTION, run_id=run, stage="full" if full else "pilot", pipeline=pipeline,
                 plan_sha256=checksum, count=len(docs))
    out = plan.parent / "comparison" / run
    folder = plan.parent / "orders" / run
    with isolated(folder), isolated(out):
        request = submit(agent, workspace, folder, run, "order", order, task=TASK)
        require(read(request) == order, "登记内容不符")
        chain_order._register(out, order)
        previous = out / "manifest.json"
        audit_path, graph_path = out / "audit.json", out / "graph.json"
        used = sum(v for k, v in seed[1]["usage"]["calls"].items() if not k.endswith("_reused")) if seed else 0
        ask = bounded(model, out / "calls", cfg["budget"] - used, cfg.get("prior"))
        if not audit_path.exists():
            if seed:
                draft, opinion = seed[0]["draft"], seed[0]["opinion"]
            else:
                uses = {c["use"] for key, slot in claims["slots"].items() if key.partition("/")[0] in docs
                        for c in slot["decision"]["claims"]}
                draft = evidence.dictionary(old["drivers"], uses, ask, cfg["workers"])
                opinion = evidence.challenge(docs, claims, old, draft, ask, cfg["workers"])
            catalog = evidence.reconcile(old, draft, opinion)
            decisions = evidence.review(docs, claims, catalog)
            write_state(audit_path, dict(draft=draft, opinion=opinion, catalog=catalog, decisions=decisions))
        audit = read(audit_path)
        if seed:
            require(audit["catalog"] == seed[0]["catalog"] and all(
                audit["decisions"][k] == v for k, v in seed[0]["decisions"].items()), "已验收小样被替换")
        graph = evidence.project(docs, claims, old, audit["catalog"], audit["decisions"])
        counts = verify(graph, docs, claims, old, audit)
        if not graph_path.exists():
            write_state(graph_path, graph)
        require(read(graph_path) == graph and program_hash() == cfg["program_sha256"], "复验或版本不一致")
        review_path = out / "review.json"
        samples = readback(graph, old, ask, cfg.get("focus", []), set(seed[1]["skus"]) if seed else ())
        if not review_path.exists():
            write_state(review_path, samples)
        require(read(review_path) == samples, "独立抽检变化")
        rp = dict(order=order, scope=old["scope"], status="candidate", skus=sorted(docs),
                  review_sha256=digest(review_path), reviewed=len(samples),
                  brands=sorted({d["identity"]["brand"] for d in docs.values()}), counts=counts,
                  graph_sha256=digest(graph_path), audit_sha256=digest(audit_path),
                  usage=claim_order.usage(out / "calls"))
        if not previous.exists():
            write_state(previous, rp)
        require(read(previous) == rp, "封存回读不一致")
        ack = receipt(order, digest(previous))
        submit(agent, workspace, folder, run, "ack", ack, task=TASK)
        print(ack, counts, rp["usage"], flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("checksum")
    cli.add_argument("--agent", required=True, type=Path)
    cli.add_argument("--workspace", required=True, type=Path)
    args = cli.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
