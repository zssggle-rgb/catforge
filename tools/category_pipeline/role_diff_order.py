"""OpenClaw registration and sealed, candidate-only, evidence-bound product differences."""
import argparse
from pathlib import Path

import chain_order
import claim_order
import comparison_order
import role_core_order as upstream
from role_facts_order import _registered
import role_diff as builder
import role_diff_check as audit
from comparison_order import receipt
from intake import identifier, read, require
from need_order import isolated
from role_evidence_order import seal
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "compare_value_differences"
TASK = "差异化价值比较及独立复验"
CHECKS = ("scope", "opponents", "evidence", "rates", "counterexamples", "replay")
MAX_CALLS = 20


def program_hash():
    files = ("role_diff", "role_diff_check", "role_diff_order", "comparison_order", "claim_order")
    return fingerprint([upstream.program_hash(), {k: digest(Path(__file__).with_name(k + ".py")) for k in files}])


def inputs(cfg, workspace):
    plan = Path(cfg["plan"])
    prior = read(plan, cfg["plan_sha256"])
    name = identifier(prior["run_id"])
    folder = plan.parent / "roles" / name
    report = read(folder / "manifest.json", cfg["manifest_sha256"])
    order = report["order"]
    require(prior["program_sha256"] == upstream.program_hash() and prior["action"] == upstream.ACTION
            and order["action"] == upstream.ACTION and order["stage"] == "full" and order["run_id"] == name
            and order["plan_sha256"] == cfg["plan_sha256"] and report["status"] == "candidate",
            "上游须为同版全量核心与基础候选")
    _registered(workspace, order, cfg["manifest_sha256"])
    review = read(plan.parent / "independent.json", cfg["review_sha256"])
    require(review["sha256"] == cfg["manifest_sha256"] and Path(review["manifest"]) == folder / "manifest.json"
            and review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in upstream.CHECKS), "核心与基础候选未独立验收")
    raw = upstream.inputs(prior, workspace)
    core = read(folder / "graph.json", report["files"]["graph"])
    masks = read(folder / "masks.json", report["files"]["masks"])
    require(report["scope"] == raw["scope"] and report["source"] == raw["pins"]
            and report["skus"] == sorted(prior["skus"]) == sorted(raw["facts"]["index"])
            and report["program_sha256"] == prior["program_sha256"] and order["count"] == len(report["skus"])
            and report["counts"] == upstream.audit.verify(core, raw, report["skus"], masks), "上游角色复验失败")
    pointer = prior
    for link, sha in (("plan", "plan_sha256"),) * 3 + (
            ("peer_plan", "peer_plan_sha256"), ("field_plan", "field_plan_sha256"),
            ("evidence_plan", "evidence_plan_sha256"), ("baseline", "baseline_sha256")):
        pointer = read(Path(pointer[link]), pointer[sha])
    pins = dict(core=report["files"]["graph"], masks=report["files"]["masks"], manifest=cfg["manifest_sha256"],
                review=cfg["review_sha256"], upstream=raw["pins"], model=pointer["model"])
    return dict(facts=raw["facts"], core=core, masks=masks, pins=pins, model=pointer["model"],
                scope=raw["scope"], nodes=raw["nodes"], grouping=raw["grouping"])


def approved(cfg, order, workspace, data):
    proof = cfg.get("pilot")
    if order["stage"] == "pilot":
        require(not proof, "小样不能带验收单")
        return None, [], 0
    require(proof, "全量须先独立验收小样")
    review = read(Path(proof["path"]), proof["sha256"])
    require(review["decision"] == "pass" and review["reviewer"] and
            all(review["checks"].get(k) is True for k in CHECKS), "独立验收未通过")
    path = Path(review["manifest"])
    report = read(path, review["sha256"])
    before = report["order"]
    keys = report["skus"]
    require(before["stage"] == "pilot" and before["action"] == ACTION and before["pipeline"] == order["pipeline"]
            and report["status"] == "candidate" and report["source"] == data["pins"]
            and before["count"] == len(set(keys)) == len(keys) and set(keys) < set(cfg["skus"])
            and len({data["nodes"][s]["brand"] for s in keys} - {None, ""}) > 1,
            "小样版本、范围或品牌不符")
    _registered(workspace, before, review["sha256"])
    graph = read(path.parent / "graph.json", report["files"]["graph"])
    votes = read(path.parent / "reviews.json", report["files"]["reviews"])
    require(audit.verify(graph, data, keys, votes) == report["counts"], "小样复查失败")
    return graph, votes, report["budget_used"]


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    name = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "动作或程序版本变化")
    data = inputs(cfg, workspace)
    keys = sorted(cfg["skus"])
    require(set(keys) <= data["facts"]["index"].keys() and len(set(keys)) == len(keys)
            and len({data["nodes"][s]["brand"] for s in keys} - {None, ""}) > 1, "机型重复、越界或未跨品牌")
    stage = "full" if set(keys) == data["facts"]["index"].keys() else "pilot"
    order = dict(run_id=name, action=ACTION, count=len(keys), stage=stage, plan_sha256=checksum,
                 pipeline=fingerprint([cfg["program_sha256"], cfg["commit"], data["pins"]]))
    pilot, accepted, spent = approved(cfg, order, workspace, data)
    budget = cfg["max_calls"]
    limit = cfg["batches"]
    require(type(budget) is int and type(limit) is int and 0 <= budget <= MAX_CALLS - spent
            and 0 <= limit <= MAX_CALLS and (limit <= budget or cfg.get("prior"))
            and (pilot or limit <= 3), "模型预算越界")
    out = plan.parent / "differences" / name
    messages = plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        request = submit(agent, workspace, messages, name, "order", order, task=TASK)
        require(read(request) == order, "登记内容变化")
        chain_order._register(out, order)
        unreviewed = sorted(set(keys) - (set(pilot["products"]) if pilot else set()))
        ask = comparison_order.bounded(data["model"], out / "calls", budget, cfg.get("prior"))
        proposed = builder.review(data, unreviewed, limit, ask)
        vetted = audit.screen(data, proposed)
        votes = sorted(audit.alternate_methods(data, vetted, ask) + accepted)
        graph = builder.generate(data, keys, votes)
        counts = audit.verify(graph, data, keys, votes)
        if pilot:
            require(all(graph["products"][s] == v for s, v in pilot["products"].items()), "小样与全量不符")
        usage = claim_order.usage(out / "calls")
        cost = sum(n for k, n in usage["calls"].items() if not k.endswith("_reused"))
        require(cost <= budget, "模型预算不符")
        require(cfg["program_sha256"] == program_hash() and digest(plan) == checksum, "封存前版本变化")
        report = dict(order=order, commit=cfg["commit"], program_sha256=cfg["program_sha256"], skus=keys,
                      scope=data["scope"], source=data["pins"], status="candidate", counts=counts,
                      files=dict(graph=seal(out / "graph.json", graph), reviews=seal(out / "reviews.json", votes),
                                 proposals=seal(out / "proposals.json", proposed)),
                      pilot=cfg.get("pilot"), model_calls=cost, budget_used=spent + cost, usage=usage)
        sha = seal(out / "manifest.json", report)
        submit(agent, workspace, messages, name, "ack", receipt(order, sha), task=TASK)
        _registered(workspace, order, sha)
        print(name, sha, counts, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
