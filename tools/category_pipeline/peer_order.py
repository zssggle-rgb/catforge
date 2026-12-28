"""OpenClaw registration and receipt for a sealed, candidate-only peer comparison."""
import argparse
from pathlib import Path

import chain_inputs
import chain_order
import comparison_order
import field_order
import field_verify
import peer_links
import peer_verify
from intake import identifier, read, require
from need_order import isolated
from run import digest, fingerprint, write_state
from sku_openclaw import submit

ACTION = "compare_purpose_peers"
TASK = "竞品与替代关系生成及独立复验"
CHECKS = ("identity", "recurrence", "substitution", "price", "negative", "replay")


def program_hash():
    modules = ("peer_order", "peer_purposes", "peer_audit", "peer_tracking", "peer_tracking_check",
               "peer_program", "peer_bootstrap", "peer_board", "peer_rules", "peer_configuration",
               "peer_market", "peer_budget", "peer_use", "peer_substitutes", "peer_countercheck")
    return fingerprint([field_order.program_hash(), {
        k: digest(Path(__file__).with_name(k + ".py")) for k in modules},
        digest(Path(__file__).with_name("peer_rules.json"))])


def inputs(cfg, workspace):
    path = Path(cfg["field_plan"])
    field = read(path, cfg["field_plan_sha256"])
    run = identifier(field["run_id"])
    folder = path.parent / "purposes" / run
    pin = cfg["field_manifest_sha256"]
    report = read(folder / "manifest.json", pin)
    order = report["order"]
    require(order["stage"] == "full" and report["status"] == "candidate"
            and order["action"] == field_order.ACTION == field["action"] and order["run_id"] == run
            and order["plan_sha256"] == cfg["field_plan_sha256"]
            and read(workspace / (run + "-order.json")) == order
            and read(workspace / (run + "-ack.json")) == comparison_order.receipt(order, pin),
            "须使用已核收的全量购买目的")
    data = field_order.inputs(field, workspace)
    graph = read(folder / "graph.json", report["files"]["graph"])
    data["audit"] = read(folder / "audit.json", report["files"]["audit"])
    require(field_verify.verify(graph, data) == report["counts"]
            and sorted(data["docs"]) == report["skus"] == sorted(data["values"]["sources"])
            and graph["source"] == data["pin"] and report["scope"] == data["scope"], "战场独立复查失败")
    prior = read(Path(field["evidence_plan"]), field["evidence_plan_sha256"])
    baseline = read(Path(prior["baseline"]), prior["baseline_sha256"])
    roster, weekly = chain_inputs.metrics(baseline, data["scope"], {s: d["identity"] for s, d in data["docs"].items()})
    keys = sorted(cfg["skus"])
    require(len(keys) == len(set(keys)) and set(keys) <= data["docs"].keys()
            and len({roster[s]["brand_name"] for s in keys} - {None, ""}) > 1, "须跨品牌且不重复")
    facets = cfg["facets"]
    require(isinstance(facets, list) and all(isinstance(q, str) and q.startswith("P.") for q in facets),
            "规格维度须为参数标识")
    result = dict(skus=keys, scope=data["scope"], markets=data["markets"], purposes=graph,
                comparison=data["comparison"], registered=data["registered"], docs=data["docs"],
                config=baseline["config"], pin=pin, fact_plan=baseline,
                weekly=weekly, roster=roster, facets=facets)
    if "tracking" in cfg:
        from peer_tracking import validate
        validate(cfg["tracking"])
        result["tracking"] = cfg["tracking"]
    return result


def approved(cfg, order, workspace, data):
    proof = cfg.get("pilot")
    if order["stage"] == "pilot":
        require(not proof, "小样不得带验收单")
        return None
    require(proof, "未通过跨品牌小样验收")
    review = read(Path(proof["path"]), proof["sha256"])
    checks = CHECKS + (("ranking", "sparse", "reverse") if "tracking" in data else ())
    require(review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in checks), "小样未通过全部检查")
    path = Path(review["manifest"])
    report = read(path, review["sha256"])
    old = report["order"]
    require(old["action"] == ACTION and old["stage"] == "pilot" and report["status"] == "candidate"
            and old["pipeline"] == order["pipeline"] and set(report["skus"]) < set(data["skus"])
            and len(set(report["skus"])) == old["count"]
            and len({data["roster"][s]["brand_name"] for s in report["skus"]} - {None, ""}) > 1
            and read(workspace / (identifier(old["run_id"]) + "-order.json")) == old
            and read(workspace / (old["run_id"] + "-ack.json")) == comparison_order.receipt(old, review["sha256"]),
            "小样回执、程序、数据或范围不符")
    sample = read(path.parent / "graph.json", report["graph_sha256"])
    require(peer_verify.verify(sample, dict(data, skus=report["skus"])) == report["counts"], "小样结果变化")
    return review["sha256"]


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    run = identifier(cfg["run_id"])
    require(cfg["program_sha256"] == program_hash() and cfg["action"] == ACTION, "程序或动作不符")
    data = inputs(cfg, workspace)
    stage = "full" if set(data["skus"]) == data["docs"].keys() else "pilot"
    pipeline = fingerprint([cfg[k] for k in ("program_sha256", "field_plan_sha256",
                                             "field_manifest_sha256", "facets")] + [cfg.get("tracking"),
                                             cfg.get("comparison_rules"), cfg.get("board_in_refresh")])
    order = dict(action=ACTION, run_id=run, pipeline=pipeline, plan_sha256=checksum,
                 stage=stage, count=len(data["skus"]))
    pilot = approved(cfg, order, workspace, data)
    out, folder = plan.parent / "peers" / run, plan.parent / "orders" / run
    with isolated(folder), isolated(out):
        request = submit(agent, workspace, folder, run, "order", order, task=TASK)
        require(read(request) == order, "登记不符")
        chain_order._register(out, order)
        graph = peer_links.generate(data, None, 1)
        counts = peer_verify.verify(graph, data)
        target = out / "graph.json"
        if not target.exists():
            write_state(target, graph)
        require(read(target) == graph and program_hash() == cfg["program_sha256"], "竞品结果或程序变化")
        report = dict(order=order, scope=data["scope"], status="candidate", skus=data["skus"],
                      pilot=pilot, source=data["pin"], graph_sha256=digest(target), counts=counts, model_calls=0)
        if stage == "full" and "tracking" in data and not cfg.get("board_in_refresh"):
            from peer_bootstrap import from_order, initial, save
            source = from_order(data, graph, cfg.get("comparison_rules"))
            report["product_inputs"] = save(out / "product-inputs.json", source)
            report["product_board"] = save(out / "product-board.json", initial(source, data["scope"]))
        path = out / "manifest.json"
        if not path.exists():
            write_state(path, report)
        require(read(path) == report, "封存清单不符")
        ack = comparison_order.receipt(order, digest(path))
        submit(agent, workspace, folder, run, "ack", ack, task=TASK)
        print(ack, counts, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("checksum")
    cli.add_argument("--agent", type=Path, required=True)
    cli.add_argument("--workspace", type=Path, required=True)
    args = cli.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
