"""OpenClaw registration and sealed, deterministic scoped base and core candidates."""
import argparse
from pathlib import Path

import chain_order
import peer_order
import role_facts_order as upstream
from role_facts_order import _registered
import role_core as builder
import role_core_check as audit
from comparison_order import receipt
from intake import identifier, read, require
from need_order import isolated
from role_evidence_order import seal
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "market_core_base"
TASK = "基础与核心价值分层候选及复验"
CHECKS = ("supply", "masks", "scopes", "counterexamples", "unknown", "replay")


def program_hash():
    files = ("role_core", "role_core_check", "role_core_order")
    return fingerprint([upstream.program_hash(), {k: digest(Path(__file__).with_name(k + ".py")) for k in files}])


def inputs(cfg, workspace):
    plan = Path(cfg["plan"])
    prior = read(plan, cfg["plan_sha256"])
    name = identifier(prior["run_id"])
    folder = plan.parent / "facts" / name
    report = read(folder / "manifest.json", cfg["manifest_sha256"])
    order = report["order"]
    require(prior["program_sha256"] == upstream.program_hash() and prior["action"] == upstream.ACTION
            and order["action"] == upstream.ACTION and order["stage"] == "full" and order["run_id"] == name
            and order["plan_sha256"] == cfg["plan_sha256"] and report["status"] == "candidate",
            "上游须为同版全量竞争事实")
    _registered(workspace, order, cfg["manifest_sha256"])
    review = read(plan.parent / "independent.json", cfg["review_sha256"])
    require(review["sha256"] == cfg["manifest_sha256"] and Path(review["manifest"]) == folder / "manifest.json"
            and review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in upstream.CHECKS), "事实图未独立验收")
    raw = upstream.inputs(prior, workspace)
    facts = read(folder / "graph.json", report["files"]["graph"])
    require(report["scope"] == raw["scope"] and report["source"] == raw["pins"]
            and report["skus"] == sorted(prior["skus"]) == sorted(raw["docs"])
            and report["program_sha256"] == prior["program_sha256"] and order["count"] == len(report["skus"])
            and report["counts"] == upstream.audit.verify(facts, raw, report["skus"]), "竞争事实复验失败")
    reason = read(Path(prior["plan"]), prior["plan_sha256"])
    evidence = read(Path(reason["plan"]), reason["plan_sha256"])
    peer = read(Path(evidence["peer_plan"]), evidence["peer_plan_sha256"])
    require(evidence["peer_manifest_sha256"] == raw["source"]["peers"]
            and peer["program_sha256"] == peer_order.program_hash(), "竞品版本不一致")
    ranking = peer_order.inputs(peer, workspace)
    require(ranking["scope"] == raw["scope"] and ranking["pin"] == raw["source"]["purposes"], "重排输入不一致")
    market = raw["market"]
    grouping = {"P." + k for k in [*market["spec_fields"], market.get("capacity_field")] if k}
    original = {s: [row["sku"] for row in rows] for s, rows in raw["main"].items()}
    pins = dict(facts=report["files"]["graph"], manifest=cfg["manifest_sha256"], review=cfg["review_sha256"],
                peers=raw["source"]["peers"], periods=raw["pin"]["periods"])
    return dict(facts=facts, scope=raw["scope"], nodes=raw["nodes"], ranking=ranking,
                original=original, grouping=grouping, pins=pins)


def rankings(data):
    result = {}
    for q in sorted(data["facts"]["topics"]):
        tracking = builder.rerank(data["ranking"], data["nodes"], q)
        result[q] = audit.check_mask(data["ranking"], data["nodes"], q, tracking)
        print("checked", len(result), flush=True)
    return result


def approved(cfg, order, workspace, data):
    proof = cfg.get("pilot")
    if order["stage"] == "pilot":
        require(not proof, "小样不能带验收单")
        return None, None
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
    masks = read(path.parent / "masks.json", report["files"]["masks"])
    require(audit.verify(graph, data, keys, masks) == report["counts"], "小样复查失败")
    return graph, masks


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
    pilot, masks = approved(cfg, order, workspace, data)
    out = plan.parent / "roles" / name
    messages = plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        request = submit(agent, workspace, messages, name, "order", order, task=TASK)
        require(read(request) == order, "登记内容变化")
        chain_order._register(out, order)
        if masks is None:
            masks = rankings(data)
        graph = builder.generate(data, keys, masks)
        counts = audit.verify(graph, data, keys, masks)
        if pilot:
            for k in ("markets", "products"):
                require(all(graph[k][i] == v for i, v in pilot[k].items()), "小样与全量不符")
        require(cfg["program_sha256"] == program_hash() and digest(plan) == checksum, "封存前版本变化")
        report = dict(order=order, commit=cfg["commit"], program_sha256=cfg["program_sha256"], skus=keys,
                      scope=data["scope"], source=data["pins"], status="candidate", counts=counts,
                      files=dict(graph=seal(out / "graph.json", graph), masks=seal(out / "masks.json", masks)),
                      pilot=cfg.get("pilot"), model_calls=0)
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
