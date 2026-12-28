"""Fail closed unless two separately sealed weekly QA runs and their expert indexes match."""
import argparse
from pathlib import Path

import category_snapshot
import expert_pack
import peer_tracking
import recompute_evidence as replay
import snapshot_check
from intake import read, require
from run import digest, fingerprint, write_state
from snapshot_sources import Sources, limitations
from weekly_inputs import pinned, reconcile, source

FILES = replay.LAYERS | {"votes", "reviews", "masks", "weekly", "markets", "alignment",
                         "ledger", "legacy", "legacy_fields", "old_scoped", "isolated"}


def receipt(root, pin, plan, frozen, mode):
    require(pin and not root.is_symlink(), "需要隔离回执摘要")
    report = read(root / "receipt.json", pin)
    require(report["schema"] == "weekly-replay-qa-v1" and report["publishable"] is False
            and report["mode"] == mode and report["plan"] == fingerprint(plan)
            and report["source"] == frozen.pin and report["scope"] == frozen.scope
            and report["metric"] == plan["categories"][plan["category_code"]]["metric"]["sha256"]
            and report["files"].keys() == {k + ".json" for k in FILES}, "回执范围不一致")
    for name, expected in report["files"].items():
        path = root / name
        require(path.is_file() and not path.is_symlink() and digest(path) == expected, "回执后变更 " + name)
    checks = read(root / "isolated.json")
    require(checks["publishable"] is False and checks["source"] == frozen.pin
            and checks["checks"].keys() == replay.LAYERS and all(
                checks["files"][s] == report["files"][s + ".json"]
                for s in replay.LAYERS | {"votes", "reviews", "masks"}), "缺少独立检查")
    return report


def edges(tracking, own):
    rows = {}
    reverse = {s: set() for s in tracking["main"]}
    for s, peers in tracking["main"].items():
        for rank, row in enumerate(peers, 1):
            t = row["sku"]
            require(s != t and s not in reverse[t] and rank == row["rank"], "主榜重复、自指或名次异常")
            reverse[t].add(s)
            if s in own:
                rows[s, t] = row
    index = tracking["tracked_by"]
    require(index.keys() == reverse.keys() and all(sorted(index[t]) == sorted(v) for t, v in reverse.items()),
            "反向关系不一致")
    return rows


def delta(left, right):
    a, b = left.keys(), right.keys()
    moves = [k for k in sorted(a & b) if left[k]["rank"] != right[k]["rank"]]
    return dict(before=len(a), after=len(b), entered=sorted(b - a), exited=sorted(a - b),
                moved=[[*k, left[k]["rank"], right[k]["rank"]] for k in moves],
                stayed=len(a & b) - len(moves),
                current_before=sum(x["current"] for x in left.values()),
                current_after=sum(x["current"] for x in right.values()))


def window_changes(weekly, old, now, pairs, legacy, projected):
    """Check the price condition even for pairs no longer in the shortlist."""
    threshold = old["policy"]["price_gap"]
    require(old["policy"] == now["policy"], "竞品规则变化")
    cells = peer_tracking._sales(dict(weekly=weekly), set(old["weeks"] + now["weeks"]))

    def close(key, weeks):
        a, b = (peer_tracking._window(cells[k], weeks) for k in key)
        if not a or not b or peer_tracking._gap(a.price, b.price) > threshold:
            return False
        return len({k[0] for k in a.cells.keys() & b.cells.keys()
                    if peer_tracking._gap(a.cells[k], b.cells[k]) <= threshold}) >= 2

    result = []
    for k, before in sorted(pairs.items()):
        if not before["current"] or not close(k, old["weeks"][-4:]) or close(k, now["weeks"][-4:]):
            continue
        result.append(dict(sku=k[0], peer=k[1], before=before["rank"],
                           eight=close(k, now["weeks"]), after=legacy.get(k, {}).get("rank"),
                           projected=projected.get(k, {}).get("rank")))
    return result


def changes(frozen, plan, load):
    grant = pinned(plan["categories"][plan["category_code"]]["release"])["grant"]
    old = frozen.load("peers")["tracking"]
    legacy, scoped, new = (load(k)["tracking"] for k in ("legacy", "old_scoped", "peers"))
    markets = load("markets")
    before = frozen.load("chain", "markets")["members"]
    after = markets["members"]
    require(before.keys() == after.keys(), "名单变化")
    result = dict(segment_changes=sorted(s for s in before if before[s]["segment"] != after[s]["segment"]),
                  periods=markets["periods"], totals=markets["totals"])
    def compare_group(keys):
        a, b, c, d = (edges(t, keys) for t in (old, legacy, scoped, new))
        return dict(time_only=delta(a, b), policy_only=delta(a, c), scoped_time=delta(c, d),
                    target_policy=delta(b, d), combined=delta(a, d))

    own = set(grant["own"])
    result["all"] = compare_group(old["main"].keys())
    result["own"] = compare_group(own)
    result["window_exits"] = window_changes(load("weekly"), old, legacy, edges(old, own),
                                            edges(legacy, own), edges(new, own))
    return result


def snapshot(plan, frozen, report, load, output):
    # This private lineage cannot be passed to factory promotion. Bind both
    # control paths to the same content, independent of the execution directory.
    refs = frozen.assets.copy()
    files = plan["categories"][plan["category_code"]]
    metric = files["metric"]
    refs["raw_metrics"] = dict(manifest=metric["path"], sha256=metric["sha256"],
                               files={}, program="", run=pinned(metric)["event"])
    shared = {k: v for k, v in report["files"].items() if k != "ledger.json"}
    manifest = output / "lineage.json"
    write_state(manifest, dict(schema="weekly-lineage-qa-v1", publishable=False, source=frozen.pin,
                               program=report["program"], plan=report["plan"], files=shared))
    for layer in replay.LAYERS | {"chain"}:
        parts = (dict(values=refs["chain"]["files"]["values"], markets=shared["markets.json"])
                 if layer == "chain" else dict(graph=shared[layer + ".json"]))
        refs[layer] = dict(files=parts, manifest=str(manifest), sha256=digest(manifest),
                           program=report["program"], run="qa-" + report["metric"])
    docs = frozen.originals()
    markets, basis = load("markets"), load("basis")
    weekly = read(Path(files["release"]["path"]).with_name("metric-weekly.json"),
                  pinned(files["release"])["metric_weekly_sha256"])
    roster = {v["model_code"]: v for v in weekly["roster"]}
    sources = Sources(frozen.scope, refs, basis, load("emerging"), frozen.manifests["intake"], roster,
                      markets, load("purposes"), load("peers"), load("facts"), load("roles"), load("differences"),
                      len(load("weekly")), {s: limitations(v) for s, v in docs.items()})
    graph = category_snapshot.build(sources, sorted(docs))
    counts = snapshot_check.verify(graph, sources, sorted(docs))
    graph["products"] = expert_pack.scope_products(graph, Path(refs["intake"]["manifest"]), basis["profiles"])
    graph["assets"] = {k: {i: v for i, v in a.items() if i != "manifest"} for k, a in refs.items()}
    write_state(output / "snapshot.json", graph)
    return dict(edition=graph["edition"], snapshot=fingerprint(graph), counts=counts, coverage=graph["coverage"])


def compare(plan, left, right, output):
    frozen = source(plan)
    alignment = reconcile(plan)
    a, b = (receipt(root, pin, plan, frozen, name)
            for (root, pin), name in zip((left, right), ("incremental", "full")))
    require(a["program"] == b["program"], "程序版本不同")
    diff = [k for k, v in a["files"].items() if k != "ledger.json" and b["files"][k] != v]
    require(not diff, "两条路径输出不同 " + ",".join(diff))
    output.mkdir(exist_ok=False)
    results = []
    for (root, _), report in ((left, a), (right, b)):
        target = output / report["mode"]
        target.mkdir()

        def load(name):
            file = name + ".json"
            return read(root / file, report["files"][file])

        require(load("alignment") == alignment, "对账基线漂移")
        ledger = load("ledger")
        require(len(ledger) == report["stats"]["groups"] > 0, "汇总台账不完整")
        if report is a:
            new = ledger
            changeset = changes(frozen, plan, load)
        else:
            require(new == [r for r in ledger if r["week"] == changeset["periods"]["history"][-1]],
                    "新增周的逐笔证据不同")
        results.append(snapshot(plan, frozen, report, load, target))
    require(results[0] == results[1], "整图验收不一致")
    proof = dict(schema="weekly-comparison-qa-v1", publishable=False, plan=fingerprint(plan),
                 incremental=left[1], full=right[1], verified=results[0], differences=diff,
                 invalidated=a["invalidated"], changes=changeset)
    write_state(output / "comparison.json", proof)
    print("comparison", digest(output / "comparison.json"))
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sha256")
    parser.add_argument("incremental", type=Path)
    parser.add_argument("incremental_sha")
    parser.add_argument("full", type=Path)
    parser.add_argument("full_sha")
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    compare(read(args.plan, args.sha256), (args.incremental, args.incremental_sha),
            (args.full, args.full_sha), args.destination)
