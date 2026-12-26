"""Independent whole-category check and immutable expert packaging. Never changes a live registry."""
import re
import shutil
from pathlib import Path

import category_snapshot
import expert_pack
import recompute_evidence as replay
import snapshot_check
import weekly_scope
from intake import read, require
from run import digest, fingerprint, write_state
from snapshot_sources import Sources, limitations, recheck
from weekly_check import edges
from weekly_factory import inputs
from weekly_inputs import pinned, reconcile
from weekly_replay import program_hash

FILES = replay.LAYERS | {"votes", "reviews", "masks", "weekly", "markets", "ledger"}


def validate(run, pin, mode, plan, source, edition):
    record = read(run / "factory.json", pin)
    require(pin and record["schema"] == "weekly-factory-v1" and record["mode"] == mode
            and record["program"] == program_hash() and record["source"] == source
            and record["version"] == edition and record["plan"] == fingerprint(plan)
            and record["category_code"] == plan["category_code"] and record["review_status"] == "candidate"
            and record["files"].keys() == FILES and record["checks"].keys() == replay.LAYERS
            and record["stats"]["quarantined"] == 0, "错误的工厂回执或程序版本")
    for k, sha in record["files"].items():
        file = run / (k + ".json")
        require(not file.is_symlink() and digest(file) == sha, "验收后变更 " + k)
    return record


def compare(left, right, week, ledger, control):
    require(left["checks"] == right["checks"] and all(left["files"][name] == right["files"][name]
            for name in FILES - {"ledger"}), "增量与全量图层不一致")
    weeks = [week] if isinstance(week, str) else week
    require(len(ledger) == left["stats"]["groups"] > 0 and len(control) == right["stats"]["groups"]
            and {r["week"] for r in ledger} == set(weeks)
            and ledger == [r for r in control if r["week"] in weeks], "逐笔来源不同")


def project_outcomes(active, tracking):
    if "outcomes" not in active:
        require("outcomes" not in active["assets"], "缺少复核投影")
        return None
    previous = active["outcomes"]
    require(fingerprint(previous) == active["assets"]["outcomes"]["files"]["projection"], "复核来源不符")
    # Preserve the signed direction and evidence only while both endpoints remain on that shortlist.
    return {s: {t: rows[t] for t in sorted(set(rows) & {r["sku"] for r in tracking["main"][s]})}
            for s, rows in previous.items()}


def assemble(plan, frozen, active, run, record, cert):
    def load(k):
        return read(run / (k + ".json"), record["files"][k])

    refs = dict(frozen.assets)
    paths = {}
    metric = plan["categories"][plan["category_code"]]["metric"]
    refs["raw_metrics"] = dict(sha256=metric["sha256"], run=cert["event"], program="", files={})
    for k, (layer, part) in expert_pack.PARTS.items():
        if k in replay.LAYERS or k == "markets":
            files = {part: record["files"][k]}
            if k == "markets":
                files["values"] = frozen.assets["chain"]["files"]["values"]
            refs[layer] = dict(files=files, program=record["program"], run=cert["event"],
                               sha256=fingerprint([files, record["source"], cert["event"], record["program"]]))
            paths[k] = run / (k + ".json")
        else:
            paths[k] = Path(frozen.assets[layer]["manifest"]).with_name(part + ".json")
    docs = frozen.originals()
    release = plan["categories"][plan["category_code"]]["release"]
    weekly = read(Path(release["path"]).with_name("metric-weekly.json"), pinned(release)["metric_weekly_sha256"])
    roster = {row["model_code"]: row for row in weekly["roster"]}
    if plan["anchor"].get("factory_only"):
        import chain_inputs
        roster, _ = chain_inputs.metrics(frozen.plan("chain"), frozen.scope,
                                         {s: d["identity"] for s, d in docs.items()})
        weekly_scope.scoped(plan, roster)
        support = dict(scope=frozen.scope, category_code=plan["category_code"],
                       weeks=cert["weeks"], weekly=load("weekly"))
        copy = run / "factory-weekly.json"
        write_state(copy, support)
        sha = digest(copy)
        refs["raw_metrics"]["files"]["factory_weekly"] = sha
    peers = load("peers")
    tracking = peers["tracking"]
    require(tracking["weeks"][-1] == cert["weeks"][-1], "主榜窗口未更新")
    indexed = edges(tracking, set(docs))
    outcomes = project_outcomes(active, tracking)
    if outcomes is not None:
        refs["outcomes"] = dict(active["assets"]["outcomes"], files={"projection": fingerprint(outcomes)})
    data = Sources(frozen.scope, refs, load("basis"), load("emerging"), frozen.manifests["intake"],
                   roster, load("markets"), load("purposes"), peers, load("facts"), load("roles"),
                   load("differences"), len(load("weekly")), {s: limitations(v) for s, v in docs.items()})
    require(data.supply["source"]["basis"] == record["files"]["basis"]
            and data.basis["source"]["diff"] == record["files"]["differences"]
            and data.basis["source"]["grounding"] == record["files"]["grounding"], "依据图指向其他版本")
    keys = sorted(docs)
    graph = category_snapshot.build(data, keys)
    checked = snapshot_check.verify(graph, data, keys)
    allowed = {v["model_code"] for v in weekly["roster"]}
    require(graph["periods"]["weeks"] == cert["weeks"] and checked["pairs"] == len(indexed)
            and sum(v["model_code"] in allowed for v in load("weekly")) == len(weekly["nodes"]),
            "整图与正式成交或方向不一致")
    graph["products"] = expert_pack.scope_products(graph, Path(refs["intake"]["manifest"]), data.basis["profiles"])
    graph["assets"] = {k: {i: v for i, v in a.items() if i != "manifest"} for k, a in refs.items()}
    if outcomes is not None:
        graph["outcomes"] = outcomes
    return graph, paths, checked


def package(plan, left, right, commit, target):
    require(re.fullmatch("[a-f0-9]{40}", commit) and left[0].resolve() != right[0].resolve(),
            "需要已固定的代码版本和两次独立计算")
    frozen, active, _, _ = inputs(plan)
    recheck(frozen.assets)
    status = reconcile(plan)["categories"][plan["category_code"]]
    require(status["action"] == "check_append", "复验时窗口变化")
    a, b = [validate(path, pin, mode, plan, frozen.pin, active["edition"])
            for (path, pin), mode in zip((left, right), ("incremental", "full"))]
    cert = pinned(plan["categories"][plan["category_code"]]["metric"])
    compare(a, b, cert["weeks"][len(active["periods"]["weeks"]):],
            read(left[0] / "ledger.json"), read(right[0] / "ledger.json"))
    graph, paths, checks = assemble(plan, frozen, active, left[0], a, cert)
    control, _, counts = assemble(plan, frozen, active, right[0], b, cert)
    require(graph == control and counts == checks, "全量快照复验失败")
    support = graph["assets"]["raw_metrics"]["files"].get("factory_weekly")
    if support:
        dest = weekly_scope.support_path(plan, support)
        if not dest.exists():
            write_state(dest, read(left[0] / "factory-weekly.json", support))
        require(not dest.is_symlink() and digest(dest) == support, "私有成交底稿变化")
    acceptance = dict(schema="weekly-acceptance-v1", scope=frozen.scope, commit=commit, edition=graph["edition"],
                      previous=active["edition"], event=cert["event"], plan=fingerprint(plan),
                      incremental=left[1], control=right[1], snapshot=checks, through=status["through"],
                      checker=digest(Path(__file__)), checks=a["checks"], source=frozen.pin)
    return emit(frozen, graph, paths, acceptance, commit, target)


def emit(frozen, graph, paths, acceptance, commit, target):
    target.mkdir()
    write_state(target / "acceptance.json", acceptance)
    folder = target / "pack"
    folder.mkdir()
    write_state(folder / "snapshot.json", graph)
    for name, src in paths.items():
        require(not src.is_symlink(), "图层链接变化")
        shutil.copyfile(src, folder / (name + ".json"))
    manifest = expert_pack.Release(schema=expert_pack.SCHEMA, edition=graph["edition"], commit=commit,
        packager_sha256=digest(Path(__file__)), acceptance_sha256=digest(target / "acceptance.json"),
        source_sha256=frozen.pin, files={p.name: digest(p) for p in sorted(folder.iterdir())},
        **{k: frozen.scope[k] for k in ("category_code", "project_id", "version")})
    write_state(folder / "manifest.json", manifest)
    pin = digest(folder / "manifest.json")
    expert_pack.verify(folder, pin)
    return pin
