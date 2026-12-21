"""OpenClaw order for a dry material-change plan. No builder, publication or checkpoint writes."""
import argparse
from pathlib import Path

import chain_order
import change_inputs
import snapshot_order
from comparison_order import bounded, receipt
from intake import identifier, read, require
from need_order import isolated
from role_evidence_order import seal
from role_facts_order import _registered
from run import digest, fingerprint
from sku_openclaw import submit
from tools.graph_refresh import change_check, change_plan

ACTION = "audit_material_changes"
TASK = "原始资料变化和影响范围核对（仅生成清单）"
CHECKS = ("sources", "history", "limits", "counterexamples", "replay")


def program_hash():
    root = Path(__file__).resolve().parent
    paths = [root / "change_order.py", root / "change_inputs.py", root / "comparison_order.py",
             root.parent / "sku_profiles/model_api.py"]
    paths += [root.parent / "graph_refresh" / (k + ".py")
              for k in ("sources", "candidates", "material_changes", "change_plan", "change_check", "counterevidence")]
    return fingerprint([snapshot_order.program_hash(), {p.name: digest(p) for p in paths}])


def _order(cfg, checksum):
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash()
            and 0 < cfg["workers"] <= 8 and 0 <= cfg["limit"] <= len(cfg["skus"]) * 2, "程序或预算错误")
    pipeline = fingerprint([cfg[k] for k in ("program_sha256", "commit", "accepted", "raw", "model")])
    return dict(action=ACTION, plan_sha256=checksum, stage="full" if cfg.get("pilot") else "pilot",
                run_id=identifier(cfg["run_id"]), count=len(cfg["skus"]), pipeline=pipeline)


def _pilot(cfg, order, workspace):
    ref = cfg.get("pilot")
    if not ref:
        return {}
    proof = read(Path(ref["path"]), ref["sha256"])
    require(proof["decision"] == "pass" and proof["reviewer"]
            and all(proof["checks"].get(k) is True for k in CHECKS), "小样独立验收不完整")
    path = Path(proof["manifest"])
    prior = read(path, proof["sha256"])
    require(prior["order"]["stage"] == "pilot" and prior["order"]["pipeline"] == order["pipeline"]
            and set(prior["skus"]) < set(cfg["skus"]), "小样版本、数据或范围不符")
    return readback(path, proof["sha256"], workspace)


def _audit(result, contexts, groups, pilot):
    counts = change_check.verify(contexts, groups, result)
    if pilot:
        for section in ("products", "comparisons"):
            require(all(result[section].get(k) == v for k, v in pilot[section].items()), "小样结果漂移")
    return counts


def _calls(out):
    entries = sorted((out / "calls").glob("*.json"))
    return {p.name: digest(p) for p in entries}


def _cache(cfg, workspace):
    # A prior experiment can supply exact, digest-pinned provider answers only.
    # It cannot supply a decision or satisfy the pilot approval gate.
    if not cfg.get("answers"):
        return {}
    ref = cfg["answers"]
    path = Path(ref["path"])
    old = read(path, ref["sha256"])
    _registered(workspace, old["order"], ref["sha256"])
    before = read(path.parents[2] / "plan.json", old["order"]["plan_sha256"])
    require(old["order"]["action"] == ACTION and old["calls"] == _calls(path.parent) and
            all(before[k] == cfg[k] for k in ("raw", "accepted", "model")), "历史调用来源不符")
    return {Path(name).stem: dict(path=str(path.parent / "calls" / name), sha256=sha)
            for name, sha in old["calls"].items() if not name.startswith("attempt-")}


def _replay(out, cfg, contexts, groups, pilot, result):
    """No network fallback. Check that every accepted note came from its exact request."""
    from claim_induction import packed

    def lookup(stage, instruction, data):
        key = fingerprint([cfg["model"], stage, instruction + "\n" + packed(data)])
        path = out / "calls" / (key + ".json")
        if not path.exists():
            return {}
        cache = read(path)
        require(cache["stage"] == stage and cache["prompt"] == key
                and cache["sha256"] == fingerprint(cache["answer"]), "模型答复与输入不符")
        return cache["answer"]

    pairs = [p for ctx in contexts.values() for p in ctx.pairs]
    actual = change_plan.analyze(pairs[::-1], groups, lookup, 1, pilot.get("comparisons"))
    require(actual == result["comparisons"], "倒序回放与原始来源、模型回执不一致")


def readback(path, sha, workspace):
    report = read(path, sha)
    order = report["order"]
    _registered(workspace, order, sha)
    cfg = read(path.parents[2] / "plan.json", order["plan_sha256"])
    require(_order(cfg, order["plan_sha256"]) == order and report["commit"] == cfg["commit"]
            and report["skus"] == sorted(cfg["skus"]) and report["status"] == "candidate"
            and report["calls"] == _calls(path.parent) and len(report["calls"]) <= cfg["limit"],
            "版本、名单、调用账单或状态不符")
    scope, contexts, groups = change_inputs.load(cfg, workspace)
    result = read(path.parent / "changes.json", report["sha256"])
    pilot = _pilot(cfg, order, workspace)
    _replay(path.parent, cfg, contexts, groups, pilot, result)
    require(scope == result["scope"] and _audit(result, contexts, groups, pilot)
            == report["counts"], "清单读回不符")
    return result


def execute(path, checksum, agent, workspace):
    cfg = read(path, checksum)
    order = _order(cfg, checksum)
    scope, contexts, groups = change_inputs.load(cfg, workspace)
    require(len({c.raw.identity["brand_name"] for c in contexts.values()}) >= 2, "需要跨品牌样本")
    pilot = _pilot(cfg, order, workspace)
    run = order["run_id"]
    out, messages = path.parent / "audits" / run, path.parent / "orders" / run
    with isolated(messages), isolated(out):
        request = submit(agent, workspace, messages, run, "order", order, task=TASK)
        require(read(request) == order, "登记变动")
        chain_order._register(out, order)
        pairs = [pair for ctx in contexts.values() for pair in ctx.pairs]
        ask = bounded(cfg["model"], out / "calls", cfg["limit"], _cache(cfg, workspace))
        results = change_plan.analyze(pairs, groups, ask, cfg["workers"], pilot.get("comparisons"))
        products = {s: change_inputs.entry(c, results) for s, c in contexts.items()}
        plan = dict(scope=scope, mode="plan_only", products=products, comparisons=results)
        counts = _audit(plan, contexts, groups, pilot)
        _replay(out, cfg, contexts, groups, pilot, plan)
        require(digest(path) == checksum and _order(cfg, checksum) == order
                and all(digest(Path(cfg[k]["path"])) == cfg[k]["sha256"] for k in ("accepted", "raw")),
                "输入或程序版本变化")
        calls = _calls(out)
        require(len(calls) <= cfg["limit"], "调用记录预算超出")
        report = dict(order=order, commit=cfg["commit"], status="candidate", skus=sorted(contexts),
                      counts=counts, calls=calls, sha256=seal(out / "changes.json", plan))
        sha = seal(out / "manifest.json", report)
        submit(agent, workspace, messages, run, "ack", receipt(order, sha), task=TASK)
        _registered(workspace, order, sha)
        print(run, sha, counts, len(calls), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
