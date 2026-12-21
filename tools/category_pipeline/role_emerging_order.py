"""OpenClaw dispatch of a scope-pinned, read-only longitudinal supply observation."""
import argparse
from pathlib import Path

import chain_order
import chain_inputs
import driver_basis_order as upstream
from role_facts_order import _registered
import role_emerging as builder
import role_emerging_check as audit
from comparison_order import receipt
from intake import identifier, read, require
from need_order import isolated
from role_evidence_order import seal
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "observe_value_supply"
TASK = "新兴价值候选、价格迁移和独立复验"
CHECKS = ("scope", "timing", "entrants", "counterexamples", "sensitivity", "replay")


def program_hash():
    files = ("role_emerging", "role_emerging_check", "role_emerging_order")
    return fingerprint([upstream.program_hash(), {k: digest(Path(__file__).with_name(k + ".py")) for k in files}])


def _accepted(ref, workspace, action, checks):
    proof = read(Path(ref["path"]), ref["sha256"])
    require(proof["decision"] == "pass" and proof["reviewer"] and
            all(proof["checks"].get(k) is True for k in checks), "缺独立验收依据")
    path = Path(proof["manifest"])
    report = read(path, proof["sha256"])
    ticket = report["order"]
    require(ticket["action"] == action and ticket["stage"] == "full" and report["status"] == "candidate"
            and report["model_calls"] == 0 and ticket["count"] == len(report["skus"]), "须用已验收的全量候选")
    _registered(workspace, ticket, proof["sha256"])
    graph = read(path.parent / "graph.json", report["files"]["graph"])
    require(graph["scope"] == report["scope"] and graph["source"] == report["source"], "来源不一致")
    return report, graph, path


def inputs(cfg, workspace):
    report, graph, path = _accepted(cfg["basis"], workspace, upstream.ACTION, upstream.CHECKS)
    name = identifier(report["order"]["run_id"])
    plan = path.parents[2] / "plan.json"
    prior = read(plan, report["order"]["plan_sha256"])
    require(path == plan.parent / "basis" / name / "manifest.json" and prior["run_id"] == name
            and report["program_sha256"] == prior["program_sha256"] == upstream.program_hash()
            and sorted(prior["skus"]) == report["skus"] == sorted(graph["profiles"]), "比较依据版本或范围变化")
    raw = upstream.inputs(prior, workspace)
    require(raw["scope"] == graph["scope"] and raw["pins"] == graph["source"]
            and upstream.audit.verify(graph, raw, report["skus"]) == report["counts"], "上游复验失败")
    pointer = prior
    for link in ["plan"] * 5 + ["peer_plan", "field_plan", "evidence_plan", "baseline"]:
        pointer = read(Path(pointer[link]), pointer[link + "_sha256"])
    require(pointer["metrics_sha256"] == raw["facts"]["source"]["upstream"]["metrics"]
            and sorted(pointer["skus"]) == report["skus"], "周成交版本或名单不一致")
    roster, weekly = chain_inputs.metrics(pointer, raw["scope"],
                                          {s: n["identity"] for s, n in graph["profiles"].items()})
    pins = dict(basis=report["files"]["graph"], review=cfg["basis"]["sha256"], metrics=pointer["metrics_sha256"],
                market_only=sorted(roster.keys() - graph["profiles"].keys()), previous=None)
    previous = None
    if cfg.get("previous"):
        old, previous, _ = _accepted(cfg["previous"], workspace, ACTION, CHECKS)
        require(previous["schema"] == "emerging-supply-v1" and previous["anchors"] == old["skus"]
                and old["program_sha256"] == program_hash(), "历史基准版本不兼容")
        pins["previous"] = dict(graph=old["files"]["graph"], review=cfg["previous"]["sha256"])
    policy = cfg["policy"]
    require(set(policy) == {"week_field", "windows", "unverified"}, "观察策略缺项或越界")
    return dict(scope=raw["scope"], pins=pins, market=pointer["config"]["market"], basis=graph,
                previous=previous, policy=policy, weekly=weekly)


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
            and len({data["basis"]["profiles"][s]["identity"]["brand"] for s in keys} - {None, ""}) > 1,
            "小样版本、范围或品牌不符")
    _registered(workspace, before, review["sha256"])
    graph = read(path.parent / "graph.json", report["files"]["graph"])
    require(audit.verify(graph, data, keys) == report["counts"] and report["model_calls"] == 0, "小样复查失败")
    return graph


def build(data, keys):
    graph = builder.generate(data, keys)
    for group in graph["groups"].values():
        group["checks"] = audit.screen(group, graph["rules"])
    return graph


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    name = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "动作或程序版本变化")
    data = inputs(cfg, workspace)
    keys = sorted(cfg["skus"])
    require(set(keys) <= data["basis"]["profiles"].keys() and len(set(keys)) == len(keys)
            and len({data["basis"]["profiles"][s]["identity"]["brand"] for s in keys} - {None, ""}) > 1, "机型重复、越界或未跨品牌")
    stage = "full" if set(keys) == data["basis"]["profiles"].keys() else "pilot"
    order = dict(run_id=name, action=ACTION, count=len(keys), stage=stage, plan_sha256=checksum,
                 pipeline=fingerprint([cfg["program_sha256"], cfg["commit"], data["pins"], cfg["policy"]]))
    pilot = approved(cfg, order, workspace, data)
    out = plan.parent / "emerging" / name
    messages = plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        request = submit(agent, workspace, messages, name, "order", order, task=TASK)
        require(read(request) == order, "登记内容变化")
        chain_order._register(out, order)
        graph = build(data, keys)
        counts = audit.verify(graph, data, keys)
        if pilot:
            require(all(graph["groups"][s] == v for s, v in pilot["groups"].items()), "小样与全量不一致")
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
