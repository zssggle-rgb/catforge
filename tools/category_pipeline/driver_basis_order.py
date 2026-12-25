"""OpenClaw registration and sealed, candidate-only, per-factor evidence."""
import argparse
from pathlib import Path

import chain_order
import chain_inputs
import role_diff_order as upstream
from role_facts_order import _registered
import driver_basis as builder
import driver_basis_check as audit
from comparison_order import receipt
from intake import identifier, read, require, verified_materials
from need_order import isolated
from role_evidence_order import seal
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "index_driver_basis"
TASK = "单款价值驱动因素比较依据及独立复验"
CHECKS = ("scope", "opponents", "evidence", "context", "counterexamples", "replay")


def program_hash():
    files = ("driver_basis", "driver_basis_check", "driver_basis_order", "choice_links",
             "choice_links_check", "choice_review", "check_evidence_scope", "evidence_scope")
    return fingerprint([upstream.program_hash(), {k: digest(Path(__file__).with_name(k + ".py")) for k in files}])


def inputs(cfg, workspace):
    plan = Path(cfg["plan"])
    prior = read(plan, cfg["plan_sha256"])
    name = identifier(prior["run_id"])
    folder = plan.parent / "differences" / name
    report = read(folder / "manifest.json", cfg["manifest_sha256"])
    order = report["order"]
    require(prior["program_sha256"] == upstream.program_hash() and prior["action"] == upstream.ACTION
            and order["action"] == upstream.ACTION and order["stage"] == "full" and order["run_id"] == name
            and order["plan_sha256"] == cfg["plan_sha256"] and report["status"] == "candidate",
            "上游须为同版全量差异化比较候选")
    _registered(workspace, order, cfg["manifest_sha256"])
    review = read(plan.parent / "independent.json", cfg["review_sha256"])
    require(review["sha256"] == cfg["manifest_sha256"] and Path(review["manifest"]) == folder / "manifest.json"
            and review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in upstream.CHECKS), "差异化比较候选未独立验收")
    raw = upstream.inputs(prior, workspace)
    diff = read(folder / "graph.json", report["files"]["graph"])
    votes = read(folder / "reviews.json", report["files"]["reviews"])
    require(report["scope"] == raw["scope"] and report["source"] == raw["pins"]
            and report["skus"] == sorted(prior["skus"]) == sorted(raw["facts"]["index"])
            and report["program_sha256"] == prior["program_sha256"] and order["count"] == len(report["skus"])
            and report["counts"] == upstream.audit.verify(diff, raw, report["skus"], votes), "上游对照复验失败")
    pointer = prior
    for _ in range(3):
        pointer = read(Path(pointer["plan"]), pointer["plan_sha256"])
    plan = Path(pointer["plan"])
    origin = read(plan, pointer["plan_sha256"])
    pin = raw["facts"]["source"]["upstream"]
    folder = plan.parent / "grounding" / identifier(origin["run_id"])
    ground = read(folder / "graph.json", pin["graph"])
    pointer = origin
    for link in ("peer_plan", "field_plan", "evidence_plan", "baseline"):
        pointer = read(Path(pointer[link]), pointer[link + "_sha256"])
    batch, scope, needs_root, needs_report = chain_inputs.sources(pointer)
    docs = {d["identity"]["sku"]: d for d in verified_materials(Path(batch["manifest"]), batch["manifest_sha256"])}
    require(scope == raw["scope"] == ground["scope"] and set(report["skus"]) <= docs.keys(),
            "单款或价值归属批次不符")
    pins = dict(diff=report["files"]["graph"], manifest=cfg["manifest_sha256"], review=cfg["review_sha256"],
                profiles=batch["manifest_sha256"], upstream=raw["pins"], grounding=pin["graph"],
                periods=pin["periods"], channels=pin["channels"])
    data = dict(facts=raw["facts"], scope=scope, nodes=raw["nodes"], ground=ground, diff=diff, docs=docs, pins=pins)
    if "choice_receipt" in cfg:
        _bind_choices(data, cfg["choice_receipt"], needs_root, needs_report["graph_sha256"])
    return data


def _bind_choices(data, source, needs_root, needs_sha):
    path = Path(source["path"])
    receipt = read(path, source["sha256"])
    require(receipt["scope"] == data["scope"] and receipt["base"] == data["pins"] and receipt["needs"] == needs_sha
            and receipt["publishable"] is False and data["ground"]["source"]["needs"] == needs_sha
            and all(receipt["program"][k] == digest(Path(__file__).with_name(k + ".py"))
                    for k in ("choice_links", "choice_review", "choice_links_check", "driver_basis",
                              "driver_basis_check", "evidence_scope", "check_evidence_scope")),
            "补查来源、需求版或方法不匹配")
    data.update(needs=read(needs_root / "graph.json", needs_sha),
                choice_reviews=read(path.with_name("reviews.json"), receipt["files"]["reviews"]),
                pins=dict(data["pins"], choice_receipt=source["sha256"]))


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
    require(audit.verify(graph, data, keys) == report["counts"] and report["model_calls"] == 0, "小样复查失败")
    return graph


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
    pilot = approved(cfg, order, workspace, data)
    out = plan.parent / "basis" / name
    messages = plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        request = submit(agent, workspace, messages, name, "order", order, task=TASK)
        require(read(request) == order, "登记内容变化")
        chain_order._register(out, order)
        graph = builder.generate(data, keys)
        counts = audit.verify(graph, data, keys)
        if pilot:
            for section in ("profiles", "comparisons"):
                require(all(graph[section][s] == v for s, v in pilot[section].items()), "小样与全量不一致")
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
