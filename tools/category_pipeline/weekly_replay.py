"""Build an isolated single-week candidate or a full same-cutoff control. No publish path."""
import argparse
import os
from dataclasses import replace
from pathlib import Path

from tools.metric_graph.sources import calendar_weeks, configuration, identities, read_extract, week
from tools.metric_graph.weekly import observations

import chain_check
import chain_inputs
import chain_stages
import field_audit
import field_markets
import peer_links
import peer_verify
import recompute_evidence as replay
import segment_market
import segment_verify
from intake import read, require
from run import digest, fingerprint, write_state
from weekly_inputs import pinned, reconcile, source


def indexed(rows):
    by_key = {(r["model_code"], r["period_label"], r["channel"]): r for r in rows}
    require(len(by_key) == len(rows), "周成交键重复")
    return by_key


def extend(prior, weeks, target, target_rows, channels):
    """History remains immutable across ISO year boundaries."""
    require(weeks and target and weeks[0].endswith("W01")
            and target == calendar_weeks(weeks[0], target[-1]) and target[:-1] == weeks,
            "只允许连续增加一个完整周")
    old, new = indexed(prior), indexed(target_rows)
    require(all(new.get(k) == v for k, v in old.items())
            and all(k[1] == target[-1] for k in new.keys() - old.keys()),
            "历史周有修订、撤回或补录，禁止追加")
    require({r["channel"] for r in target_rows if r["period_label"] == target[-1]}
            == set(channels), "新周渠道不齐")


def partition(raw):
    label = raw.weeks[-1]
    return replace(raw, weeks=[label],
                   retail=[r for r in raw.retail if week(r["dt_year"], r["dt_week"]) == label],
                   controls=[r for r in raw.controls if week(r["year"], r["week"]) == label])


def baseline(frozen):
    docs = frozen.originals()
    base, policy = frozen.plan("chain"), frozen.plan("peers")
    scope = frozen.scope
    roster, rows = chain_inputs.metrics(base, scope, {s: d["identity"] for s, d in docs.items()})
    data = dict(scope=scope, config=base["config"], docs=docs, skus=sorted(docs),
                params=chain_inputs.parameters(base, scope, roster, docs.values()),
                roster=roster, weekly=rows, audit=frozen.load("purposes", "audit"),
                comparison=frozen.load("comparison"), values=frozen.load("chain", "values"),
                tracking=policy["tracking"], facets=policy["facets"], pin=frozen.assets["comparison"]["sha256"])
    require(set(policy["skus"]) == docs.keys() == set(base["skus"])
            and len(policy["skus"]) == len(docs) == len(base["skus"]), "封存画像范围改变")
    replay._original_inputs(data, base["config"]["market"], Path(base["facts"]).parents[1] / "field-dictionary.json")
    graphs = rebuild(data, frozen.assets["purposes"]["sha256"])
    require(graphs["markets"] == frozen.load("chain", "markets")
            and all(graphs[k] == frozen.load(k) for k in ("purposes", "peers")), "原图无法复现")
    print("baseline reproduced", len(rows), len(docs), flush=True)
    return data, graphs


def rebuild(data, pin=None):
    audit = data["audit"]
    markets = segment_market.generate(data, replay.offline, 1)
    segment_verify.verify(markets, data)
    current = dict(data, markets=markets)
    fields = field_markets.project(current, audit["topics"], audit["votes"])
    field_audit.verify(fields, current)
    current.update(purposes=fields, pin=pin or fingerprint([markets, fields]))
    peers = peer_links.generate(current, replay.offline, 1)
    peer_verify.verify(peers, current)
    return dict(markets=markets, purposes=fields, peers=peers)


def refresh(plan, frozen, data, previous, mode):
    code = plan["category_code"]
    cfg = configuration(code)
    inputs = plan["categories"][code]
    ref = inputs["metric"]
    cert = pinned(ref)
    raw = read_extract(Path(pinned(plan["checkpoint"])[code]["input"]) / "input.jsonl", cfg)
    require(raw.digest == cert["input_sha256"] and raw.weeks == cert["weeks"], "原始数据与周证书不符")
    market = data["config"]["market"]
    config = dict(data["config"], market=dict(market, periods=raw.weeks))
    order = dict(frozen.plan("chain"), metrics=ref["path"], metrics_sha256=ref["sha256"], config=config)
    roster, certified = chain_inputs.metrics(order, frozen.scope, {s: d["identity"] for s, d in data["docs"].items()})
    require(identities(raw) == roster == data["roster"] and all(r["status"] == "matched" for r in roster.values()),
            "机型范围、归属或属性来源变化")
    release = pinned(inputs["release"])
    path = Path(inputs["release"]["path"]).with_name("metric-weekly.json")
    service = read(path, release["metric_weekly_sha256"])
    require({s for s, row in roster.items() if row["own"]} == set(release["grant"]["own"])
            and indexed(certified) == indexed([n["data"] for n in service["nodes"]]), "授权或在线周成交不符")
    extend(data["weekly"], market["periods"], raw.weeks, certified, previous["markets"]["periods"]["channels"])
    incremental = mode == "incremental"
    require(incremental or mode == "full", "未知重算方式")
    batch = partition(raw) if incremental else raw
    nodes, ledger, stats = observations(cfg, batch, roster)
    rows = (data["weekly"] if incremental else []) + [n["data"] for n in nodes]
    require(indexed(rows) == indexed(certified), "独立汇总与周成交不符")
    # Archived JSONL sorts object keys. Preserve list order and exact decimal
    # strings, but serialize freshly aggregated observations the same way.
    rows = [dict(sorted(r.items())) for r in rows]
    print(mode, stats, flush=True)
    return dict(data, config=config, weekly=rows, roster=roster), ledger, stats


def build(plan, dest, mode):
    require(not dest.exists() and not dest.is_symlink(), "需全新隔离目录")
    require(os.environ.get("PYTHONHASHSEED") == "0", "请在启动前固定 PYTHONHASHSEED=0")
    alignment = reconcile(plan)
    require(alignment["categories"][plan["category_code"]]["action"] == "check_append",
            "专家图与成交窗口不满足单周追加")
    frozen = source(plan)
    data, previous = baseline(frozen)
    updated, ledger, stats = refresh(plan, frozen, data, previous, mode)

    def relations(inputs, before):
        if mode == "incremental":
            return chain_stages.refresh_relations(inputs, before)
        return rebuild(inputs), None

    # Keep the old evidence policy as a separate time-only control. Never use it
    # to authorize new comparisons or pass the current safety check.
    legacy, _ = relations(updated, previous)
    require(previous["markets"]["periods"]["history"] == frozen.snapshot["periods"]["weeks"],
            "旧窗与封存整图不符")
    replay.project_evidence(data, data["config"]["market"])
    replay.project_evidence(updated, updated["config"]["market"])
    scoped = rebuild(data)
    result, invalidated = relations(updated, scoped)
    require(legacy["markets"] == result["markets"], "证据投影改变市场分母")
    counts = chain_check.verify_relations(result, updated)
    out = replay.Candidate(frozen, dest)
    for name, value in dict(alignment=alignment, ledger=ledger, weekly=updated["weekly"],
                            markets=result["markets"], old_scoped=scoped["peers"],
                            legacy=legacy["peers"], legacy_fields=legacy["purposes"]).items():
        write_state(dest / (name + ".json"), value)
    for name in ("purposes", "peers"):
        out.save(name, result[name], counts[name])
    ranking = dict(updated, markets=result["markets"], purposes=result["purposes"],
                   pin=fingerprint([result["markets"], result["purposes"]]))
    ground, ranking, originals = replay.grounding(
        frozen, out, ranking, updated["originals"], result["peers"], updated["values"], updated["registered"],
        market_pin=digest(dest / "markets.json"))
    ref = plan["categories"][plan["category_code"]]["metric"]
    replay.downstream(frozen, out, ground, ranking, originals, metrics=ref["sha256"])
    out.finish()
    require(alignment == reconcile(plan) and source(plan).pin == frozen.pin, "运行期间生效版本已变化")
    files = {p.name: digest(p) for p in sorted(dest.glob("*.json"))}
    receipt = dict(schema="weekly-replay-qa-v1", publishable=False, mode=mode, plan=fingerprint(plan),
                   scope=frozen.scope, source=frozen.pin, metric=ref["sha256"], stats=stats,
                   program=program_hash(),
                   invalidated=invalidated, files=files)
    write_state(dest / "receipt.json", receipt)
    print("receipt", digest(dest / "receipt.json"), flush=True)
    return receipt


def program_hash():
    root = Path(__file__).resolve().parents[1]
    return fingerprint({str(p.relative_to(root)): digest(p)
                        for folder in ("category_pipeline", "metric_graph", "fact_graph", "sku_profiles")
                        for p in (root / folder).glob("*.py") if not p.name.startswith("test_")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("mode", choices=("incremental", "full"))
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(read(args.plan, args.sha256), args.destination, args.mode)
