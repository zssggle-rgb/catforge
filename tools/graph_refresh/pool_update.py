"""Daily direct price admission under the routine refresh lock."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import shutil
import subprocess
import sys

from tools.fact_graph.review import hash_of
from tools.metric_graph.release import current
from tools.metric_graph.sources import configuration, require
from . import admission, admission_store, category_inputs, category_metrics, category_publish
from . import category_route, category_stage, expert_weekly
from .engine import digest, write
from .expert_switch import registry
from .release import atomic
from .sources import lines, read, snapshot


def launch(config, authority, routine, stamp):
    args = [sys.executable, "-B", "-s", "-m", "tools.graph_refresh.pool_update",
            config, authority, routine, stamp]
    subprocess.run(args, cwd=expert_weekly.ROOT, env=expert_weekly.environment(), check=True)
    return read(routine / "admission-summary.json")


def authorize(site, policy):
    cfg = policy["admission"]
    cats = policy["categories"].keys()
    require(site["publish"] and policy["scope"] == "weekly_experts" and cfg["reference"].strip()
            and cfg["scope"] in ("direct_checker_competitors", "direct_priced_models")
            and cfg["review_status"] == "approved"
            and set(cfg["categories"]) == cats == site["markets"].keys()
            and policy["commit"] == (expert_weekly.ROOT / "SOURCE_COMMIT").read_text().strip(),
            "Admission policy does not match installation")


def verify_inputs(work, decisions, rows):
    # Existing profiles keep their signed fact rows. A changed business field must
    # pass through the normal material pipeline first, never a roster-only change.
    for item in lines(work / "input/core.jsonl"):
        row = item["row"]
        sku = row["model_code"]
        if sku not in rows:
            continue
        product = rows[sku]
        profile = product["profile"]
        if sku in decisions:
            require(profile["row_id"] == decisions[sku]["source_row"], "Changed admission source")
        if item["input"] == "sku_attributes":
            require(all(row[k] == v for k, v in profile["attributes"].items()), "Changed parameter")
        elif item["input"] == "sku_selling_points":
            values = {x["slot"]: x for x in product["positioning"] + profile["claims"]}
            for n in range(1, 14):
                for key, attr in (("title", "title"), ("desc", "description")):
                    old = row.get(f"slot{n}_{key}")
                    new = values.get(n, {}).get(attr)
                    require(old == new or (old in ("", "-", None) and new in ("", "-", None)),
                            "Changed selling point or positioning")


def order(site, policy, plan, batch, run, code, additions, prices, decisions):
    import weekly_factory
    from weekly_inputs import pinned

    require(shutil.disk_usage(run).free > site["reserve_bytes"], "Insufficient staging space")
    anchor = dict(policy["categories"][code])
    original, *_ = weekly_factory.inputs(dict(plan, category_code=code, anchor=anchor))
    weeks = pinned(plan["categories"][code]["metric"])["weeks"]
    folder = batch / "captures" / code
    folder.mkdir(parents=True)
    moved = {r["model_code"] for r in additions if r["model_code"] not in decisions}
    snapshot(site, configuration(code), weeks[-1], folder, first=weeks[0], additions=additions, reassigned=moved)
    write(folder / "add.json", additions)
    work = batch / "ledger" / code
    rows, report = category_metrics.prepare(site, folder, work, pinned(plan["checkpoint"])[code],
                                            prices=prices, reassigned=moved)
    keys = {r["model_code"] for r in additions}
    require(set(report["added"]) == keys - moved, "Admitted roster differs from shadow pool")
    for member in additions:
        row = rows[member["model_code"]]
        require((row["brand"], row["model"], row["own"], row["in_pool"]) ==
                (member["brand_name"], member["model_name"], member["own"], member["in_pool"]),
                "Unexpected membership or brand during build")
    dest = batch / "orders" / code
    products = {k: v for k, v in rows.items() if k not in original.snapshot["coverage"]["market_only"]}
    control = category_inputs.freeze(site, original, dest, products, {k: rows[k] for k in keys})
    verify_inputs(dest, decisions, products)
    category_metrics.factory_metrics(work, dest)
    cfg = policy["materials"]
    write(dest / "job.json", dict(graph=anchor["graph"], control=control, category=code, engine=cfg["engine"]))
    key = "category-" + hash_of([batch.name, code, control])[:28]
    return category_route.factory(cfg, dest, policy["commit"], key)


def compare(site, policy, plan, run, code, graph):
    import category_compare

    proposed = category_stage.refs(site, run, plan, read(run / "layout.json"))
    anchor = dict(policy["categories"][code], graph=graph)
    for name in ("uses", "factory_only"):
        anchor.pop(name, None)
    target = run / "compare" / code
    category_compare.compare(dict(proposed, category_code=code, anchor=anchor), target, policy["commit"])
    return target


def publish(site, policy, config, plan, guard, batch, run, targets, journal, links=None):
    checked = category_publish.validate(site, policy, plan, run, targets)
    current_plan, latest = expert_weekly.plan_for(site, batch, registry())
    require(current_plan == plan and latest == guard, "Concurrent graph update")
    authorize(site, checked[1])
    category_publish.activate(site, config, plan, run, checked, (Path(site["app"]) / "active/app").resolve(),
                              links, admission=journal)


def verify_configurations(policy, ref):
    """Run even when the current price batch has no eligible admissions."""
    import field_audit
    import field_config
    from intake import read as checked
    from recompute_evidence import Frozen

    results = {}
    entries = checked(Path(ref["path"]), ref["sha256"])["entries"]
    for row in entries:
        code = row["category_code"]
        if code not in field_config.RULES:
            continue
        source = policy["categories"][code]["graph"]
        frozen = Frozen(Path(source["path"]), source["sha256"])
        path = Path(row["pack"]["path"])
        manifest = checked(path, row["pack"]["sha256"])
        fields, peers = [checked(path.with_name(name), manifest["files"][name])
                         for name in ("purposes.json", "peers.json")]
        require(frozen.scope == fields["scope"] == peers["scope"] and fields["scope"]["category_code"] == code,
                "Installed purposes and peer sources disagree")
        results[code] = dict(field_audit.check_published(fields, peers["nodes"], frozen.originals()),
                             edition=row["edition"], pack=row["pack"]["sha256"])
    require(results.keys() == field_config.RULES.keys() & policy["categories"].keys(),
            "Missing category in daily configuration audit")
    return dict(registry=ref, categories=results)


def daily(site, config, routine, stamp):
    policy = read(config)
    authorize(site, policy)
    state = Path(site["state"])
    require(routine.parent == state and routine.resolve() == routine, "Invalid routine path")
    batch = state / (routine.name + "-admission")
    batch.mkdir()
    from .boards import build
    build(site, config, initial=True, publish=True)
    write(batch / "configuration-review.json", verify_configurations(policy, registry()))
    from .product_board import daily_check
    write(batch / "board-review.json", daily_check(registry(), policy["categories"], state))
    day = stamp.date() - timedelta(days=1)
    through, = {current(Path(site["graph"]) / c)["summary"]["weeks"][-1] for c in site["markets"]}
    listings = read(routine / "checker-input.json")
    window = [(day - timedelta(days=i)).isoformat() for i in reversed(range(7))]
    require(all({r["day"] for r in listings if r["source"] == feed} >= set(window)
                for feed in ("checker", "market_order")), "Incomplete admission price coverage")
    before, decisions = admission.screen(site, listings, day, through, {})
    src = batch / ("price-admission-" + stamp.strftime("%Y%m%d") + ".json")
    write(src, dict(project_id=configuration(site["primary"]).project, through=through, days=window,
                    decisions=decisions, program=policy["commit"], approval=policy["admission"]["reference"]))
    selected = admission_store.additions(before, decisions, src, stamp, window[0], window[-1],
                                         allow_own=policy["admission"]["scope"] == "direct_priced_models")
    summary = dict(batch=str(batch), source=digest(src), checked=len(decisions),
                   admitted={c: sum(r["model_code"] in decisions for r in rows) for c, rows in selected.items()},
                   reassigned=sorted(r["model_code"] for rows in selected.values() for r in rows
                                     if r["model_code"] not in decisions))
    write(batch / "reports.json", summary)
    write(batch / "result.json", dict(job="admission", parent=str(routine), through=through, source=digest(src)))
    if selected:
        plan, guard = expert_weekly.plan_for(site, batch, registry())
        run = batch / ("joint-" + batch.name)
        run.mkdir()
        (run / "policy.sha256").write_text(digest(config))
        prices = [{k: v for k, v in r.items() if k != "title"} for r in listings if r["day"] in window]
        graphs = {c: order(site, policy, plan, batch, run, c, rows, prices, decisions)
                  for c, rows in selected.items()}
        category_stage.prepare(site, policy, batch / "ledger", run, selected)
        targets = {c: compare(site, policy, plan, run, c, graph) for c, graph in graphs.items()}
        require(admission.screen(site, listings, day, through, {}, scope=set(decisions)) == (before, decisions),
                "Pool or admission evidence changed during construction")
        journal = dict(before=before, rows=[r for rows in selected.values() for r in rows], source=str(src))
        publish(site, policy, config, plan, guard, batch, run, targets, journal)
        summary.update(status="published", registry=registry()["sha256"])
    else:
        summary["status"] = "unchanged"
    write(routine / "admission-summary.json", summary)
    if policy["admission"]["scope"] == "direct_priced_models":
        from .admission_source import pool
        record = dict(source=dict(path=str(src), sha256=summary["source"]), registry=registry(),
                      roster=hash_of(pool(site)), program=policy["commit"], summary=summary)
        atomic(state / "admission-current.json", record)


if __name__ == "__main__":
    os.umask(0o077)
    live, rules, folder, start = sys.argv[1:]
    settings = read(live)
    settings["revision"] = (Path(settings["app"]) / "active/app/SOURCE_COMMIT").read_text().strip()
    daily(settings, Path(rules), Path(folder), datetime.fromisoformat(start))
