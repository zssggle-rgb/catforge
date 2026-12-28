"""Build initial or replacement boards only for installed, authorised category graphs."""
import argparse
import fcntl
import gc
import os
from pathlib import Path
import tempfile

from tools.metric_graph.sources import require
from . import expert_switch as switch, expert_weekly as weekly, product_board, release
from .sources import read


def missing(entries, categories):
    codes = {r["category_code"] for r in entries}
    require(len(entries) == len(codes) and codes == set(categories), "竞品授权范围变化")
    return {r["category_code"] for r in entries if not r.get("board")}


def build(site, config, codes=(), *, publish=False, initial=False):
    from weekly_inputs import pinned
    authority = switch.pin(config)
    policy = pinned(authority)
    categories = policy["categories"]
    require(policy["scope"] == "weekly_experts" and policy["reference"].strip()
            and categories.keys() == site["markets"].keys()
            and (not publish or (site["publish"] and policy["commit"] ==
                 (weekly.ROOT / "SOURCE_COMMIT").read_text().strip())), "竞品发布配置不符")
    old = switch.registry()
    entries = pinned(old)["entries"]
    absent = missing(entries, categories)
    targets = absent if initial else set(codes or categories)
    require(targets <= categories.keys() and (not publish or absent <= targets), "缺少品类授权或首榜")
    if not targets:
        return None
    base, guard = weekly.active_plan(site, old)
    state = Path(site["state"])
    run = Path(tempfile.mkdtemp(dir=state, prefix="boards-"))
    # Dry runs never install projections or change a reader.
    app = site if publish else dict(site, app=str(run))
    if not publish:
        (run / "acceptance").mkdir()
    boards, stats = {}, {}
    for row in entries:
        c = row["category_code"]
        if c not in targets:
            continue
        before = pinned(row["board"])["tracking"]["main"] if row.get("board") else {}
        ref = product_board.prepare(app, base, row, categories[c], run)
        row["board"] = boards[c] = ref
        product_board.validate(row, state)
        main = pinned(ref)["tracking"]["main"]
        def trio(rows):
            return [r["sku"] for r in rows[:3]]
        changes = sorted(k for k in main.keys() | before.keys()
                         if trio(main.get(k, [])) != trio(before.get(k, [])))
        stats[c] = dict(count=len(main), changed=changes, initial=c in absent,
                        quality=read(run / "product-boards" / c / "verification.json")["quality"]["counts"])
        gc.collect()
    report = dict(program=(weekly.ROOT / "SOURCE_COMMIT").read_text().strip(), previous=old,
                  categories=stats, guard=guard, authority=authority)
    release.atomic(run / "summary.json", report)
    if publish:
        ref = switch.install_candidate(site, old, {}, run, boards=boards)
    else:
        release.atomic(run / "candidate.json", dict(pinned(old), entries=entries))
        ref = switch.pin(run / "candidate.json")
    expected = weekly.preflight(base, ref, categories)
    release.atomic(run / "preflight.json", expected)
    require(weekly.active_plan(site, old) == (base, guard) and old == switch.registry()
            and switch.pin(config) == authority, "竞品计算期间在用版本变化")
    if publish:
        switch.activate(site, policy, old, ref, expected, run, guard)
    return run


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("site", type=Path)
    parser.add_argument("policy", type=Path)
    parser.add_argument("--category", action="append", default=[])
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    site = read(args.site)
    with (Path(site["state"]) / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        print(build(site, args.policy, args.category, publish=args.publish))


if __name__ == "__main__":
    main()
