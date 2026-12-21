"""OpenClaw dispatch and readback for a non-publishable category candidate."""
import argparse
from pathlib import Path

import category_snapshot
import chain_order
import snapshot_check
import snapshot_sources
from comparison_order import receipt
from intake import identifier, read, require
from need_order import isolated
from role_evidence_order import seal
from role_facts_order import _registered
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "verify_category_snapshot"
TASK = "品类统一候选清单与跨图独立复验"
CHECKS = ("lineage", "coverage", "directions", "drilldown", "counterexamples", "replay")


def program_hash():
    modules = ("category_snapshot", "snapshot_sources", "snapshot_check", "snapshot_order")
    return fingerprint([snapshot_sources.supply.program_hash(),
                        {k: digest(Path(__file__).with_name(k + ".py")) for k in modules}])


def _order(cfg, checksum, data):
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "动作或程序版本不符")
    keys = [identifier(k) for k in cfg["skus"]]
    population = data.basis["profiles"]
    require(len(set(keys)) == len(keys) and set(keys) <= population.keys() and
            len({population[s]["identity"]["brand"] for s in keys} - {"", None}) > 1,
            "范围重复、越界或未跨品牌")
    stage = "full" if set(keys) == population.keys() else "pilot"
    require(bool(cfg.get("pilot")) == (stage == "full"), "全量必须绑定独立验收的小样")
    pipeline = fingerprint([cfg["program_sha256"], cfg["commit"], cfg["accepted"], data.edition()])
    return dict(run_id=identifier(cfg["run_id"]), action=ACTION, stage=stage, count=len(keys),
                plan_sha256=checksum, pipeline=pipeline)


def readback(path, sha, workspace, data=None):
    """Re-open the exact candidate using its pinned plan, never a mutable current link."""
    report = read(path, sha)
    order = report["order"]
    name = identifier(order["run_id"])
    plan = path.parents[2] / "plan.json"
    require(path == plan.parent / "snapshots" / name / "manifest.json", "批次路径不一致")
    cfg = read(plan, order["plan_sha256"])
    _registered(workspace, order, sha)
    if data is None:
        data = snapshot_sources.load(cfg["accepted"], workspace)
    require(_order(cfg, order["plan_sha256"], data) == order and report["scope"] == data.scope
            and report["edition"] == data.edition() and report["status"] == "candidate"
            and report["skus"] == sorted(cfg["skus"]) and report["commit"] == cfg["commit"]
            and report["program_sha256"] == cfg["program_sha256"] and report["model_calls"] == 0
            and report["pilot"] == cfg.get("pilot") and report["accepted"] == cfg["accepted"],
            "批次范围、版本或状态不一致")
    graph = read(path.parent / "graph.json", report["files"]["graph"])
    require(snapshot_check.verify(graph, data, report["skus"]) == report["counts"], "封存读回不一致")
    if order["stage"] == "full":
        _compare(graph, _pilot(cfg, order, workspace, data))
    return graph


def _pilot(cfg, order, workspace, data):
    ref = cfg["pilot"]
    proof = read(Path(ref["path"]), ref["sha256"])
    require(proof["decision"] == "pass" and proof["reviewer"]
            and all(proof["checks"].get(k) is True for k in CHECKS), "小样独立验收不完整")
    path = Path(proof["manifest"])
    prior = read(path, proof["sha256"])
    require(prior["order"]["stage"] == "pilot" and prior["order"]["pipeline"] == order["pipeline"]
            and set(prior["skus"]) < set(cfg["skus"]), "小样与全量不是同版或范围不符")
    return readback(path, proof["sha256"], workspace, data)


def _compare(graph, pilot):
    for key, before in pilot.items():
        if key in ("products", "supply_reviews"):
            require(all(graph[key].get(k) == v for k, v in before.items()), "全量改变了小样结果")
        else:
            require(graph[key] == before, "全量改变了共同来源或分母")


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    require(plan.name == "plan.json" and cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(),
            "动作、计划或程序不符")
    data = snapshot_sources.load(cfg["accepted"], workspace)
    order = _order(cfg, checksum, data)
    pilot = _pilot(cfg, order, workspace, data) if order["stage"] == "full" else None
    name = order["run_id"]
    keys = sorted(cfg["skus"])
    out = plan.parent / "snapshots" / name
    messages = plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        request = submit(agent, workspace, messages, name, "order", order, task=TASK)
        require(read(request) == order, "登记内容变化")
        chain_order._register(out, order)
        graph = category_snapshot.build(data, keys)
        counts = snapshot_check.verify(graph, data, keys)
        if pilot:
            _compare(graph, pilot)
        snapshot_sources.recheck(data.assets)
        require(cfg["program_sha256"] == program_hash() and digest(plan) == checksum, "封存前版本变化")
        report = dict(order=order, commit=cfg["commit"], program_sha256=cfg["program_sha256"], skus=keys,
                      scope=data.scope, edition=data.edition(), status="candidate", counts=counts,
                      files=dict(graph=seal(out / "graph.json", graph)), accepted=cfg["accepted"],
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
