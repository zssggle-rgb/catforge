"""OpenClaw entry point for a read-only, separately sealed comparison overlay."""
import argparse
from pathlib import Path

import chain_inputs
import chain_order
import claim_order
import comparison_order
import reason_challenge as challenge
import reason_check as audit
import reason_comparison as builder
import role_evidence_order as upstream
from intake import identifier, read, require
from need_order import isolated
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "compare_whole_reasons"
TASK = "整机购买理由比较与独立反例查证"
CHECKS = ("anchors", "counterexamples", "ranks", "limits", "replay")
MAX_CALLS = 20


def program_hash():
    files = ("reason_order", "reason_comparison", "reason_challenge", "reason_check")
    return fingerprint([upstream.program_hash(), {k: digest(Path(__file__).with_name(k + ".py")) for k in files}])


def inputs(cfg, ws):
    path = Path(cfg["plan"])
    prior = read(path, cfg["plan_sha256"])
    name = identifier(prior["run_id"])
    folder = path.parent / "grounding" / name
    pin = cfg["manifest_sha256"]
    report = read(folder / "manifest.json", pin)
    order = report["order"]
    require(prior["program_sha256"] == upstream.program_hash() and prior["action"] == upstream.ACTION
            and order["action"] == upstream.ACTION and order["stage"] == "full" and order["run_id"] == name
            and order["plan_sha256"] == cfg["plan_sha256"] and report["status"] == "candidate"
            and read(ws / (name + "-order.json")) == order
            and read(ws / (name + "-ack.json")) == comparison_order.receipt(order, pin), "上游未核收")
    data = upstream.inputs(prior, ws)
    parts = {k: read(folder / (k + ".json"), report["files"][k]) for k in ("graph", "measures", "votes", "benefits")}
    data.update(graph=parts["graph"], measures=parts["measures"])
    require(sorted(data["docs"]) == report["skus"] == data["skus"] and report["source"] == data["source"]
            and data["scope"] == report["scope"] and report["counts"] == upstream.audit.verify(
                data["graph"], data, parts["votes"], parts["benefits"]), "上游缺失或证据复验失败")
    peer = read(Path(prior["peer_plan"]), prior["peer_plan_sha256"])
    field = read(Path(peer["field_plan"]), peer["field_plan_sha256"])
    original = read(Path(field["evidence_plan"]), field["evidence_plan_sha256"])
    plan = Path(original["baseline"])
    base = read(plan, original["baseline_sha256"])
    market = read(plan.parent / "chain" / identifier(base["run_id"]) / "markets.json", data["source"]["markets"])
    require(market["scope"] == data["scope"], "市场范围错位")
    _, rows = chain_inputs.metrics(base, data["scope"], {s: v["identity"] for s, v in data["docs"].items()})
    data.update(members=market["members"], cells=builder.calendar(rows, market["periods"], data["docs"]),
                pin=dict(manifest=pin, graph=report["files"]["graph"], metrics=base["metrics_sha256"],
                         markets=data["source"]["markets"], periods=market["periods"]["recent"],
                         channels=market["periods"]["channels"]))
    return data


def approved(cfg, order, workspace, data):
    proof = cfg.get("pilot")
    if order["stage"] == "pilot":
        require(not proof, "小样不可使用验收单")
        return {}, [], 0
    require(proof, "全量必须先独立通过小样")
    review = read(Path(proof["path"]), proof["sha256"])
    require(review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in CHECKS), "小样未验收")
    path = Path(review["manifest"])
    report = read(path, review["sha256"])
    first, keys = report["order"], report["skus"]
    run = identifier(first["run_id"])
    require(first["action"] == ACTION and first["stage"] == "pilot" and first["pipeline"] == order["pipeline"]
            and first["count"] == len(set(keys)) == len(keys) and set(keys) < set(cfg["skus"])
            and len({data["nodes"][s]["brand"] for s in keys} - {"", None}) > 1
            and report["status"] == "candidate" and report["source"] == data["pin"]
            and read(workspace / (run + "-order.json")) == first
            and read(workspace / (run + "-ack.json")) == comparison_order.receipt(first, review["sha256"]),
            "小样范围、回执或程序版本不符")
    sample = read(path.parent / "graph.json", report["files"]["graph"])
    votes = read(path.parent / "votes.json", report["files"]["votes"])
    require(votes and audit.verify(sample, data, keys, votes) == report["counts"], "小样独立复查失败")
    return sample["products"], votes, report["budget_used"]


def build(data, skus, ask, limit, seed=None, accepted=None):
    index = builder.evidence(data)
    graph = builder.generate(data, skus, index)
    products = graph["products"]
    cases = list(challenge.candidates(data, products, index))
    fresh = [x for x in cases if x[0][0] not in (seed or {})]
    fresh_votes = challenge.adjudicate(products, index, fresh, ask, not seed, limit)
    challenge.independent(data, fresh_votes, index, ask)
    votes = sorted((accepted or []) + fresh_votes)
    challenge.apply(products, data["graph"], votes, index)
    require(all(products[s] == obj for s, obj in (seed or {}).items()), "小样结果漂移")
    return graph, votes, audit.verify(graph, data, skus, votes)


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    name = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and program_hash() == cfg["program_sha256"], "任务或代码版本不符")
    data = inputs(cfg, workspace)
    keys = sorted(cfg["skus"])
    require(len(keys) == len(set(keys)) and set(keys) <= data["docs"].keys()
            and len({data["nodes"][s]["brand"] for s in keys} - {"", None}) > 1, "重复、越界或未跨品牌")
    stage = "full" if keys == data["skus"] else "pilot"
    pipeline = fingerprint([program_hash(), data["pin"], cfg["plan_sha256"]])
    order = dict(action=ACTION, run_id=name, plan_sha256=checksum, pipeline=pipeline, stage=stage, count=len(keys))
    seed, accepted, spent = approved(cfg, order, workspace, data)
    budget = cfg["max_calls"]
    jobs = cfg["batches"]
    require(type(budget) is int and type(jobs) is int and 0 <= budget <= MAX_CALLS - spent
            and 0 <= jobs <= (MAX_CALLS if seed else 4), "超预算")
    out, messages = plan.parent / "comparisons" / name, plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        require(read(submit(agent, workspace, messages, name, "order", order, task=TASK)) == order, "登记失败")
        chain_order._register(out, order)
        ask = comparison_order.bounded(data["model"], out / "calls", budget, cfg.get("prior"))
        graph, votes, counts = build(data, keys, ask, jobs, seed, accepted)
        usage = claim_order.usage(out / "calls")
        calls = sum(n for k, n in usage["calls"].items() if not k.endswith("_reused"))
        require(program_hash() == cfg["program_sha256"] and calls <= budget, "预算或版本变化")
        files = {k: upstream.seal(out / (k + ".json"), v) for k, v in (("graph", graph), ("votes", votes))}
        report = dict(order=order, scope=data["scope"], source=data["pin"], skus=keys, status="candidate",
                      files=files, counts=counts, usage=usage, budget_used=spent + calls, pilot=cfg.get("pilot"))
        ack = comparison_order.receipt(order, upstream.seal(out / "manifest.json", report))
        submit(agent, workspace, messages, name, "ack", ack, task=TASK)
        require(read(workspace / (name + "-ack.json")) == ack, "核收失败")
        print(ack, counts, usage, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
