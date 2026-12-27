"""Isolated purchase-purpose graph over an acknowledged evidence snapshot."""
import argparse
from pathlib import Path

import chain_order
import claim_order
import comparison_order
import evidence_scope
import field_audit
import field_config
import field_links
import field_markets
import field_verify
from intake import identifier, read, require
from need_order import isolated
from run import digest, fingerprint, write_state
from sku_openclaw import submit

ACTION = "compare_purchase_purposes"
TASK = "品类购买目的战场归纳与独立检查"
CHECKS = ("coverage", "counterexamples", "overlap", "evidence", "review")


def program_hash():
    modules = ("field_order", "field_markets", "field_purposes", "field_audit", "field_config",
               "evidence_scope", "check_evidence_scope", "role_evidence", "role_evidence_check", "purpose_use")
    return fingerprint([comparison_order.program_hash(), {
        k: digest(Path(__file__).with_name(k + ".py")) for k in modules}])


def inputs(cfg, workspace):
    base = Path(cfg["evidence_plan"])
    prior = read(base, cfg["evidence_plan_sha256"])
    run = identifier(prior["run_id"])
    root = base.parent / "comparison" / run
    pin = cfg["evidence_manifest_sha256"]
    rp = read(root / "manifest.json", pin)
    order = rp["order"]
    require(order["action"] == comparison_order.ACTION and order["stage"] == "full"
            and order["plan_sha256"] == cfg["evidence_plan_sha256"] and order["run_id"] == run
            and rp["status"] == "candidate" and read(workspace / (run + "-ack.json")) ==
            comparison_order.receipt(order, pin), "价值证据批次未核收")
    comp = read(root / "graph.json", rp["graph_sha256"])
    docs, _, values, model = comparison_order.inputs(dict(prior, skus=cfg["skus"]), workspace)
    require(sorted(comp["products"]) == sorted(prior["skus"]) == rp["skus"] == sorted(values["sources"]),
            "证据与单款全集不符")
    path = Path(prior["baseline"])
    source = read(path, prior["baseline_sha256"])
    chain = path.parent / "chain" / identifier(source["run_id"])
    manifest = read(chain / "manifest.json", prior["manifest_sha256"])
    markets = read(chain / "markets.json", manifest["files"]["markets"])
    dictionary = read(Path(source["facts"]).parents[1] / "field-dictionary.json",
                      values["scope"]["dictionary_sha256"])
    return dict(scope=values["scope"], values=values, markets=markets, pin=pin, model=model,
                use_fields=dictionary["fields"],
                category_vocabulary=field_config.vocabulary(values["scope"]["category_code"], comp["products"]),
                **evidence_inputs(docs, comp, source["config"]["market"]))


def evidence_inputs(docs, comp, market):
    """Use the same signed inputs for a new run and for offline replay."""
    from role_evidence import conflicts
    scoped, comparisons = {}, {}
    for s, doc in docs.items():
        issues = conflicts(doc, comp["products"][s]["parameters"], market)
        scope = evidence_scope.resolve(doc, issues)
        scoped[s] = evidence_scope.project(doc, scope)
        comparisons[s] = evidence_scope.comparison_view(comp["products"][s], scope)
    return dict(docs=scoped, originals=docs, market=market,
                comparison=dict(comp, products=comparisons), registered=comp)


def approved(cfg, order, workspace):
    proof = cfg.get("pilot")
    if order["stage"] == "pilot":
        require(not proof, "小样不可引用验收单")
        return None, 0
    require(proof, "全量必须先验收小样")
    review = read(Path(proof["path"]), proof["sha256"])
    require(review["decision"] == "pass" and review["reviewer"]
            and all(review["checks"].get(k) is True for k in CHECKS), "小样未通过")
    path = Path(review["manifest"])
    rp = read(path, review["sha256"])
    pilot = rp["order"]
    require(pilot["action"] == ACTION and pilot["stage"] == "pilot" and rp["status"] == "candidate"
            and pilot["pipeline"] == order["pipeline"] and len(set(rp["brands"])) > 1
            and len(set(rp["skus"])) == pilot["count"] and set(rp["skus"]) < set(cfg["skus"]),
            "小样范围、数据或程序版本不符")
    require(read(workspace / (identifier(pilot["run_id"]) + "-ack.json")) ==
            comparison_order.receipt(pilot, review["sha256"]), "小样未核收")
    files = {k: read(path.parent / (k + ".json"), rp["files"][k]) for k in ("audit", "graph", "review")}
    require(files["review"] and files["graph"]["source"] == cfg["evidence_manifest_sha256"],
            "缺独立复核或来源不符")
    return files, sum(v for k, v in rp["usage"]["calls"].items() if not k.endswith("_reused"))


def budget_ceiling(count):
    return 20 + (count + 19) // 20


def allowance(budget, selected, population, used):
    # The signed total is shared by pilot and full. The pilot itself remains
    # bounded by its sample size and every pilot call counts toward the total.
    require(0 < selected <= population and 1 <= budget <= budget_ceiling(population)
            and 0 <= used < budget, "预算或范围越界")
    return min(budget, budget_ceiling(selected)) - used


def execute(plan, checksum, agent, workspace):
    cfg = read(plan, checksum)
    run = identifier(cfg["run_id"])
    require(cfg["program_sha256"] == program_hash() and cfg["action"] == ACTION, "动作或版本不符")
    # A plan must still explicitly fund the additional source reviews.
    require(1 <= cfg["workers"] <= 6, "并发越界")
    data = inputs(cfg, workspace)
    full = data["docs"].keys() == data["values"]["sources"].keys()
    pipeline = fingerprint([cfg[k] for k in ("program_sha256", "evidence_plan_sha256",
                                             "evidence_manifest_sha256", "budget")])
    order = dict(action=ACTION, run_id=run, stage="full" if full else "pilot",
                 pipeline=pipeline, plan_sha256=checksum, count=len(data["docs"]))
    seed, used = approved(cfg, order, workspace)
    limit = allowance(cfg["budget"], len(data["docs"]), len(data["values"]["sources"]), used)
    out = plan.parent / "purposes" / run
    folder = plan.parent / "orders" / run
    with isolated(folder), isolated(out):
        request = submit(agent, workspace, folder, run, "order", order, task=TASK)
        require(read(request) == order, "登记不一致")
        chain_order._register(out, order)
        ask = comparison_order.bounded(data["model"], out / "calls", limit, cfg.get("prior"))
        if seed:
            data["accepted"] = seed["audit"]
        graph = field_links.generate(data, ask, cfg["workers"])
        field_verify.verify(graph, data)
        omit = seed["graph"]["products"] if seed else {}
        require(all(graph["products"][s] == v for s, v in omit.items()), "已通过小样的归属改变")
        review = field_audit.challenge(graph, data, ask, omit)
        graph = field_markets.recover(data, review, ask, cfg["workers"])
        counts = field_verify.verify(graph, data)
        require(all(graph["products"][s] == v for s, v in omit.items()), "回查改写已验收结果")
        files = {}
        for name, item in (("audit", data["audit"]), ("graph", graph), ("review", review)):
            target = out / (name + ".json")
            if not target.exists():
                write_state(target, item)
            require(read(target) == item, "封存结果变化")
            files[name] = digest(target)
        usage = claim_order.usage(out / "calls")
        fresh = sum(v for k, v in usage["calls"].items() if not k.endswith("_reused"))
        require(program_hash() == cfg["program_sha256"] and fresh <= limit, "程序变化或调用越界")
        rp = dict(order=order, scope=data["scope"], status="candidate", skus=sorted(data["docs"]),
                  brands=sorted({x["identity"]["brand"] for x in data["docs"].values()}),
                  files=files, counts=counts, usage=usage, pilot_calls=used)
        path = out / "manifest.json"
        if not path.exists():
            write_state(path, rp)
        require(read(path) == rp, "封存清单不符")
        ack = comparison_order.receipt(order, digest(path))
        submit(agent, workspace, folder, run, "ack", ack, task=TASK)
        print(ack, counts, usage, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path)
    cli.add_argument("checksum")
    cli.add_argument("--agent", type=Path, required=True)
    cli.add_argument("--workspace", type=Path, required=True)
    args = cli.parse_args()
    execute(args.plan.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve())
