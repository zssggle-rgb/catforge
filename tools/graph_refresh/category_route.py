"""Use the full factory for new service members or changed profile evidence."""
import os
from pathlib import Path
import shutil
import subprocess

from tools.fact_graph.review import hash_of
from tools.metric_graph.sources import require
from . import category_inputs, category_metrics, category_publish, category_stage, expert_weekly
from .engine import digest, write
from .expert_switch import pin, registry
from .sources import read


def routes(alignment, policy):
    if not policy.get("category_refresh"):
        return {}
    rule = policy["category_refresh"]
    require(rule["scope"] == "checked_category" and rule["review_status"] == "approved"
            and rule["reference"].strip() and set(rule["categories"]) == policy["categories"].keys(),
            "Invalid category authority")
    result = {}
    for code in rule["categories"]:
        pending = alignment["categories"][code]["pending"]
        if any(i["route"] in ("first_profile", "check_grant", "review") for i in pending):
            result[code] = {i["sku"] for i in pending}
    return result


def factory(cfg, src, commit, key):
    home = Path(cfg["home"])
    user = cfg["user"]
    cmd = ["runuser", "-u", user, "--"]
    root = expert_weekly.ROOT
    job = home / "data" / key / src.name
    require(not job.parent.exists() and not job.parent.is_symlink(), "Factory name collision")
    shutil.copytree(src, job)
    for item in [job.parent, job, *job.rglob("*")]:
        require(not item.is_symlink(), "Unexpected factory link")
        item.chmod(0o700 if item.is_dir() else 0o600)
        shutil.chown(item, user, user)
    paths = [root, *(root / "tools" / k for k in ("category_pipeline", "sku_profiles", "category_research")),
             home / "runtime/python-libs"]
    env = ["HOME=" + str(home), "PYTHONHASHSEED=0", "PYTHONDONTWRITEBYTECODE=1",
           "PYTHONPATH=" + os.pathsep.join(map(str, paths)), "PATH=" + str(home / "runtime/node/bin") + ":/usr/bin:/bin",
           "OPENCLAW_CONFIG_PATH=" + str(home / "config/openclaw.json"),
           "OPENCLAW_STATE_DIR=" + str(home / "data/openclaw-state")]
    command = cmd + ["env", "-i", *env, str(home / "runtime/onnx/bin/python3"), "-B", "-m",
                     "tools.graph_refresh.category_worker", str(home), str(job), key, commit]
    with (src / "factory.log").open("xb") as log:
        for attempt in range(2):
            task = subprocess.run(command, cwd=root, stdout=log, stderr=log)
            if task.returncode == 0:
                break
            if attempt:
                task.check_returncode()
    require(digest(job / "job.json") == digest(src / "job.json")
            and digest(job / "metrics.json") == digest(src / "metrics.json"), "Factory input replaced")
    receipt = read(job / "cat/f14/independent.json")
    path = Path(receipt["manifest"]).with_name("graph.json")
    require(path.parents[4] == job and path.resolve() == path, "Unrelated factory output")
    return pin(path)


def update(site, policy, config, batch, selected, run):
    import category_compare
    import weekly_factory
    from weekly_inputs import pinned
    from .material_update import checked, meaning

    plan, guard = expert_weekly.plan_for(site, batch, registry())
    source = Path(pinned(plan["result"])["parent"])
    require(source.parent == batch.parent and source.name + "-profiles" == batch.name
            and policy == read(config) and not source.is_symlink(), "Invalid weekly source")
    run.mkdir()
    (run / "policy.sha256").write_text(digest(config))
    work = run / "ledger"
    anchors = {}
    for code, keys in selected.items():
        require(shutil.disk_usage(run).free > site["reserve_bytes"], "Insufficient staging space")
        anchor = dict(policy["categories"][code])
        original, *_ = weekly_factory.inputs(dict(plan, category_code=code, anchor=anchor))
        capture = source / code
        rows, report = category_metrics.prepare(site, capture, work / code, pinned(plan["checkpoint"])[code])
        packet = read(batch / code / "review.json")
        require(digest(batch / code / "review.json") == pinned(plan["reports"])[code]["review"]
                and set(report["added"]) <= keys and keys == packet["profiles"].keys()
                and all(rows.get(k) == packet["profiles"][k] for k in keys), "Changed weekly evidence")
        market_only = set(original.snapshot["coverage"]["market_only"]) - keys
        products = {k: v for k, v in rows.items() if k not in market_only}
        src = run / "orders" / code
        control = category_inputs.freeze(site, original, src, products, {k: rows[k] for k in keys})
        approved = Path(original.plan("chain")["facts"]).parents[1]
        # A previously signed but unlisted profile needs a new grant, not another model vote.
        if (original.snapshot["periods"]["weeks"] == read(work / code / "audit.json")["summary"]["weeks"]
                and set(products) == original.snapshot["products"].keys()
                and meaning(checked(approved)[0], keys, include_tags=False)
                == meaning(checked(src / "input")[0], keys, include_tags=False)):
            excluded = sorted(set(anchor.get("factory_only", [])) - set(report["added"]))
            if excluded:
                anchor["factory_only"] = excluded
            else:
                anchor.pop("factory_only", None)
            anchors[code] = anchor
            continue
        category_metrics.factory_metrics(work / code, src)
        cfg = policy["materials"]
        write(src / "job.json", dict(graph=anchor["graph"], control=control, category=code, engine=cfg["engine"]))
        key = "category-" + hash_of([run.parent.name, code, control])[:28]
        anchor["graph"] = factory(cfg, src, policy["commit"], key)
        for name in ("uses", "factory_only"):
            anchor.pop(name, None)
        anchors[code] = anchor
    category_stage.prepare(site, policy, work, run, selected)
    proposed = category_stage.refs(site, run, plan, read(run / "layout.json"))
    targets = {}
    for code, anchor in anchors.items():
        path = run / "compare" / code
        category_compare.compare(dict(proposed, category_code=code, anchor=anchor), path, policy["commit"])
        targets[code] = path
    checked = category_publish.validate(site, policy, plan, run, targets)
    current, latest = expert_weekly.plan_for(site, batch, registry())
    require(current == plan and guard == latest, "Concurrent fact or expert change")
    category_publish.activate(site, config, plan, run, checked, (Path(site["app"]) / "active/app").resolve())
    print("Validated category publication", sorted(targets), registry()["sha256"], flush=True)
