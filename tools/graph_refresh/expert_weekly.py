"""Run the weekly expert factory after the approved fact batch, under the same refresh lock."""
import argparse
import asyncio
import fcntl
import gc
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from tools.metric_graph.sources import require
from .engine import digest, write
from .expert_probe import both, expectation
from .expert_switch import activate, install_candidate, pin, registry
from .sources import read

ROOT = Path(__file__).resolve().parents[2]


def environment():
    paths = [ROOT, *(ROOT / "tools" / k for k in ("category_pipeline", "sku_profiles", "category_research"))]
    return dict(os.environ, PYTHONHASHSEED="0", PYTHONPATH=os.pathsep.join(
        [*map(str, paths), os.environ.get("PYTHONPATH", "")]))


def launch(site_file, policy_file, batch, mode="update"):
    cmd = [sys.executable, "-B", "-s", "-m", "tools.graph_refresh.expert_weekly",
           str(site_file), str(policy_file), str(batch), mode, "--locked"]
    subprocess.run(cmd, cwd=ROOT, env=environment(), check=True)


def plan_for(site, batch, original):
    require(batch.is_absolute() and batch.parent == Path(site["state"]) and not batch.is_symlink(),
            "Missing review batch")
    base, guard = active_plan(site, original)
    return dict(base, result=pin(batch / "result.json"), reports=pin(batch / "reports.json")), guard


def active_plan(site, original):
    from .release import layout
    state = Path(site["state"])
    require(not (state / "transaction.json").exists() and not (state / "expert-transaction.json").exists()
            and not (state / "category-transaction.json").exists(),
            "Unsettled facts or missing review batch")
    live = layout(site)
    checkpoint = state / "checkpoint.json"
    require(live["events"] == {k: v["event"] for k, v in read(checkpoint).items()}, "Checkpoint drift")
    files = {}
    for code in site["markets"]:
        root = Path(site["graph"]) / code
        bundle = Path(live["bundle"]) / ("" if code == site["primary"] else code)
        files[code] = dict(metric=pin((root / "verified.json").resolve()), release=pin(bundle / "release.json"))
    return dict(registry=original, checkpoint=pin(checkpoint), categories=files), dict(
                    bundle=live["bundle"], checkpoint=digest(checkpoint))


def window_action(action, old_rows, rows):
    from weekly_replay import indexed
    left, right = indexed(old_rows), indexed(rows)
    require(action in ("same_window", "check_append") and all(right.get(k) == v for k, v in left.items()),
            "Weekly history changed, separate full-window review required")
    require(action != "same_window" or left == right, "Observed weeks match but facts differ")
    return action == "check_append"


def check_window(plan, action):
    import chain_inputs
    import weekly_factory
    import weekly_scope
    frozen, active, _, _ = weekly_factory.inputs(plan)
    order = weekly_factory.old_window(plan, frozen, active)
    old_roster, prior = chain_inputs.metrics(order, frozen.scope, {s: d["identity"] for s, d in frozen.originals().items()})
    prior = weekly_scope.prior_rows(plan, active, prior, old_roster)
    allowed, current = weekly_scope.scoped(plan, old_roster)
    return window_action(action, [v for v in prior if v["model_code"] in allowed], current)


def compute(plan, folder, commit):
    from weekly_accept import package
    folder.mkdir()
    path = folder / "plan.json"
    write(path, plan)
    runs = []
    for mode in ("incremental", "full"):
        out = folder / mode
        cmd = [sys.executable, "-B", "-s", "tools/category_pipeline/weekly_factory.py",
               str(path), digest(path), str(out), mode]
        with (folder / (mode + ".log")).open("x") as log:
            subprocess.run(cmd, cwd=ROOT, env=environment(), check=True, stdout=log)
        runs.append((out, digest(out / "factory.json")))
    target = folder / "accepted"
    checksum = package(plan, *runs, commit, target)
    # Keep receipts and the verified layer files. Do not accumulate two complete extra copies.
    for out, _ in runs:
        for k in read(out / "factory.json")["files"]:
            (out / (k + ".json")).unlink()
    return target, checksum


def preflight(plan, ref, selected):
    from catforge_gtm.release import load_release
    from weekly_inputs import pinned
    entries = {v["category_code"]: v for v in pinned(ref)["entries"]}
    expected = {}
    for code in selected:
        row = plan["categories"][code]
        pinned(row["release"])
        sample = expectation(load_release(Path(row["release"]["path"])), entries[code], selected[code].get("probe"))
        require(sample["weeks"][-1] == pinned(row["metric"])["weeks"][-1], "Expert and fact weeks differ")
        expected[code] = sample
        gc.collect()
    return expected


def execute(site, policy, batch, mode):
    from weekly_inputs import reconcile
    commit = (ROOT / "SOURCE_COMMIT").read_text().strip()
    selected = policy["categories"]
    require(policy["scope"] == "weekly_experts" and policy["reference"].strip() and policy["commit"] == commit
            and selected and selected.keys() <= site["markets"].keys() and mode in ("check", "update")
            and (mode == "check" or site["publish"]), "No weekly expert authority for this installation")
    old = registry()
    base, guard = plan_for(site, batch, old)
    state = Path(site["state"])
    run = Path(tempfile.mkdtemp(dir=state, prefix="experts-" + batch.name + "-"))
    print("expert batch", run, flush=True)
    base.update(category_code=next(iter(selected)))
    result = reconcile(base)
    write(run / "alignment.json", result)
    materials = None
    from . import category_route
    rebuilds = category_route.routes(result, policy) if mode == "update" else {}
    if mode == "update" and policy.get("materials"):
        from . import material_update
        retained = {k: v for k, v in selected.items() if k not in rebuilds}
        materials = material_update.process(site, base, result, dict(policy, categories=retained), run)
    changed = {}
    for code, anchor in selected.items():
        plan = dict(base, category_code=code, anchor=anchor)
        action = result["categories"][code]["action"]
        print("window", code, action, flush=True)
        if check_window(plan, action):
            require(mode == "update", "Reader is behind")
            if anchor.get("factory_only"):
                parent = Path(read(batch / "result.json")["parent"])
                require(parent.parent == state and parent.name + "-profiles" == batch.name, "Missing parent batch")
                plan["capture"] = pin(parent / code / "raw")
            require(shutil.disk_usage(state).free > site["reserve_bytes"], "No space for expert staging")
            changed[code] = compute(plan, run / code, commit)
        gc.collect()
    ref = old
    entries = {r["category_code"]: r for r in read(old["path"])["entries"]}
    missing = {k for k in selected if not entries[k].get("board")}
    require(not missing or mode == "update", "品类缺少初始竞品榜")
    if changed or missing:
        from .product_board import prepare
        boards = {}
        for code in sorted(changed.keys() | missing):
            entry = entries[code]
            if code in changed:
                folder, checksum = changed[code]
                path = folder / "pack/manifest.json"
                require(digest(path) == checksum, "周更竞品包版本不一致")
                entry = dict(entries[code], pack=pin(path), edition=read(path)["edition"])
            boards[code] = prepare(site, base, entry, selected[code], run)
        ref = install_candidate(site, old, changed, run, boards=boards)
    expected = preflight(base, ref, selected)
    write(run / "verification.json", dict(before=old, registry=ref, expected=expected,
          scope=policy["scope"], reference=policy["reference"], commit=commit, updated=sorted(changed)))
    current, latest = plan_for(site, batch, old)
    require(registry() == old and guard == latest and base == dict(current, category_code=base["category_code"]),
            "Live source changed")
    if changed or missing:
        activate(site, policy, old, ref, expected, run, guard)
    else:
        readers = asyncio.run(both(policy["endpoints"], expected))
        require(registry() == old, "Concurrent reader change")
        write(run / "live.json", dict(registry=old, readers=readers, checked=expected))
    if materials is not None:
        material_update.commit(site, materials)
    print("verified expert registry", ref["sha256"], sorted(changed), flush=True)
    if rebuilds:
        category_route.update(site, policy, Path(os.environ["CATFORGE_WEEKLY_POLICY"]), batch,
                              rebuilds, run / ("category-" + run.name))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("config", "policy", "batch"):
        parser.add_argument(key, type=Path)
    parser.add_argument("mode", choices=["check", "update"])
    parser.add_argument("--locked", action="store_true")
    opts = parser.parse_args()
    os.umask(0o077)
    site = read(opts.config)
    if opts.locked:
        execute(site, read(opts.policy), opts.batch, opts.mode)
    else:
        with (Path(site["state"]) / ".lock").open("a") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            launch(opts.config, opts.policy, opts.batch, opts.mode)
