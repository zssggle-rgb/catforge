"""OpenClaw entry point for a read-only, separately sealed comparison overlay."""
import argparse
from itertools import islice
from pathlib import Path

import chain_inputs
import chain_order
import claim_order
import comparison_order
import reason_challenge as challenge
import reason_check as audit
import reason_comparison as builder
import reason_priority as priority
import role_evidence_order as upstream
from claim_induction import packed
from intake import identifier, read, require
from need_order import isolated
from run import digest, fingerprint
from sku_openclaw import submit

ACTION = "compare_whole_reasons"
TASK = "整机购买理由比较与独立反例查证"
CHECKS = ("anchors", "counterexamples", "ranks", "limits", "replay")
MAX_CALLS = 20


def program_hash():
    files = ("reason_order", "reason_comparison", "reason_challenge", "reason_check", "reason_priority")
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


def history(proof, data, workspace):
    """Reconstruct all v1 attempts, including rows rejected before votes.json."""
    if not proof:
        return set(), []
    path = Path(proof["path"])
    report = read(path, proof["sha256"])
    order = report["order"]
    require(order["stage"] == "full" and report["skus"] == data["skus"] and report["pilot"],
            "须使用已封存全量比较")
    pilot = read(Path(report["pilot"]["path"]), report["pilot"]["sha256"])
    require(pilot["decision"] == "pass", "原小样未通过")
    sample = Path(pilot["manifest"])
    first = read(sample, pilot["sha256"])
    require(first["order"]["stage"] == "pilot" and set(first["skus"]) < set(report["skus"]), "原小样不符")
    graph = read(path.parent / "graph.json", report["files"]["graph"])
    votes = read(path.parent / "votes.json", report["files"]["votes"])
    require(graph["schema"] == "reason-comparison-v1" and
            audit.verify(graph, data, report["skus"], votes) == report["counts"], "历史判读复验失败")
    index = builder.evidence(data)
    attempts = set()
    restored = []
    for file, meta, checksum, small in ((sample, first, pilot["sha256"], True),
                                         (path, report, proof["sha256"], False)):
        ticket = meta["order"]
        run = identifier(ticket["run_id"])
        plan = read(file.parents[2] / "plan.json", ticket["plan_sha256"])
        require(ticket["action"] == ACTION and ticket["pipeline"] == order["pipeline"]
                and plan["run_id"] == run and meta["source"] == data["pin"] and meta["status"] == "candidate"
                and read(workspace / (run + "-order.json")) == ticket
                and read(workspace / (run + "-ack.json")) == comparison_order.receipt(ticket, checksum),
                "基线版本或回执不符")
        products = {s: v for s, v in graph["products"].items() if (s in first["skus"]) == small}
        before = fingerprint(products)
        cases = list(challenge.candidates(data, products, index))
        require(before == fingerprint(products), "历史候选发生变化")
        order_keys = challenge.legacy_order(cases, small)
        limit = plan["batches"]
        jobs = list(islice(challenge.batches(products, index, order_keys, limit), limit))
        def replay(stage, instruction, payload):
            key = fingerprint([data["model"], stage, instruction + "\n" + packed(payload)])
            entry = read(file.parent / "calls" / (key + ".json"))
            require(entry["prompt"] == key and entry["stage"] == stage
                    and fingerprint(entry["answer"]) == entry["sha256"], "历史请求不符")
            return entry["answer"]
        attempts.update(k for batch in jobs for _, group in batch for k, _ in group)
        restored.extend(challenge.adjudicate(jobs, replay, legacy=True))
    expected = [[s, h, t, {k: x for k, x in v.items() if k not in ("reverse", "critique")}]
                for s, h, t, v in votes]
    require(sorted(restored) == sorted(expected), "旧引文或送判记录漂移")
    return attempts, votes


def build(data, skus, ask, limit, seed=None, accepted=None, baseline=None):
    index = builder.evidence(data)
    seed = seed or {}
    graph = builder.generate(data, set(skus) - seed.keys(), index)
    graph["schema"] = "reason-comparison-v2"
    products = graph["products"]
    cases = dict(challenge.candidates(data, products, index))
    challenge.crosscheck(products, index)
    for obj in products.values():
        obj["counterexamples"] = priority.risks(obj)
    attempted, previous = baseline or (set(), [])
    inherited = {k for k in attempted if k[0] in products}
    votes = [v for v in previous if v[0] in products]
    trace = priority.run(data, products, cases, index, ask, limit, inherited, votes)
    priority.attach(products, trace)
    products.update(seed)
    votes = sorted((accepted or []) + votes)
    counts = audit.verify(graph, data, skus, votes)
    require(counts.get("eligible", 0) <= counts.get("sent_gap", 0) or
            not any(any(r[2] in ("partial", "important", "joint", "outside", "retry") for r in wave)
                    for wave in trace["waves"]),
            "首查遗漏却占用后续预算")
    return graph, votes, counts


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    name = identifier(cfg["run_id"])
    require(cfg["action"] == ACTION and program_hash() == cfg["program_sha256"], "任务或代码版本不符")
    data = inputs(cfg, workspace)
    keys = sorted(cfg["skus"])
    require(len(keys) == len(set(keys)) and set(keys) <= data["docs"].keys()
            and len({data["nodes"][s]["brand"] for s in keys} - {"", None}) > 1, "重复、越界或未跨品牌")
    stage = "full" if keys == data["skus"] else "pilot"
    pipeline = fingerprint([program_hash(), data["pin"], cfg["plan_sha256"], cfg.get("baseline")])
    order = dict(action=ACTION, run_id=name, plan_sha256=checksum, pipeline=pipeline, stage=stage, count=len(keys))
    seed, accepted, spent = approved(cfg, order, workspace, data)
    baseline = history(cfg.get("baseline"), data, workspace)
    budget = cfg["max_calls"]
    jobs = cfg["batches"]
    require(type(budget) is int and type(jobs) is int and 0 <= budget <= MAX_CALLS - spent
            and 0 <= jobs <= (MAX_CALLS if seed else 4), "超预算")
    out, messages = plan.parent / "comparisons" / name, plan.parent / "orders" / name
    with isolated(messages), isolated(out):
        require(read(submit(agent, workspace, messages, name, "order", order, task=TASK)) == order, "登记失败")
        chain_order._register(out, order)
        ask = comparison_order.bounded(data["model"], out / "calls", budget, cfg.get("prior"))
        graph, votes, counts = build(data, keys, ask, jobs, seed, accepted, baseline)
        usage = claim_order.usage(out / "calls")
        calls = sum(n for k, n in usage["calls"].items() if not k.endswith("_reused"))
        require(program_hash() == cfg["program_sha256"] and calls <= budget, "预算或版本变化")
        files = {k: upstream.seal(out / (k + ".json"), v) for k, v in (("graph", graph), ("votes", votes))}
        report = dict(order=order, scope=data["scope"], source=data["pin"], skus=keys, status="candidate",
                      files=files, counts=counts, usage=usage, budget_used=spent + calls, pilot=cfg.get("pilot"),
                      baseline=cfg.get("baseline"))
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
