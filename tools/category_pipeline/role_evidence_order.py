"""OpenClaw registration, pinned inputs, pilot approval, independent audit and receipt."""
import argparse
from pathlib import Path

import chain_order
import chain_inputs
import claim_order
import comparison_order
import peer_order
import peer_verify
import role_evidence as builder
import role_evidence_check as audit
import value_facets
from intake import identifier, read, require
from need_order import isolated
from run import digest, fingerprint, write_state
from sku_openclaw import submit

ACTION = "ground_driver_evidence"
TASK = "品类价值因素证据关联与独立复验"
CHECKS = ("anchors", "counterexamples", "unknown", "conflicts", "reverse", "replay")


def program_hash():
    modules = ("role_evidence", "role_evidence_check", "role_evidence_order", "value_facets", "value_facets_check")
    return fingerprint([peer_order.program_hash(), {
        name: digest(Path(__file__).with_name(name + ".py")) for name in modules}])


def inputs(cfg, workspace):
    path = Path(cfg["peer_plan"])
    prior = read(path, cfg["peer_plan_sha256"])
    run = identifier(prior["run_id"])
    root = path.parent / "peers" / run
    pin = cfg["peer_manifest_sha256"]
    report = read(root / "manifest.json", pin)
    order = report["order"]
    require(prior["program_sha256"] == peer_order.program_hash() and prior["action"] == peer_order.ACTION
            and order["action"] == prior["action"] and order["run_id"] == run and order["stage"] == "full"
            and order["plan_sha256"] == cfg["peer_plan_sha256"] and report["status"] == "candidate"
            and read(workspace / (run + "-order.json")) == order
            and read(workspace / (run + "-ack.json")) == comparison_order.receipt(order, pin), "竞品来源未核收")
    source = peer_order.inputs(prior, workspace)
    peers = read(root / "graph.json", report["graph_sha256"])
    require("tracking" in peers and source["pin"] == report["source"] and report["scope"] == source["scope"]
            and sorted(source["docs"]) == report["skus"] == source["skus"]
            and peer_verify.verify(peers, source) == report["counts"], "竞品或上游独立复查失败")
    field = read(Path(prior["field_plan"]), prior["field_plan_sha256"])
    origin = read(Path(field["evidence_plan"]), field["evidence_plan_sha256"])
    path = Path(origin["baseline"])
    base = read(path, origin["baseline_sha256"])
    folder = path.parent / "chain" / identifier(base["run_id"])
    manifest = read(folder / "manifest.json", origin["manifest_sha256"])
    values = read(folder / "values.json", manifest["files"]["values"])
    keys = sorted(cfg["skus"])
    require(len(keys) == len(set(keys)) and set(keys) <= source["docs"].keys()
            and len({source["docs"][s]["identity"]["brand"] for s in keys} - {None, ""}) > 1,
            "机型重复、越界或未跨品牌")
    data = dict(skus=keys, scope=source["scope"], docs=source["docs"], nodes=peers["nodes"],
                main=peers["tracking"]["main"], drivers=values["drivers"], model=base["model"],
                topics=source["purposes"]["topics"], comparison=source["comparison"], purposes=source["purposes"],
                market=source["config"]["market"], source=dict(peers=pin, purposes=source["pin"],
                values=manifest["files"]["values"], markets=manifest["files"]["markets"],
                comparison=field["evidence_manifest_sha256"]))
    if cfg.get("reference"):
        ref = cfg["reference"]
        previous = Path(ref["manifest"])
        result = read(previous, ref["sha256"])
        stamp = result["order"]
        name = identifier(stamp["run_id"])
        require(stamp["action"] == ACTION and stamp["stage"] == "full" and result["status"] == "candidate"
                and result["source"] == data["source"] and result["scope"] == data["scope"]
                and result["skus"] == sorted(data["docs"]) and stamp["count"] == len(data["docs"])
                and read(workspace / (name + "-order.json")) == stamp
                and read(workspace / (name + "-ack.json")) == comparison_order.receipt(stamp, ref["sha256"]),
                "上版证据范围、输入或核收不符")
        stored = {k: read(previous.parent / (k + ".json"), result["files"][k])
                  for k in ("votes", "graph", "measures")}
        old = dict(data, skus=result["skus"], measures=stored["measures"])
        require(audit.verify(stored["graph"], old, stored["votes"]) == result["counts"], "上版证据复验不符")
        _, scope, root, receipt = chain_inputs.sources(base)
        needs = read(root / "graph.json", receipt["graph_sha256"])
        require(scope == data["scope"] == values["plan"]["scope"], "选择标准跨批次")
        data["local"] = value_facets.local_benefits(values, needs, data["docs"], keys)
        data["source"] = dict(data["source"], reference=ref["sha256"], needs=receipt["graph_sha256"])
        data["reference"] = stored
    return data


def approved(cfg, order, workspace, data):
    proof = cfg.get("pilot")
    if order["stage"] == "pilot":
        require(not proof, "小样不能引用验收单")
        return None, None
    require(proof, "全量须先验收小样")
    review = read(Path(proof["path"]), proof["sha256"])
    require(review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in CHECKS), "小样未通过")
    path = Path(review["manifest"])
    report = read(path, review["sha256"])
    old = report["order"]
    keys = report["skus"]
    run = identifier(old["run_id"])
    require(old["stage"] == "pilot" and old["action"] == ACTION and report["status"] == "candidate"
            and old["pipeline"] == order["pipeline"] and old["count"] == len(set(keys)) == len(keys)
            and set(keys) < set(data["skus"]) and report["source"] == data["source"]
            and len({data["docs"][s]["identity"]["brand"] for s in keys} - {None, ""}) > 1
            and read(workspace / (run + "-order.json")) == old
            and read(workspace / (run + "-ack.json")) == comparison_order.receipt(old, review["sha256"]),
            "小样批次、程序或范围不符")
    votes = read(path.parent / "votes.json", report["files"]["votes"])
    sample = read(path.parent / "graph.json", report["files"]["graph"])
    measures = read(path.parent / "measures.json", report["files"]["measures"])
    decisions = None
    if "reference" in data:
        decisions = read(path.parent / "benefits.json", report["files"]["benefits"])
        data["seed"] = decisions
        data["spent"] = sum(n for k, n in report["usage"]["calls"].items() if not k.endswith("_reused"))
        require(votes == data["reference"]["votes"], "小样目录意见变化")
    require(audit.verify(sample, dict(data, skus=keys, measures=measures), votes, decisions) == report["counts"],
            "小样独立核查异常")
    return votes, sample


def seal(path, value):
    if not path.exists():
        write_state(path, value)
    require(read(path) == value, "封存内容变化")
    return digest(path)


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    run = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "动作或程序不符")
    data = inputs(cfg, workspace)
    stage = "full" if len(data["docs"]) == len(data["skus"]) else "pilot"
    pipeline = fingerprint([cfg["program_sha256"], cfg["peer_plan_sha256"], data["source"]])
    order = dict(action=ACTION, run_id=run, pipeline=pipeline, plan_sha256=checksum,
                 stage=stage, count=len(data["skus"]))
    votes, sample = approved(cfg, order, workspace, data)
    out = plan.parent / "grounding" / run
    folder = plan.parent / "orders" / run
    with isolated(folder), isolated(out):
        request = submit(agent, workspace, folder, run, "order", order, task=TASK)
        require(read(request) == order, "登记不符")
        chain_order._register(out, order)
        reference = data.get("reference")
        pages = (len(data["drivers"]) + builder.PAGE_SIZE - 1) // builder.PAGE_SIZE
        ceiling = 6 if reference or sample else len(builder.VIEWS) * (pages + 1)
        limit = cfg.get("max_calls", ceiling)
        require(type(limit) is int and 0 <= limit <= ceiling, "预算超限")
        budget = limit - data.get("spent", 0) if reference else (min(2, limit) if sample else limit)
        require(budget >= 0, "无剩余复核预算")
        ask = comparison_order.bounded(data["model"], out / "calls", budget, cfg.get("prior"))
        if reference:
            votes = reference["votes"]
        elif votes is None:
            votes = builder.propose(data, ask)
        files = dict(votes=seal(out / "votes.json", votes))
        if reference:
            keys = set(data["skus"])
            data["measures"] = {k: v for k, v in reference["measures"].items() if k.partition("/")[0] in keys}
        else:
            data["measures"] = builder.review_measures(data, ask, sample["measures"] if sample else {})
        files["measures"] = seal(out / "measures.json", data["measures"])
        graph = builder.generate(data, votes)
        decisions = None
        if reference:
            require(all(item == reference["graph"]["products"][s] for s, item in graph["products"].items()),
                    "复用改变旧证据")
            decisions = value_facets.review(data, graph, ask, data.get("seed"))
            files["benefits"] = seal(out / "benefits.json", decisions)
            builder.project_benefits(graph, data, decisions)
            if sample:
                view, trial = graph["benefits"], sample["benefits"]
                require(all(view["products"][s] == v for s, v in trial["products"].items())
                        and all(view["pairs"][s][k] == links for s, targets in trial["pairs"].items()
                                for k, links in targets.items()), "全量改变小样分项依据")
        counts = audit.verify(graph, data, votes, decisions)
        if sample:
            require(all(graph["products"][k] == item for k, item in sample["products"].items())
                    and all(graph["pairs"][s][k] == row for s, peers in sample["pairs"].items()
                            for k, row in peers.items()), "全量改变了验收过的依据")
        files["graph"] = seal(out / "graph.json", graph)
        usage = claim_order.usage(out / "calls")
        require(program_hash() == cfg["program_sha256"] and (reference or not sample or all(
            k.startswith("compare_readback") for k in usage["calls"])), "程序或预算变化")
        report = dict(order=order, scope=data["scope"], status="candidate", skus=data["skus"],
                      pilot=cfg.get("pilot"), source=data["source"], files=files, counts=counts, usage=usage)
        ack = comparison_order.receipt(order, seal(out / "manifest.json", report))
        submit(agent, workspace, folder, run, "ack", ack, task=TASK)
        require(read(workspace / (run + "-ack.json")) == ack, "核收不符")
        print(ack, counts, usage, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("checksum")
    cli.add_argument("--agent", type=Path, required=True)
    cli.add_argument("--workspace", type=Path, required=True)
    args = cli.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
