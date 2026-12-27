"""Contrast an updated category with a clean rebuild under identical reviewed model decisions."""
from pathlib import Path

import chain_stages
import field_config
import recompute_evidence as replay
import snapshot_sources
import wash_capacity
import weekly_accept
import weekly_factory
import weekly_replay
import weekly_scope
from intake import read, require
from run import digest, fingerprint, write_state
from weekly_inputs import pinned


def compare(plan, target, commit):
    code = plan["category_code"]
    selected = plan["anchor"]
    ref = selected["graph"]
    frozen = replay.Frozen(Path(ref["path"]), ref["sha256"])
    snapshot_sources.recheck(frozen.assets)
    entry, = (v for v in pinned(plan["registry"])["entries"] if v["category_code"] == code)
    cert = pinned(plan["categories"][code]["metric"])
    require(entry["project_id"] == frozen.scope["project_id"] and frozen.scope["category_code"] == code
            and cert["weeks"] == frozen.snapshot["periods"]["weeks"] and not entry.get("review"),
            "Factory edition, project or window changed")
    data, previous = weekly_replay.baseline(frozen)
    allowed, rows = weekly_scope.scoped(plan, data["roster"])
    require(weekly_replay.indexed([r for r in data["weekly"] if r["model_code"] in allowed])
            == weekly_replay.indexed(rows), "Factory sales differ from full certified release")
    market = data["config"]["market"]
    replay.project_evidence(data, market)
    wash_capacity.apply_review(data, selected)
    if "uses" in selected:
        use = selected["uses"]
        replay.apply_use_audit(data, (use["path"], use["sha256"], use["original"]),
                               Path(frozen.plan("chain")["facts"]).parents[1] / "field-dictionary.json")
    field_config.enable(data)
    target.mkdir(parents=True)
    write_state(target / "plan.json", plan)
    stats = dict(groups=len(rows), quarantined=0)
    outputs = []
    for mode in ("incremental", "full"):
        result = (chain_stages.refresh_relations(data, previous)[0] if mode == "incremental"
                  else weekly_replay.rebuild(data))
        folder = target / mode
        pin = weekly_factory.derive(plan, folder, mode, frozen, frozen.snapshot, data, result, rows, stats)
        record = weekly_accept.validate(folder, pin, mode, plan, frozen.pin, frozen.snapshot["edition"])
        graph, paths, checks = weekly_accept.assemble(plan, frozen, frozen.snapshot, folder, record, cert)
        outputs.append((graph, paths, checks, record, pin))
    graph, paths, checks, a, left = outputs[0]
    control, _, other, b, right = outputs[1]
    require(graph == control and checks == other and a["files"] == b["files"] and a["checks"] == b["checks"]
            and graph["products"].keys() == frozen.snapshot["products"].keys()
            and all(graph["products"][k]["source"] == v["source"] for k, v in frozen.snapshot["products"].items()),
            "Full category replay differs")
    support = graph["assets"]["raw_metrics"]["files"].get("factory_weekly")
    if support:
        dest = weekly_scope.support_path(plan, support)
        if not dest.exists():
            write_state(dest, read(target / "incremental/factory-weekly.json", support))
        require(not dest.is_symlink() and digest(dest) == support, "Changed private sales")
    receipt = dict(schema="category-acceptance-v1", scope=frozen.scope, commit=commit, edition=graph["edition"],
                   previous=entry["edition"], event=cert["event"], plan=fingerprint(plan), incremental=left,
                   control=right, snapshot=checks, through=cert["weeks"][-1], checker=digest(Path(__file__)),
                   checks=a["checks"], source=frozen.pin, layers=a["files"])
    snapshot_sources.recheck(frozen.assets)
    out = target / "accepted"
    return out, weekly_accept.emit(frozen, graph, paths, receipt, commit, out)
