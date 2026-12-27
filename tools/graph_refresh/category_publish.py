"""Publish one checked roster, metric ledger and expert edition, or restore all previous pointers."""
import asyncio
import copy
import grp
import os
from pathlib import Path

from tools.metric_graph.sources import require
from . import category_stage, expert_switch as switch, expert_weekly, release
from .engine import digest
from .sources import read


def accepted(plan, code, target, old_anchor):
    import expert_pack
    import weekly_accept
    import recompute_evidence
    from run import fingerprint
    from weekly_inputs import pinned

    order = read(target / "plan.json")
    anchor = order["anchor"]
    require(order == dict(plan, category_code=code, anchor=anchor), "Changed release plan")
    out = target / "accepted"
    checksum = digest(out / "pack/manifest.json")
    claim = expert_pack.verify(out / "pack", checksum)
    receipt = read(out / "acceptance.json")
    item, = (r for r in pinned(plan["registry"])["entries"] if r["category_code"] == code)
    ref = anchor["graph"]
    frozen = recompute_evidence.Frozen(Path(ref["path"]), ref["sha256"])
    metric = pinned(order["categories"][code]["metric"])
    require(receipt["schema"] == "category-acceptance-v1"
            and digest(out / "acceptance.json") == claim["acceptance_sha256"]
            and receipt["event"] == metric["event"] and receipt["through"] == metric["weeks"][-1]
            and receipt["edition"] == claim["edition"] and receipt["previous"] == item["edition"]
            and receipt["plan"] == fingerprint(order) and receipt["source"] == frozen.pin == claim["source_sha256"]
            and receipt["scope"] == frozen.scope and claim["category_code"] == code
            and claim["project_id"] == item["project_id"] and not item.get("review"), "Wrong acceptance")
    for mode, key in (("incremental", "incremental"), ("full", "control")):
        row = weekly_accept.validate(target / mode, receipt[key], mode, order, frozen.pin, frozen.snapshot["edition"])
        require(row["files"] == receipt["layers"] and row["checks"] == receipt["checks"], "Replay diverged")
    if ref != old_anchor["graph"]:
        require(not anchor.get("uses"), "Stale use audit")
        verify_origin(Path(ref["path"]), old_anchor["graph"], metric, code)
    return dict(anchor, initial=checksum), (out, checksum)


def verify_origin(graph, prior, metric, code):
    from category_flow import STAGES
    from .material_factory import checked, stamp
    root = graph.parents[4]
    cfg = read(root / "job.json")
    proof = read(root / "facts-check.json")
    cert = read(root / "metrics.json")
    require(root.name == cfg["category"] == code and cfg["graph"] == prior
            and cfg["control"] == digest(root / "facts-check.json")
            and stamp(checked(root / "input")) == proof["checksums"]
            and digest(root / "input/facts/manifest.json") == proof["control"]
            and cert["source_sha256"] == metric["input_sha256"] and cert["weeks"] == metric["weeks"]
            and all(digest(root / name) == pin for name, pin in cert["files"].items()),
            "Factory and metric evidence do not match")
    for stage in STAGES:
        folder = root / "cat" / stage
        decision = read(folder / "independent.json")
        manifest = Path(decision["manifest"])
        require(manifest.parents[2] == folder and digest(manifest) == decision["sha256"], "Stale factory result")
        if stage == "f0":
            require(set(read(manifest)["accepted"]) == set(proof["products"]), "SKU coverage differs")
            continue
        require(decision["decision"] == "pass" and decision["checks"] and all(decision["checks"].values())
                and digest(Path(decision["ack"])) == decision["ack_sha256"]
                and all(digest(manifest.with_name(k + ".json")) == v
                        for k, v in decision["validated_files"].items()), "Incomplete category review")
    require(graph == manifest.with_name("graph.json"), "Snapshot path mismatch")


def install(site, tx, run, app):
    root = Path(site["graph"])
    gid = grp.getgrnam(site["prices"]["user"]).gr_gid
    after = tx["after"]
    for code in tx["codes"]:
        path = run / "stage" / code
        record = release.current(path)
        event = after["events"][code]
        require(record["event"] == event and record["previous"] == tx["before"]["events"][code],
                "Metric release changed")
        for name in ("objects/" + record["summary"]["manifest_digest"], "history/" + event,
                     "verified-" + event + ".json"):
            release.install(path / name, root / code / name, None if name.startswith("history") else gid)
    release.install(run / "stage/choices", (root / "own-choices" / after["choices"]).parent, gid)
    bundle = Path(site["app"]) / "bundles" / ("category-" + run.name)
    release.install(run / "bundle", bundle, grp.getgrnam(switch.UNITS[0]).gr_gid)
    require(app.is_dir() and app.parent == Path(site["app"]) / "releases"
            and (app / "SOURCE_COMMIT").read_text().strip() == app.name, "Unpinned reader")
    (bundle / "app").symlink_to(app)
    after["bundle"] = str(bundle)


def validate(site, policy, plan, run, targets):
    from weekly_factory import inputs
    from catforge_gtm.release import load_collection
    from weekly_inputs import pinned
    tx = read(run / "layout.json")
    require(set(tx["codes"]) == targets.keys() and targets, "Missing category comparisons")
    proposed = category_stage.refs(site, run, plan, tx)
    updated = copy.deepcopy(policy)
    packages = {}
    index = pinned(plan["registry"])
    for code, target in targets.items():
        cfg, packages[code] = accepted(proposed, code, target, policy["categories"][code])
        updated["categories"][code] = cfg
        row, = (v for v in index["entries"] if v["category_code"] == code)
        out, sha = packages[code]
        row.update(pack=switch.pin(out / "pack/manifest.json"), edition=read(out / "acceptance.json")["edition"])
        if row.get("board"):
            from .product_board import prepare
            evidence = Path(tx["after"]["checkpoint"][code]["input"])
            moves = read(evidence / "audit.json")["changes"]["flags"]
            row["board"] = prepare(site, proposed, row, cfg, run, reassigned=moves)
    tmp = run / "candidate.json"
    release.atomic(tmp, index)
    proposed.update(registry=switch.pin(tmp))
    require(load_collection(run / "bundle/release.json").keys() == site["markets"].keys(), "Collection mismatch")
    for code in targets:
        inputs(dict(proposed, category_code=code, anchor=updated["categories"][code]))
        require(not expert_weekly.check_window(dict(proposed, category_code=code,
                anchor=updated["categories"][code]), "same_window"), "New weekly baseline mismatch")
    expected = expert_weekly.preflight(proposed, proposed["registry"], updated["categories"])
    for code in targets:
        path = Path(proposed["categories"][code]["release"]["path"]).parent
        roster = {p["model_code"]: p for p in read(path / "metric-weekly.json")["roster"]}
        prior = pinned(plan["categories"][code]["release"])["grant"]
        keys = roster.keys() - set(prior["own"] + prior["competitors"])
        graph = updated["categories"][code]["graph"]
        if graph != policy["categories"][code]["graph"]:
            keys.update(read(Path(graph["path"]).parents[4] / "facts-check.json")["changed"])
        expected[code]["members"] = {sku: {k: roster[sku][k] for k in
                ("brand_name", "model_name", "own", "in_pool")} for sku in sorted(keys)}
    release.atomic(run / "preflight.json", expected)
    return tx, updated, packages, expected


def apply(site, tx, key, gid):
    config = tx["config"]
    record = tx[key]
    root = Path(site["app"])
    for link, dest in tx["links"][key].items():
        release.link(Path(link), dest)
    release.atomic(Path(config), tx["policies"][key])
    release.point(site, record, gid)
    release.link(root / "previous", tx["previous"][key])
    release.link(root / "active", record["bundle"])
    switch.write_options(switch.units(), tx["units"][key])
    switch.restart()
    switch.ready(tx["registries"][key])
    require(release.layout(site) == {k: v for k, v in record.items() if k != "checkpoint"}
            and read(config) == tx["policies"][key], "Joint pointer mismatch")


def activate(site, config, plan, run, checked, app, links=None, *, admission=None):
    tx, policy, packages, expected = checked
    before = tx["before"]
    old = plan["registry"]
    prior_policy = read(config)
    state = Path(site["state"])
    root = Path(site["app"])
    gid = grp.getgrnam(site["prices"]["user"]).gr_gid
    transaction = state / "category-transaction.json"
    with release.locked(site), switch.deployment_lock(site):
        require(site["publish"] and all(not (state / name).exists() for name in
                ("transaction.json", "expert-transaction.json", transaction.name))
                and switch.registry() == old and tx == read(run / "layout.json")
                and dict(release.layout(site), checkpoint=read(state / "checkpoint.json")) == before
                and digest(config) == (run / "policy.sha256").read_text().strip()
                and prior_policy["endpoints"] == policy["endpoints"], "Unsettled publication or changed sources")
        boards = {r["category_code"]: r["board"] for r in read(run / "candidate.json")["entries"]
                  if r.get("board") and r["category_code"] in packages}
        new = switch.install_candidate(site, old, packages, run, boards=boards)
        install(site, tx, run, app)
        body = (f"[Service]\nEnvironment={switch.KEY}={new['path']}\n"
                f"Environment={switch.KEY}_SHA256={new['sha256']}\n")
        files = switch.units()
        links = links or {}
        tx.update(path=str(run), config=str(config), policies=dict(before=prior_policy, after=policy),
                  units=dict(before=[p.read_text() if p.exists() else None for p in files], after=[body] * len(files)),
                  previous=dict(before=os.readlink(root / "previous"), after=before["bundle"]),
                  links=dict(before={str(k): os.readlink(k) for k in links}, after={str(k): str(v) for k, v in links.items()}),
                  registries=dict(before=old, after=new))
        if admission:
            from . import admission_store
            admission_store.verify(admission["rows"], expected)
            journal = run / "admission.json"
            release.atomic(journal, admission)
            tx["admission"] = switch.pin(journal)
        release.atomic(transaction, tx)
        switching = False
        try:
            if admission:
                admission_store.change(site, journal, tx["admission"]["sha256"])
            switching = True
            apply(site, tx, "after", gid)
            tested = asyncio.run(switch.both(policy["endpoints"], expected))
            require(switch.registry() == new, "Concurrent reader release")
            release.atomic(run / "live.json", dict(checked=expected, readers=tested, registry=new))
            transaction.rename(run / "switched.json")
        except BaseException:
            if admission:
                admission_store.change(site, journal, tx["admission"]["sha256"], reverse=True)
            if switching:
                apply(site, tx, "before", gid)
            transaction.rename(run / "restored.json")
            raise
