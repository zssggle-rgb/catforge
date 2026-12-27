"""Freeze, detect, route and validate. No live pointer writes."""
from __future__ import annotations

import asyncio
import gc
import hashlib
import json
import logging
import os
import subprocess
from dataclasses import replace
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from tools.metric_graph.evidence import Evidence
from tools.metric_graph.package import compile_files, verify, write_package
from tools.metric_graph.release import audit, changes, current
from tools.metric_graph.sources import configuration, identities, read_extract, require, week
from tools.metric_graph.weekly import observations

from .candidates import impact, profiles, review, verify_review
from .reconcile import reconcile
from .sources import fingerprints, lines, merge_daily, price_scope, read, snapshot


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path.write_text(canonical(value) + "\n")


def bundle(site, code):
    return Path(site["app"]) / "active" / ("" if code == site["primary"] else code)


def mysql(site, days, *, titles=False):
    opts = site["prices"]
    cmd = ["runuser", "-u", opts["user"], "--", "env", "PYTHONPATH=" + opts["libs"], "python3",
           "-B", "-s", "-m", "tools.graph_refresh", "admission-prices" if titles else "prices",
           opts["profile"], opts["env"],
           site["primary"], *days]
    result = subprocess.check_output(cmd, cwd=Path(__file__).resolve().parents[2], timeout=600)
    return [json.loads(line) for line in result.splitlines()]


def seed(site, code, cfg, before, latest):
    base = Path(site["seed"])
    path = base / "input" / code
    old = read_extract(base / "raw" / (code + ".data"), cfg)
    key = fingerprints(old.roster, lines(base / "raw" / (code + ".mat.data")))
    for sku, val in key.items():
        if sku in latest:
            val["positioning"] = latest[sku]["positioning"]
    require(read(path / "audit.json")["summary"] == before, "Seed is not the current release")
    return path, key


def compare_weekly(previous, fresh):
    def controls(rows):
        return {(r["model_code"], r["channel_type"], r["year"], r["week"]): r for r in rows}
    a, b = controls(previous.controls), controls(fresh.controls)
    removed = a.keys() - b.keys()
    delta = [key for key in a.keys() | b.keys() if a.get(key) != b.get(key)]
    return sorted(delta), sorted(removed)


def freeze_weekly(previous, fresh, target, allowed):
    """Only the window and in-scope observations come from the incoming extract."""
    with previous.open("rb") as approved, fresh.open("rb") as incoming, target.open("wb") as out:
        out.write(next(incoming))
        for line in approved:
            if json.loads(line)["kind"] in ("scope", "attributes"):
                out.write(line)
        for line in incoming:
            record = json.loads(line)
            if record["kind"] == "end" or (record["kind"] in ("retail", "control")
                                          and record["row"]["model_code"] in allowed):
                out.write(line)


def _baseline(site, cfg, active, prior, latest):
    before = active["summary"]
    code = cfg.category
    root = Path(site["graph"]) / code
    if prior:
        require(prior["event"] == active["event"], "External graph publication, rebase required")
        src = Path(prior["input"])
        require(digest(src / "semantic.json") == prior["semantic"], "Baseline fingerprint drift")
        baseline = read(src / "semantic.json")
    else:
        src, baseline = seed(site, code, cfg, before, latest)
    old = read_extract(src / "input.jsonl", cfg)
    ev = Evidence.read(src / "pool.ev")
    manifest = read(root / "objects" / before["manifest_digest"] / "manifest.json")
    require(hash_of(manifest) == before["manifest_digest"] and old.digest == manifest["input_sha256"]
            and ev.digest == manifest["supplement_digest"]
            and ev.pool["profiles"].keys() == before["roster"].keys(), "Wrong baseline")
    return src, baseline, old, ev


def _quotes(site, cfg, ev, prices, days):
    selected = [r for r in prices if r["category"] in cfg.facts["category"]["price_labels"]
                and r["model_code"] in ev.pool["profiles"]]
    return merge_daily(ev.daily, selected, days, site["floor"])


def factory_entries(site, code, changes, allowed):
    """A newly listed model may be profiled. It cannot enter the active service grant here."""
    if code not in site.get("material_candidates", []):
        return set()
    return {sku for sku, reasons in changes.items()
            if sku not in allowed and "entered" in reasons and set(reasons) <= {"entered", "eligibility"}}


def prepare_quotes(site, folder, prior, code, through, prices, days):
    """Only the two price feeds may change. Keep the signed week and profile inputs."""
    require(prior and days, "Price refresh requires a checkpoint and a price window")
    cfg = configuration(code)
    active = current(Path(site["graph"]) / code)
    src, baseline, old, ev = _baseline(site, cfg, active, prior, None)
    require(old.weeks[-1] == through == active["summary"]["weeks"][-1], "Stale weekly baseline")
    guard = price_scope(site, cfg)
    blocked = impact(baseline, guard)
    for sku in factory_entries(site, code, blocked, ev.pool["profiles"]):
        del blocked[sku]
    daily, pending, added = _quotes(site, cfg, ev, prices, days)
    folder.mkdir()
    write(folder / "source-changes.json", dict(previous=active["event"], baseline=prior["semantic"],
          checked="scope", incoming=guard, control=blocked))
    report = dict(category=code, previous=active["event"], through=through, roster=len(guard),
                  eligible=None, approved=len(ev.pool["profiles"]), excluded=None, semantic=blocked,
                  pending_profiles={}, profiles_checked=False, weekly=0, lost=0, review=None,
                  sources=digest(folder / "source-changes.json"), daily=added, pending=pending,
                  rows=len(daily), update=bool(added) and not (pending or blocked))
    write(folder / "report.json", report)
    if report["update"]:
        for name in ("input.jsonl", "semantic.json"):
            (folder / name).write_bytes((src / name).read_bytes())
        require(digest(folder / "input.jsonl") == old.digest and
                digest(folder / "semantic.json") == prior["semantic"], "Changed price baseline")
        write(folder / "pool.ev", replace(ev, daily=daily).payload())
    return report


def prepare(site, job, folder, prior, code, through, prices, days, replay=False, *, captured=None):
    cfg = configuration(code)
    active = current(Path(site["graph"]) / code)
    folder.mkdir()
    if captured is None:
        snapshot(site, cfg, through, folder, first=active["summary"]["weeks"][0])
        captured = folder
    else:
        require(job == "profiles" and prior and not (days or prices or replay), "Not a profile-only review")
        require(active["summary"]["weeks"][-1] == through, "Review period is not active")
    raw = read_extract(captured / "raw", cfg)
    require(raw.weeks[-1] == through, "Unexpected captured week")
    material, inv = lines(captured / "material"), lines(captured / "inventory")
    latest = fingerprints(raw.roster, material)
    src, baseline, old, ev = _baseline(site, cfg, active, prior, latest)
    source_changes = impact(baseline, latest)
    valid, gaps = profiles(cfg, raw, material, inv)
    allowed = set(ev.pool["profiles"])
    if prior:
        delta = reconcile(raw.roster, material, baseline, ev.inventory, valid, allowed)
        semantic, pending_profiles = delta.blocked, delta.pending
        for sku in factory_entries(site, code, semantic, allowed):
            if sku in valid:
                pending_profiles[sku] = semantic.pop(sku)
            elif sku in gaps and gaps[sku] in ("empty_claim_fields", "no_source_row"):
                del semantic[sku]
        write(folder / "source-changes.json", dict(previous=active["event"], baseline=prior["semantic"],
              incoming=latest, control=source_changes, references=delta.references))
    else:
        # No independently sealed checkpoint yet. Keep first publication strict.
        semantic, pending_profiles = source_changes, {}
        for sku in allowed ^ valid.keys():
            semantic.setdefault(sku, ["eligibility"])
    if replay:
        semantic.update({s: ["historical_entry"] for s in active["summary"]["domain"]["missing"]})
    target = folder / "input.jsonl"
    # A missing previously published observation blocks even a daily-only release.
    weekly, removed = [], []
    if not semantic:
        observed, removed = compare_weekly(old, raw)
    if not semantic and job in ("weekly", "history"):
        weekly = [key for key in observed if key[0] in allowed]
        freeze_weekly(src / "input.jsonl", folder / "raw", target, allowed)
        require(compare_weekly(old, read_extract(target, cfg)) == (weekly, removed),
                "Changed weekly observation scope")
        require({(week(r["year"], r["week"]), r["channel_type"]) for r in raw.controls}
                == {(label, ch) for label in raw.weeks for ch in site["channels"]},
                "Missing week or unexpected channel")
    changed = {s: list(reasons) for s, reasons in {**pending_profiles, **semantic}.items()}
    for sku in {key[0] for key in weekly}:
        changed.setdefault(sku, []).append("retail")
    if changed:
        market = Path(site["markets"][code])
        require(digest(market) == ev.domain["segmentation"]["config_sha256"], "Changed market criteria")
        choices = read(bundle(site, code) / "own-choices.json")
        edges = choices["edges"] + choices.get("peer_increment", {}).get("edges", [])
        packet = review(cfg, raw, valid, gaps, changed, ev.domain, read(market),
                        site["overrides"].get(code, []), ev.domain["ranks"] + edges)
        verify_review(packet, valid)
        write(folder / "review.json", packet)
    daily, pending, added = _quotes(site, cfg, ev, prices, days)
    update = bool(added or weekly) and not (semantic or removed or pending)
    report = dict(category=code, previous=active["event"], through=through, roster=len(latest),
                  eligible=len(valid), approved=len(allowed), excluded=gaps, semantic=semantic,
                  pending_profiles=pending_profiles, weekly=len(weekly),
                  changed_weeks=sorted({week(year, number) for _, _, year, number in weekly}),
                  sources=digest(folder / "source-changes.json") if prior else None,
                  lost=len(removed), daily=added, pending=pending, rows=len(daily), update=update,
                  review=digest(folder / "review.json") if changed else None)
    write(folder / "report.json", report)
    if update:
        if not weekly:
            target.write_bytes((src / "input.jsonl").read_bytes())
        else:
            current_rows = {r["model_code"]: r for r in inv}
            inventory = [dict(r, **{k: current_rows[r["model_code"]][k]
                                    for k in ("through", "observed", "positive")}) for r in ev.inventory]
            ev.pool["summary"].update(origin_sha256=digest(target), inventory_sha256=hash_of(inventory))
            ev = replace(ev, inventory=inventory)
        write(folder / "pool.ev", replace(ev, daily=daily).payload())
        # Only an independent profile approval can advance the reference fingerprints.
        write(folder / "semantic.json", baseline if prior else latest)
    elif not prior and not semantic:
        write(folder / "semantic.json", latest)
        for name in ("pool.ev", "input.jsonl"):
            (folder / name).write_bytes((src / name).read_bytes())
    return report


async def capture(site, cfg, frozen):
    """Replay three real calls against the installed reader projected onto the candidate ledger."""
    from catforge_gtm.cli import application
    from catforge_gtm.release import load_release
    from catforge_gtm.retail import MetricWeekly
    from tools.metric_graph.sdk_replay import (ENDPOINT, IMPACT, PAIR, SINGLE, ClientSession,
                                               httpx, streamable_http_client)
    code = cfg.category
    directory = bundle(site, code)
    snap = load_release(directory / "release.json")
    raw = read(directory / "metric-weekly.json")
    nodes, _, _ = observations(cfg, frozen, identities(frozen))
    allowed = {r["model_code"] for r in raw["roster"]}
    projected = [n for n in nodes if n["data"]["model_code"] in allowed]
    wd = hashlib.sha256("".join(canonical(r) + "\n" for r in nodes).encode()).hexdigest()
    proof = dict(current=digest(directory / "release.json"), input=frozen.digest, weekly=wd, category=code)
    edition = dict(version=hash_of(proof), release_sha256=hash_of([proof]), weekly_sha256=wd,
                   input_sha256=frozen.digest, weeks=frozen.weeks)
    metrics = MetricWeekly.model_validate(dict(raw, nodes=projected, edition=edition))
    metrics.bind(snap.catalog, snap.scope)
    snap = replace(snap, weekly_edition=metrics.edition)
    key = os.urandom(24).hex()
    app = application(snap, key)
    old = read(Path(site["seed"]) / "input" / code / "sdk.json")["results"][PAIR]
    a, b = (old[k]["identity"]["sku"] for k in ("own", "other"))
    results = {}
    async def local(scope, receive, send):
        # A finite in-process snapshot has no asynchronous notifications.
        if scope["method"] == "GET":
            await send(dict(type="http.response.start", status=405, headers=[]))
            await send(dict(type="http.response.body", body=b""))
        else:
            await app(scope, receive, send)

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=local),
                                     headers={"Authorization": "Bearer " + key}) as http:
            async with streamable_http_client("http://127.0.0.1:8765" + ENDPOINT, http_client=http) as streams:
                async with ClientSession(*streams[:2]) as session:
                    await session.initialize()
                    tools = [t.model_dump(mode="json", by_alias=True, exclude_none=True)
                             for t in (await session.list_tools()).tools]
                    for name, params in [(SINGLE, dict(own=a)), (PAIR, dict(own=a, competitor=b)),
                                         (IMPACT, dict(competitor=b))]:
                        result = await session.call_tool(name, params)
                        require(not result.isError and result.structuredContent and
                                result.structuredContent["status"] in ("partial", "ok"), "SDK probe failed")
                        results[name] = result.structuredContent
    return dict(tools=tools, results=results, scope=results[SINGLE]["scope"], version=results[SINGLE]["version"],
                source=results[SINGLE]["source"], revision=site["revision"], input_sha256=frozen.digest,
                phase="joint_input_check")


def build(site, folder, *, additions=(), reassigned=()):
    cfg = configuration(folder.name)
    logging.disable(logging.INFO)
    old = current(Path(site["graph"]) / folder.name)
    require(read(folder / "report.json")["previous"] == old["event"], "Changed before build")
    frozen = read_extract(folder / "input.jsonl", cfg)
    ev = Evidence.read(folder / "pool.ev")
    receipt = asyncio.run(capture(site, cfg, frozen))
    write(folder / "sdk.json", receipt)
    output = folder / "graph"
    write_package(output, compile_files(cfg, frozen, receipt, ev))
    gc.collect()
    result = verify(output, cfg, frozen, receipt, ev)
    summary = audit(result, frozen, read(output / "evidence.json"))
    delta = changes(old["summary"], summary)
    require(not delta["removed"] and delta["flags"] == sorted(reassigned) and delta["added"] == sorted(additions)
            and not summary["missing"]
            and not summary["no_units"] and not summary["weekly"]["quarantined"], "Incomplete graph")
    require(all(r["status"] == "capture_checked" for r in read(output / "tools.json"))
            and all(r["units"] is not None and r["revenue"] is not None for r in result[3]),
            "Unverified ledger or tool")
    require(len({(r["week"], r["channel"]) for r in result[3]}) == 2 * len(frozen.weeks),
            "Missing weekly channel")
    write(folder / "audit.json", dict(summary=summary, previous=old["event"], changes=delta,
                                     audit_sha256=hash_of(summary)))
    return summary["weekly"]
