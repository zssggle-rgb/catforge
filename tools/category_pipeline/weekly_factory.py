"""Recompute a sealed category from approved source materials. No deployment privileges needed."""
import argparse
from pathlib import Path

import chain_check
import chain_inputs
import chain_stages
import expert_pack
import field_config
import recompute_evidence as replay
import snapshot_sources
import wash_capacity
import weekly_replay as compute
import weekly_scope
from intake import read, require
from run import digest, fingerprint, write_state
from weekly_inputs import pinned, reconcile


def inputs(plan):
    code = plan["category_code"]
    entry, = [e for e in pinned(plan["registry"])["entries"] if e["category_code"] == code]
    pack = entry["pack"]
    path = Path(pack["path"]).parent
    manifest = expert_pack.verify(path, pack["sha256"])
    anchor = plan["anchor"]
    frozen = replay.Frozen(Path(anchor["graph"]["path"]), anchor["graph"]["sha256"])
    active = read(path / "snapshot.json", manifest["files"]["snapshot.json"])
    require(not entry.get("review") and active["scope"] == frozen.scope
            and active["edition"] == entry["edition"] == manifest["edition"]
            and frozen.scope["category_code"] == code and entry["project_id"] == frozen.scope["project_id"]
            and active["assets"]["intake"]["sha256"] == frozen.assets["intake"]["sha256"]
            and all(manifest["files"][k + ".json"] == frozen.assets[layer]["files"][part]
                    for k, (layer, part) in expert_pack.PARTS.items() if k in ("values", "needs", "comparison", "claims"))
            and {s: d["source"] for s, d in active["products"].items()}
            == {s: d["source"] for s, d in frozen.snapshot["products"].items()}, "工厂来源、证据或授权包变动")
    require(manifest["source_sha256"] == frozen.pin or pack["sha256"] == anchor["initial"],
            "外部专家图换版，需要重新绑定来源")
    return frozen, active, path, manifest


def old_window(plan, frozen, active):
    base = frozen.plan("chain")
    if plan["anchor"].get("factory_only") or active["periods"]["weeks"] == frozen.snapshot["periods"]["weeks"]:
        return base
    # The approved fact event remains immutable when a later daily price edition is installed.
    asset = active["assets"]["raw_metrics"]
    ref = Path(plan["categories"][plan["category_code"]]["metric"]["path"])
    old = ref.with_name("verified-" + asset["run"] + ".json")
    require(read(old, asset["sha256"])["event"] == asset["run"], "上版周证书不符")
    config = base["config"]
    return dict(base, metrics=str(old), metrics_sha256=asset["sha256"],
                config=dict(config, market=dict(config["market"], periods=active["periods"]["weeks"])))


def previous(plan, frozen, active, path, manifest):
    data, _ = compute.baseline(frozen)
    base = old_window(plan, frozen, active)
    roster, rows = chain_inputs.metrics(base, frozen.scope, {s: d["identity"] for s, d in data["docs"].items()})
    require(roster.keys() == data["roster"].keys(), "机型名单变化")
    weekly_scope.match_identity(roster, data["roster"])
    rows = weekly_scope.prior_rows(plan, active, rows, roster)
    config = dict(base["config"], market=dict(base["config"]["market"], periods=active["periods"]["weeks"]))
    data.update(config=config, weekly=rows)
    replay.project_evidence(data, base["config"]["market"])
    wash_capacity.apply_review(data, plan["anchor"])
    if "uses" in plan["anchor"]:
        ref = plan["anchor"]["uses"]
        replay.apply_use_audit(data, (ref["path"], ref["sha256"], ref["original"]),
                               Path(base["facts"]).parents[1] / "field-dictionary.json")
    field_config.enable(data)
    actual = {name: read(path / (name + ".json"), manifest["files"][name + ".json"])
              for name in ("markets", "purposes", "peers")}
    require(actual["markets"]["periods"]["history"] == active["periods"]["weeks"]
            and len(rows) == active["coverage"]["weekly_rows"], "上版观察窗口不符")
    return data, actual


def build(plan, target, mode):
    require(mode in ("incremental", "full") and not target.exists(), "需要独立的正式计算目录")
    status = reconcile(plan)["categories"][plan["category_code"]]
    require(status["action"] == "check_append", "仅限连续追加一周")
    frozen, active, path, manifest = inputs(plan)
    snapshot_sources.recheck(frozen.assets)
    data, before = previous(plan, frozen, active, path, manifest)
    updated, ledger, stats = weekly_scope.refresh(plan, data, before, mode)
    if mode == "incremental":
        result, _ = chain_stages.refresh_relations(updated, before)
    else:
        result = compute.rebuild(updated)
    return derive(plan, target, mode, frozen, active, updated, result, ledger, stats)


def derive(plan, target, mode, frozen, active, updated, result, ledger, stats):
    counts = chain_check.verify_relations(result, updated)
    out = replay.Candidate(frozen, target)
    for k in ("peers", "purposes"):
        out.save(k, result[k], counts[k])
    for name, body in [("markets", result["markets"]), ("weekly", updated["weekly"]), ("ledger", ledger)]:
        write_state(target / (name + ".json"), body)
    ranking = dict(updated, markets=result["markets"], purposes=result["purposes"],
                   pin=fingerprint([result["markets"], result["purposes"]]))
    ground, ranking, docs = replay.grounding(
        frozen, out, ranking, updated["originals"], result["peers"], updated["values"], updated["registered"],
        market_pin=digest(target / "markets.json"))
    ref = plan["categories"][plan["category_code"]]["metric"]
    votes = pinned(plan["anchor"]["votes"]) if "votes" in plan["anchor"] else None
    replay.downstream(frozen, out, ground, ranking, docs, metrics=ref["sha256"], choice_votes=votes)
    require(out.checks.keys() == replay.LAYERS, "缺少逐层复验")
    for k in ("markets", "weekly", "ledger"):
        out.files[k] = digest(target / (k + ".json"))
    receipt = dict(schema="weekly-factory-v1", project_id=frozen.scope["project_id"],
                   category_code=plan["category_code"], version=active["edition"], mode=mode,
                   plan=fingerprint(plan), source=frozen.pin, program=compute.program_hash(), stats=stats,
                   checks=out.checks, files=out.files, review_status="candidate")
    write_state(target / "factory.json", receipt)
    return digest(target / "factory.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("pin")
    parser.add_argument("target", type=Path)
    parser.add_argument("mode", choices=["incremental", "full"])
    args = parser.parse_args()
    print(build(read(args.plan, args.pin), args.target, args.mode))
