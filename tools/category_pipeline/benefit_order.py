"""OpenClaw pilot/full review of sealed historical comparisons. Never invoke a builder."""
import argparse
from pathlib import Path

import benefit_guard
import chain_order
import change_inputs
import change_order as upstream
from claim_induction import packed
from comparison_order import bounded, receipt
from intake import identifier, read, require
from need_order import isolated
from role_evidence_order import seal
from role_facts_order import _registered
from run import digest, fingerprint
from sku_openclaw import submit
from tools.graph_refresh import reason_delta as builder, reason_check as audit

ACTION = "review_benefit_changes"
TASK = "两期购买理由确认（只读复核）"
CHECKS = ("origins", "omissions", "boundaries", "counterexamples", "replay")


def program_hash():
    return fingerprint([upstream.program_hash(), digest(Path(__file__)), digest(Path(benefit_guard.__file__)),
                        digest(Path(builder.__file__)), digest(Path(audit.__file__))])


def _proof(ref, checks):
    proof = read(Path(ref["path"]), ref["sha256"])
    require(proof["decision"] == "pass" and proof["reviewer"]
            and all(proof["checks"].get(k) is True for k in checks), "缺少独立验收")
    return Path(proof["manifest"]), proof["sha256"]


def inputs(cfg, workspace):
    path, sha = _proof(cfg["upstream"], upstream.CHECKS)
    old = read(path, sha)
    require(old["order"]["stage"] == "full", "需要已核收的全量变化清单")
    previous = upstream.readback(path, sha, workspace)
    source = read(path.parents[2] / "plan.json", old["order"]["plan_sha256"])
    scope, contexts, _ = change_inputs.load(source, workspace)
    require(scope == previous["scope"], "来源范围变化")
    return contexts, previous, benefit_guard.profiles(source)


def _order(cfg, sha, contexts):
    selected = set(cfg["skus"])
    full = selected == contexts.keys()
    require(selected <= contexts.keys() and len(selected) == len(cfg["skus"])
            and len({contexts[s].raw.identity["brand_name"] for s in selected}) > 1
            and full == bool(cfg.get("pilot")), "范围重复、越界、未跨品牌或缺少小样")
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash()
            and 0 < cfg["workers"] <= 8 and 0 <= cfg["budget"] <= sum(len(c.pairs) for c in contexts.values()),
            "程序或预算错误")
    pins = ("commit", "upstream", "program_sha256", "model", "rules", "budget")
    return dict(run_id=identifier(cfg["run_id"]), stage="full" if full else "pilot",
                action=ACTION, plan_sha256=sha, count=len(selected),
                pipeline=fingerprint({k: cfg[k] for k in pins}))


def _pilot(cfg, order, workspace, data):
    if not cfg.get("pilot"):
        return {}, 0
    path, sha = _proof(cfg["pilot"], CHECKS)
    first = read(path, sha)
    require(first["order"]["stage"] == "pilot" and first["order"]["pipeline"] == order["pipeline"]
            and set(first["skus"]) < set(cfg["skus"]), "小样口径或版本不符")
    return readback(path, sha, workspace, data), first["spent"]


def _plan(contexts, previous, rules, pilot, ask, workers):
    rows = dict(pilot.get("historical", {}))
    pairs = {p.key(): p for c in contexts.values() for p in c.pairs if p.lane == "history"}
    pending = {k: p for k, p in pairs.items() if k not in rows}
    rows.update(builder.analyze(pending, previous["comparisons"], ask, workers))
    follow = {k: builder.followup(p, rows[k], contexts[p.sku].raw.documents) for k, p in pairs.items()}
    current = {}
    for sku, ctx in contexts.items():
        docs = ctx.raw.documents
        old = previous["products"][sku]
        leads = builder.measurements(docs[-1], ctx.raw.attributes, rules) if docs else []
        current[sku] = dict(status=old["status"], source=old["source"], limits=old["limits"], holds=old["holds"],
                            as_of=docs[-1].reference() if docs else None, measurement_leads=leads)
    result = dict(scope=previous["scope"], mode="review_only", historical=rows, followup=follow, current=current)
    for k in ("historical", "current", "followup"):
        require(all(result[k].get(key) == v for key, v in pilot.get(k, {}).items()), "小样漂移")
    return result


def _replay(cfg, out, contexts, previous, pilot, result):
    seen = set()

    def lookup(stage, prompt, data):
        key = fingerprint([cfg["model"], stage, prompt + "\n" + packed(data)])
        name = key + ".json"
        path = out / "calls" / name
        if not path.exists():
            return {}
        item = read(path)
        require(item["stage"] == stage and item["prompt"] == key and
                item["sha256"] == fingerprint(item["answer"]), "答复与请求不符")
        seen.add(name)
        return item["answer"]

    reverse = dict(reversed(list(contexts.items())))
    require(_plan(reverse, previous, cfg["rules"], pilot, lookup, 1) == result, "倒序回放不一致")
    files = upstream._calls(out)
    require(seen == {name for name in files if not name.startswith("attempt-")}, "孤立答复")
    return audit.verify(contexts, previous, cfg["rules"], result), files


def _check_graph(out, contexts, nodes, result, report):
    guarded = read(out / "crosscheck.json", report["crosscheck"])
    history = result["historical"]
    benefit_guard.verify(contexts, nodes, history, guarded)
    require(benefit_guard.reconcile(contexts, nodes, history) == guarded, "复核线索不符")


def _cache(cfg, workspace):
    ref = cfg.get("answers")
    if not ref:
        return {}, 0
    path = Path(ref["path"])
    before = read(path, ref["sha256"])
    _registered(workspace, before["order"], ref["sha256"])
    source = read(path.parents[2] / "plan.json", before["order"]["plan_sha256"])
    require(before["order"]["action"] == ACTION and before["order"]["stage"] == "pilot"
            and not cfg.get("pilot") and before["calls"] == upstream._calls(path.parent)
            and all(source[k] == cfg[k] for k in ("upstream", "model", "skus")), "历史答复版本或范围错误")
    return {Path(name).stem: dict(path=str(path.parent / "calls" / name), sha256=d)
            for name, d in before["calls"].items() if not name.startswith("attempt-")}, before["spent"]


def _spent(out, files, cache, spent):
    for name in files:
        item = read(out / "calls" / name)
        if item.get("reused"):
            ref = cache[Path(name).stem]
            require(item == dict(read(Path(ref["path"]), ref["sha256"]), reused=True, usage={}), "答复不符")
        else:
            spent += 1
    return spent


def readback(path, sha, workspace, data=None):
    report = read(path, sha)
    order = report["order"]
    _registered(workspace, order, sha)
    cfg = read(path.parents[2] / "plan.json", order["plan_sha256"])
    data = data or inputs(cfg, workspace)
    all_contexts, previous, nodes = data
    require(_order(cfg, order["plan_sha256"], all_contexts) == order and cfg["commit"] == report["commit"]
            and report["status"] == "candidate" and sorted(cfg["skus"]) == report["skus"], "登记不符")
    pilot, spent = _pilot(cfg, order, workspace, data)
    result = read(path.parent / "review.json", report["sha256"])
    counts, files = _replay(cfg, path.parent, {s: all_contexts[s] for s in cfg["skus"]}, previous, pilot, result)
    _check_graph(path.parent, {s: all_contexts[s] for s in cfg["skus"]}, nodes, result, report)
    cache, prior = _cache(cfg, workspace)
    require(report["counts"] == counts and report["calls"] == files
            and _spent(path.parent, files, cache, prior + spent) == report["spent"] <= cfg["budget"], "复核或预算不符")
    return result


def execute(path, checksum, agent, workspace):
    cfg = read(path, checksum)
    all_contexts, previous, nodes = inputs(cfg, workspace)
    order = _order(cfg, checksum, all_contexts)
    pilot, spent = _pilot(cfg, order, workspace, (all_contexts, previous, nodes))
    cache, prior = _cache(cfg, workspace)
    spent += prior
    contexts = {s: all_contexts[s] for s in sorted(cfg["skus"])}
    run = order["run_id"]
    out, messages = path.parent / "reviews" / run, path.parent / "orders" / run
    with isolated(messages), isolated(out):
        require(read(submit(agent, workspace, messages, run, "order", order, task=TASK)) == order, "登记变动")
        chain_order._register(out, order)
        ask = bounded(cfg["model"], out / "calls", cfg["budget"] - spent, cache)
        result = _plan(contexts, previous, cfg["rules"], pilot, ask, cfg["workers"])
        counts, calls = _replay(cfg, out, contexts, previous, pilot, result)
        spent = _spent(out, calls, cache, spent)
        require(digest(path) == checksum and _order(cfg, checksum, all_contexts) == order
                and spent <= cfg["budget"], "程序、范围或预算变化")
        guarded = benefit_guard.reconcile(contexts, nodes, result["historical"])
        report = dict(order=order, commit=cfg["commit"], status="candidate", skus=sorted(contexts),
                      counts=counts, calls=calls, spent=spent, crosscheck=seal(out / "crosscheck.json", guarded),
                      sha256=seal(out / "review.json", result))
        _check_graph(out, contexts, nodes, result, report)
        sha = seal(out / "manifest.json", report)
        submit(agent, workspace, messages, run, "ack", receipt(order, sha), task=TASK)
        _registered(workspace, order, sha)
        print(run, sha, counts, report["spent"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
