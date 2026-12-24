"""OpenClaw registration and sealed, deterministic market evidence projection."""
import argparse
from pathlib import Path

import chain_order
import reason_order as upstream
import role_facts as builder
import role_facts_check as audit
from comparison_order import receipt
from intake import identifier, read, require
from need_order import isolated
from role_evidence_order import seal
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "project_role_facts"
TASK = "市场角色竞争事实与证据关联"
CHECKS = ("denominators", "competition", "counterexamples", "unknown", "replay")


def program_hash():
    files = ("role_facts", "role_facts_check", "role_facts_order", "field_markets")
    return fingerprint([upstream.program_hash(), {k: digest(Path(__file__).with_name(k + ".py")) for k in files}])


def _registered(workspace, order, sha):
    run = identifier(order["run_id"])
    require(read(workspace / (run + "-order.json")) == order
            and read(workspace / (run + "-ack.json")) == receipt(order, sha), "未登记或未核收")


def inputs(cfg, workspace):
    plan = Path(cfg["plan"])
    prior = read(plan, cfg["plan_sha256"])
    name = identifier(prior["run_id"])
    folder = plan.parent / "comparisons" / name
    report = read(folder / "manifest.json", cfg["manifest_sha256"])
    order = report["order"]
    require(prior["program_sha256"] == upstream.program_hash() and prior["action"] == upstream.ACTION
            and order["action"] == upstream.ACTION and order["stage"] == "full" and order["run_id"] == name
            and order["plan_sha256"] == cfg["plan_sha256"] and report["status"] == "candidate",
            "上游须为同版全量比较")
    _registered(workspace, order, cfg["manifest_sha256"])
    data = upstream.inputs(prior, workspace)
    graph, votes = [read(folder / (k + ".json"), report["files"][k]) for k in ("graph", "votes")]
    require(report["scope"] == data["scope"] and report["source"] == data["pin"]
            and report["skus"] == sorted(prior["skus"]) == sorted(data["docs"])
            and order["count"] == len(report["skus"]) and graph["schema"] == "reason-comparison-v2"
            and report["counts"] == upstream.audit.verify(graph, data, report["skus"], votes),
            "整机证据或上游范围不符")
    data.update(reviews=graph["products"], pins=dict(upstream=data["pin"], chain=data["source"],
                comparisons=report["files"]["graph"], manifest=cfg["manifest_sha256"]))
    return data


def approved(cfg, order, workspace, data):
    proof = cfg.get("pilot")
    if order["stage"] == "pilot":
        require(not proof, "小样不能带验收单")
        return None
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
    require(audit.verify(graph, data, keys) == report["counts"], "小样复查失败")
    return graph


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    name = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "动作或程序版本变化")
    data = inputs(cfg, workspace)
    keys = sorted(cfg["skus"])
    require(set(keys) <= data["docs"].keys() and len(set(keys)) == len(keys)
            and len({data["nodes"][s]["brand"] for s in keys} - {None, ""}) > 1, "机型重复、越界或未跨品牌")
    stage = "full" if set(keys) == data["docs"].keys() else "pilot"
    order = dict(run_id=name, action=ACTION, count=len(keys), stage=stage, plan_sha256=checksum,
                 pipeline=fingerprint([cfg["program_sha256"], cfg["commit"], data["pins"]]))
    pilot = approved(cfg, order, workspace, data)
    out = plan.parent / "facts" / name
    messages = plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        request = submit(agent, workspace, messages, name, "order", order, task=TASK)
        require(read(request) == order, "登记内容变化")
        chain_order._register(out, order)
        graph = builder.generate(data, keys)
        counts = audit.verify(graph, data, keys)
        if pilot:
            for k in ("markets", "products", "index"):
                require(all(graph[k][i] == v for i, v in pilot[k].items()), "小样与全量不符")
        require(cfg["program_sha256"] == program_hash() and digest(plan) == checksum, "封存前版本变化")
        report = dict(order=order, commit=cfg["commit"], program_sha256=cfg["program_sha256"], skus=keys,
                      scope=data["scope"], source=data["pins"], status="candidate", counts=counts,
                      files=dict(graph=seal(out / "graph.json", graph)), pilot=cfg.get("pilot"), model_calls=0)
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
