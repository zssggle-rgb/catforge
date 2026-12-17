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
from tools.metric_graph.sources import configuration, identities, read_extract, require
from tools.metric_graph.weekly import observations

from .candidates import impact, profiles, review, verify_review
from .sources import fingerprints, lines, merge_daily, read, snapshot


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write(path, value):
    path.write_text(canonical(value) + "\n")


def bundle(site, code):
    return Path(site["app"]) / "active" / ("" if code == site["primary"] else code)


def mysql(site, days):
    opts = site["prices"]
    cmd = ["runuser", "-u", opts["user"], "--", "env", "PYTHONPATH=" + opts["libs"], "python3",
           "-B", "-s", "-m", "tools.graph_refresh", "prices", opts["profile"], opts["env"],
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


def prepare(site, job, folder, prior, code, through, prices, days, replay=False):
    cfg = configuration(code)
    root = Path(site["graph"]) / code
    active = current(root)
    before = active["summary"]
    folder.mkdir()
    snapshot(site, cfg, through, folder)
    raw = read_extract(folder / "raw", cfg)
    material, inv = lines(folder / "material"), lines(folder / "inventory")
    latest = fingerprints(raw.roster, material)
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
    semantic = impact(baseline, latest)
    valid, gaps = profiles(cfg, raw, material, inv)
    allowed = set(ev.pool["profiles"])
    for sku in allowed ^ valid.keys():
        semantic.setdefault(sku, ["eligibility"])
    if replay:
        semantic.update({s: ["historical_entry"] for s in before["domain"]["missing"]})
    target = folder / "input.jsonl"
    with (folder / "raw").open("rb") as infile, target.open("wb") as out:
        for line in infile:
            record = json.loads(line)
            if record["kind"] in ("header", "end") or record["row"]["model_code"] in allowed:
                out.write(line)
    # A disappearing model needs review even if the remaining retail facts reconcile.
    weekly, removed = ([], []) if semantic else compare_weekly(old, read_extract(target, cfg))
    if not semantic and job in ("weekly", "history"):
        require({(int(r["week"]), r["channel_type"]) for r in raw.controls}
                == {(i, ch) for i in range(1, len(raw.weeks) + 1) for ch in site["channels"]},
                "Missing week or unexpected channel")
    if weekly and job in ("weekly", "history"):
        changed = {s: ["retail"] for s, _, _, _ in weekly}
    else:
        changed = {}
    changed.update(semantic)
    if changed:
        market = Path(site["markets"][code])
        require(digest(market) == ev.domain["segmentation"]["config_sha256"], "Changed market criteria")
        choices = read(bundle(site, code) / "own-choices.json")
        edges = choices["edges"] + choices.get("peer_increment", {}).get("edges", [])
        packet = review(cfg, raw, valid, gaps, changed, ev.domain, read(market),
                        site["overrides"].get(code, []), ev.domain["ranks"] + edges)
        verify_review(packet, valid)
        write(folder / "review.json", packet)
    selected = [r for r in prices if r["category"] in cfg.facts["category"]["price_labels"]
                and r["model_code"] in allowed]
    daily, pending, added = merge_daily(ev.daily, selected, days, site["floor"])
    update = bool(added or changed) and not (semantic or removed or pending)
    report = dict(category=code, previous=active["event"], through=through, roster=len(latest),
                  eligible=len(valid), excluded=gaps, semantic=semantic, weekly=len(weekly),
                  lost=len(removed), daily=added, pending=pending, rows=len(daily), update=update,
                  review=digest(folder / "review.json") if changed else None)
    write(folder / "report.json", report)
    if update:
        if not weekly:
            target.write_bytes((src / "input.jsonl").read_bytes())
        else:
            ev.pool["summary"].update(origin_sha256=raw.digest, inventory_sha256=hash_of(inv))
            ev = replace(ev, inventory=[r for r in inv if r["model_code"] in allowed])
        write(folder / "pool.ev", replace(ev, daily=daily).payload())
        write(folder / "semantic.json", latest)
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


def build(site, folder):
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
    require(not any(delta[k] for k in ("removed", "flags", "added")) and not summary["missing"]
            and not summary["no_units"] and not summary["weekly"]["quarantined"], "Incomplete graph")
    require(all(r["status"] == "capture_checked" for r in read(output / "tools.json"))
            and all(r["units"] is not None and r["revenue"] is not None for r in result[3]),
            "Unverified ledger or tool")
    require(len({(r["week"], r["channel"]) for r in result[3]}) == 2 * len(frozen.weeks),
            "Missing weekly channel")
    write(folder / "audit.json", dict(summary=summary, previous=old["event"], changes=delta,
                                     audit_sha256=hash_of(summary)))
    return summary["weekly"]
