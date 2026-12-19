"""Independent, read-only weekly replay and inter-snapshot supply signals for sealed candidates."""
import argparse
from pathlib import Path

import chain_inputs
import chain_order
from chain_check import _difference, _trace
from chain_stages import rebuild
from claim_induction import packed
from intake import read, require
from run import digest, fingerprint


def _priority(graph):
    return {(s, row["sku"]) for s, edges in graph["peers"]["peers"].items() for row in edges if row["focus"]}


def _snapshot(path, pin):
    plan = path.parents[2] / "plan.json"
    report = read(path, pin)
    cfg, order, _, out = chain_order.prepare(plan, report["order"]["plan_sha256"])
    require(out == path.parent and order == report["order"] and report["status"] == "candidate"
            and report["skus"] == sorted(cfg["skus"]), "候选范围或任务不符")
    ack = read(plan.parent / "orders" / order["run_id"] / "ack.json")
    require(ack["status"] == "ok" and ack["result"]["meta"]["toolSummary"] ==
            dict(calls=1, tools=["write"], failures=0), "缺少有效回执")
    graph = chain_inputs.load(cfg)
    require(graph["scope"] == report["scope"], "来源与产物不在同一范围")
    for stage in chain_order.STAGES:
        graph[stage] = read(out / (stage + ".json"), report["files"][stage])
    require(all(fingerprint(graph[k]) == graph["chain"]["baseline"][k]
                for k in chain_order.STAGES if k != "chain"), "候选重放基准已改变")
    _trace(graph)
    return graph


def weekly(graph):
    """Hold product evidence fixed. Remove and reinstate the last observed calendar week."""
    config = graph["config"]
    history = config["market"]["periods"]
    require(history == graph["markets"]["periods"]["history"], "周次范围不符")
    if len(history) < 2:
        return dict(state="pending")
    stages = ("markets", "fields", "peers", "roles")
    rows = [r for r in graph["weekly"] if r["period_label"] != history[-1]]
    if len(rows) == len(graph["weekly"]):
        return dict(state="pending")
    old = dict(graph, weekly=rows, config=dict(config, market=dict(config["market"], periods=history[:-1])))
    old.update(rebuild(old, stages))
    _trace(old)
    fresh = dict(old, weekly=graph["weekly"], config=config)
    fresh.update(rebuild(fresh, stages))
    require(_trace(fresh) == _trace(graph) and all(fingerprint(fresh[k]) == fingerprint(graph[k])
            for k in ("values", *stages)), "末周增量与同截止日全量不符")
    a, b = _priority(old), _priority(fresh)
    priority = {name: sorted(map(list, pairs)) for name, pairs in
                (("entered", b - a), ("exited", a - b), ("retained", a & b))}
    return dict(state="verified", previous=old["markets"]["periods"]["recent"],
                current=graph["markets"]["periods"]["recent"], new_rows=len(graph["weekly"]) - len(rows),
                changed=_difference(old, graph), priority=priority)


def supply_changes(old, current):
    """Look for a newly promoted use spreading to additional brands in a fixed cohort.

    This is a lead for review, never a customer preference or an automatic role upgrade.
    """
    if old is None or old["scope"]["fact_snapshot"] == current["scope"]["fact_snapshot"]:
        return dict(state="pending", reason="缺少独立的跨期产品主张")
    for key in ("category_code", "project_id"):
        require(old["scope"][key] == current["scope"][key], "不能跨品类或项目比较")
    before, after = old["roles"], current["roles"]
    require(before["periods"] and after["periods"] and max(before["periods"]) < min(after["periods"]),
            "历史证据的观察窗口须早于本期")
    candidates = {}
    for fid, role in after["roles"].items():
        prior = before["roles"].get(fid)
        if not prior or not role["shared"]:
            continue
        cohort = set(prior["cohort"]) & set(role["cohort"])
        stable = {s for s in cohort if s in old["docs"] and s in current["docs"]
                  and old["docs"][s]["identity"]["model"] == current["docs"][s]["identity"]["model"]
                  and old["roster"][s]["brand_name"] == current["roster"][s]["brand_name"]}
        old_claims = stable & set(prior["members"])
        new_claims = stable & set(role["members"])
        if not old_claims or not old_claims < new_claims:
            continue
        early_brands = {old["roster"][s]["brand_name"] for s in old_claims}
        # A price-band migration, a new label, or a re-read of unchanged material is insufficient.
        evidence = {}
        for s in sorted(new_claims - old_claims):
            brand = current["roster"][s]["brand_name"]
            if not brand or brand in early_brands or s not in role["promoted"]:
                continue
            old_text = {quote for _, quote in old["docs"][s]["passages"].values()}
            for key in role["promoted"][s]:
                anchors = {a for refs in current["values"]["questions"][key]["direct"].values() for a in refs}
                changed = sorted(a for a in anchors if current["docs"][s]["passages"][a][1] not in old_text)
                if changed:
                    evidence[key] = changed
        if evidence:
            candidates[fid] = dict(comparable=len(stable), before=sorted(old_claims),
                                   after=sorted(new_claims), new_promotions=evidence)
    return dict(state="review", signals=candidates, limit="只能说明可比机型的跨品牌主张扩散，须核对来源日期和实际用途。")


def audit(path, pin, previous=None, previous_pin=None):
    current = _snapshot(path, pin)
    require(bool(previous) == bool(previous_pin), "历史快照和摘要须成对提供")
    old = _snapshot(previous, previous_pin) if previous else None
    return dict(scope=current["scope"], manifest=pin, previous=previous_pin, program=digest(Path(__file__)),
                weekly=weekly(current), emerging_supply=supply_changes(old, current))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--previous-sha256")
    args = parser.parse_args()
    print(packed(audit(args.manifest.resolve(), args.sha256,
                       args.previous.resolve() if args.previous else None, args.previous_sha256)))
