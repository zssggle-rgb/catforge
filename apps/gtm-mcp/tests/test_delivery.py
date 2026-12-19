"""Export a synthetic approved publication, load it back, exercise the same SDK client as the service probe."""

import asyncio
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from types import SimpleNamespace

import httpx
import pytest
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from catforge_gtm.cli import application
from catforge_gtm.catalog import canonical_hash
from catforge_gtm.products import PairRequest, compare
from catforge_gtm.release import load_release
from ops import client, export
from test_choices import bundle
from test_knowledge import bundle as knowledge_bundle
from test_release import release, save


def fixture(file):
    bundle(file, ("AX",))
    config = json.loads(file.read_bytes())
    scope = config["scope"]
    root = file.parent
    category = scope["category_code"]
    save(root / "excel-scope.json", {"anchors": ["A", "B"], "candidates": ["X"]})
    digest = hashlib.sha256((root / "excel-scope.json").read_bytes()).hexdigest()
    manifest = export.read(root / "manifest.json")
    item = dict(work=str(root), package=str(root), scope=manifest["scope"], brain_id=scope["instance"])
    index = root / "index.json"
    save(index, dict(status="verified", published=True, coverage_met=True, categories={category: item}))
    proof = export.read(root / "verified.json")
    save(root / (category + "-verify.json"), proof)
    pointers = {proof["current_entry"]: export.read(root / "choice.json"),
                next(iter(manifest["upstream"])): export.read(root / "support.json")}
    plan = dict(index=str(index), category=category, instance=scope["instance"], source=scope["source_id"],
                project=scope["project_id"], scope_sha256=digest, board_receipts=[], evidence=True)
    stage = root / "stage"
    stage.mkdir()
    return plan, stage, pointers


@pytest.mark.parametrize("bands", ["absent", "current", "stale"])
def test_semantic_publication(release, knowledge_bundle, bands):
    root = release.parent
    config = knowledge_bundle()
    plan, stage, pointers = fixture(release)
    manifest = export.read(root / "manifest.json")
    plan["knowledge"] = {}
    for key, binding in config["knowledge"].items():
        receipt = root / binding["verify"]
        slug = export.read(receipt)["current_entry"]
        pointers[slug] = export.read(root / binding["current"])
        manifest["upstream"][slug] = binding["manifest_sha256"]
        plan["knowledge"][key] = dict(verify=str(receipt), package=str(root / binding["package"]))
    plan["field_dictionary"] = str(root / config["field_dictionary"])
    save(root / "manifest.json", manifest)
    proof = root / (plan["category"] + "-verify.json")
    receipt = export.read(proof)
    receipt["manifest_sha256"] = canonical_hash(manifest)
    save(proof, receipt)
    pointers[receipt["current_entry"]]["manifest_sha256"] = receipt["manifest_sha256"]
    if bands != "absent":
        save(root / "verified.json", receipt)
        basis = dict(facts=manifest["fact_manifest_hash"], period=manifest["scope"]["period"],
                     battle=config["knowledge"]["battlefield"]["manifest_sha256"] if bands == "current" else "0"*64,
                     cuts={"厨房": [100]}, labels={"厨房": ["低于100", "100及以上"]},
                     channels=["渠道"], summary_sha256="4"*64, config_sha256="8"*64)
        add_metrics(plan, root, pool=True, bands=basis)
        if bands == "stale":
            with pytest.raises(ValueError):
                export.export(plan, stage, pointers.__getitem__)
            return
    export.export(plan, stage, pointers.__getitem__)
    snap = load_release(stage / "release.json")
    pair = compare(snap, PairRequest(own="A", competitor="X"))
    assert pair.comparison.rows[0].basis == "shared_axis"
    if bands == "current":
        assert snap.market_bands.model_dump(mode="json") == basis
        (stage / "market-bands.json").write_bytes(b"{}")
        with pytest.raises(ValueError, match="摘要"):
            load_release(stage / "release.json")
    else:
        assert snap.market_bands is None


def add_metrics(plan, root, pool=False, union=False, new_peer=False, bands=None):
    directory = root / "accepted"
    directory.mkdir()
    roster = [dict(project_id=plan["project"], category_code=plan["category"], model_code=k,
                   model_name=k + "型-1", brand_name=k, status="matched", own=k in "AB")
              for k in "ABXC"]
    nodes = []
    for sku in "AXC":
        for week in ("26W47", "26W48"):
            key = [plan["project"], plan["category"], sku, week, "渠道"]
            nodes.append(dict(id="weekly_retail-" + canonical_hash(key), key=key, kind="weekly_retail",
                              data=dict(model_code=sku, period_label=week, channel="渠道",
                                        quantity_units=10 if week == "26W47" else 14, amount_cny=1000),
                              evidence=dict(table="test", content_sha256_counts={"1" * 64: 2})))
    hashes = {}
    for filename, rows in (("weekly.jsonl", nodes), ("roster.jsonl", roster)):
        path = directory / filename
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        hashes[filename] = hashlib.sha256(path.read_bytes()).hexdigest()
    scope = dict(project_id=plan["project"], category_code=plan["category"],
                 input_sha256="3" * 64, weeks=["26W47", "26W48", "26W49"])
    manifest = dict(**scope, files=hashes, batch_id="4" * 64, weekly=dict(groups=len(nodes)))
    if pool:
        manifest["pool"] = {"eligible": 3}
        manifest["purchase_manifest"] = export.read(root / "verified.json")["manifest_sha256"]
        rows = [dict(r, in_pool=True) for r in roster if r["model_code"] != "B"]
        extra = []
        if bands:
            extra.append(dict(id="band_basis:" + canonical_hash(bands), kind="band_basis",
                              batch_id=manifest["batch_id"], project_id=plan["project"],
                              category_code=plan["category"], data=bands))
        if union:
            manifest["pool"].update(scope_rule="own_or_in_pool", eligible=4)
            rows[0]["in_pool"] = False
            rows.append(dict(rows[0], model_code="N", model_name="N型-1"))
            extra = [
                dict(kind="availability", data=dict(sku="N", product="manufacturer_only")),
                dict(kind="source_claim", id="source_claim:" + "1"*64,
                     data=dict(status="manufacturer_source", semantic_approval=False, sku="N",
                               title="节能", description=None, tag=None, slot=4, row_id=1,
                               evidence_id="1"*64, period="2026-10")),
            ]
        if new_peer:
            profile = dict(market="单门", node="market:single", evidence_id="5"*64, profile_sha256="6"*64,
                           priority_review=True)
            manifest["pool"]["catalog"] = {"Z2": profile}
            rows.append(dict(rows[0], model_code="Z2", model_name="Z2型-1", brand_name="Z2", own=False, in_pool=True))
            extra.extend([
                dict(kind="availability", data=dict(sku="Z2", product="linked")),
                dict(kind="source_claim", id="source_claim:" + "7"*64,
                     data=dict(extra[1]["data"], sku="Z2", evidence_id="7"*64)),
                dict(kind="parameter", id="parameter:Z2:P.size", data=dict(sku="Z2", field="size", raw=120)),
                dict(kind="profile", data=dict(sku="Z2", catalog=profile)),
            ])
        for name, data in (("nodes.jsonl", extra), ("roster.jsonl", rows)):
            path = directory / name
            path.write_text("".join(json.dumps(r) + "\n" for r in data))
            hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    save(directory / "manifest.json", manifest)
    seal = root / "metric-release.json"
    files = {"accepted/" + p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.iterdir()}
    save(seal, dict(**scope, files=files, purpose="metric_graph_release", status="verified",
                    version=manifest["batch_id"], instance=plan["instance"], source_id=plan["source"],
                    publication=dict(metrics="accepted"), metrics=dict(weekly=manifest["weekly"])))
    plan.update(metric_release=str(seal), metric_release_sha256=hashlib.sha256(seal.read_bytes()).hexdigest())


def test_pool_restricts_original_grant_and_edges(release):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent, pool=True)
    export.export(plan, stage, pointers.__getitem__)
    snap = load_release(stage / "release.json")
    assert snap.catalog.grant.own == {"A"}
    assert snap.catalog.grant.competitors == {"X"}
    assert not snap.choices.edges
    assert set(snap.catalog.retail) == {"A", "X"}


@pytest.mark.parametrize("explicit", [True, False])
def test_union_keeps_grants_and_source_only_own(release, explicit):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent, pool=True, union=True)
    if explicit:
        plan["supplemental_own"] = ["N"]
    export.export(plan, stage, pointers.__getitem__)
    snap = load_release(stage / "release.json")
    assert snap.catalog.grant.own == ({"A", "N"} if explicit else {"A"})
    assert snap.catalog.grant.competitors == {"X"}
    assert snap.catalog.in_pool["A"] is False and snap.catalog.in_pool["X"] is True
    if explicit:
        assert snap.catalog.materials["N"][0].label == "节能"
        assert "N" not in snap.choices.members and "N" not in snap.catalog.retail
        data = export.read(stage / "release.json")
        del data["supplemental_own"]
        save(stage / "release.json", data)
        with pytest.raises(ValueError):
            load_release(stage / "release.json")


@pytest.mark.parametrize("codes", [["X"], ["C"], ["N", "N"], ["missing"]])
def test_supplement_rejects_non_own_or_missing(release, codes):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent, pool=True, union=True)
    with pytest.raises(ValueError):
        export.export(dict(plan, supplemental_own=codes), stage, pointers.__getitem__)
    assert not (stage / "release.json").exists()


@pytest.mark.parametrize("allowed", [False, True])
def test_extra_competitor_is_explicit_and_separate_from_choice_edges(release, allowed):
    from catforge_gtm.impact import ImpactQuery, impact
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent, pool=True, union=True, new_peer=True)
    if allowed:
        plan["supplemental_competitors"] = ["Z2"]
    export.export(plan, stage, pointers.__getitem__)
    snapshot = load_release(stage / "release.json")
    assert ("Z2" in snapshot.catalog.grant.competitors) is allowed
    assert "Z2" not in snapshot.choices.members
    if allowed:
        assert snapshot.knowledge.profiles["Z2"].memberships[0].market == "单门"
        assert snapshot.catalog.materials["Z2"][1].label == "size"
        result = impact(snapshot, ImpactQuery(competitor="Z2型-1", lookup="model"))
        assert result.status == "partial" and not result.matches and result.competitor.sku == "Z2"
        assert result.uncovered_own == ("A",)
        data = export.read(stage / "release.json")
        del data["supplemental_competitors"]
        save(stage / "release.json", data)
        with pytest.raises(ValueError):
            load_release(stage / "release.json")


@pytest.mark.parametrize("keys", [["Z2", "Z2"], ["Z2"], ["N"], ["A"], ["unknown"]])
def test_invalid_pool_ownership_grant(release, keys):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent, pool=True, union=True, new_peer=True)
    with pytest.raises(ValueError):
        export.export(dict(plan, supplemental_pool_own=keys, own_choices="unreachable"), stage, pointers.__getitem__)


@pytest.mark.parametrize("keys", [["Z2", "Z2"], ["N"], ["X"], ["A"], ["C"], ["unknown"]])
def test_no_unreviewed_competitor_grant(release, keys):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent, pool=True, union=True, new_peer=True)
    with pytest.raises(ValueError):
        export.export(dict(plan, supplemental_competitors=keys), stage, pointers.__getitem__)


def test_metric_contract(release):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent)
    export.export(plan, stage, pointers.__getitem__)
    config = stage / "release.json"
    snap = load_release(config)
    assert set(snap.catalog.retail) == {"A", "X"}  # No data for B, C outside the grant.
    assert snap.catalog.retail["A"][0].quantity == 10
    pair = compare(snap, PairRequest(own="A", competitor="X"))
    assert pair.provenance.weekly_version == snap.weekly_edition.version
    assert any("缺少 26W49" in gap for gap in pair.gaps)
    assert pair.status == "partial"
    assert pair.own.retail.totals[-1].growth_rate == 40
    path = stage / "metric-weekly.json"
    raw = path.read_bytes()
    assert b'"model_code":"C"' not in raw
    path.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="摘要"):
        load_release(config)
    data = json.loads(raw)
    data["nodes"].append(data["nodes"][0])
    save(path, data)
    save(config, dict(export.read(config), metric_weekly_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    with pytest.raises(ValueError, match="重复"):
        load_release(config)
    data["roster"][0]["own"] = False
    save(path, data)
    save(config, dict(export.read(config), metric_weekly_sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    with pytest.raises(ValueError, match="角色"):
        load_release(config)


@pytest.mark.parametrize("fault", ["release", "weekly", "instance"])
def test_metric_fail_closed(release, fault):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent)
    if fault == "release":
        plan["metric_release_sha256"] = "0" * 64
    elif fault == "weekly":
        (release.parent / "accepted/weekly.jsonl").write_bytes(b"")
    else:
        seal = release.parent / "metric-release.json"
        save(seal, dict(export.read(seal), instance="wrong"))
        plan["metric_release_sha256"] = hashlib.sha256(seal.read_bytes()).hexdigest()
    with pytest.raises(ValueError):
        export.export(plan, stage, pointers.__getitem__)
    assert not (stage / "release.json").exists()


def test_publish_and_client(release, monkeypatch):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent)
    export.export(plan, stage, pointers.__getitem__)
    snapshot = load_release(stage / "release.json")
    app = application(snapshot, "probe")
    monkeypatch.setattr(client, "httpx", SimpleNamespace(
        AsyncClient=lambda **opts: httpx.AsyncClient(transport=httpx.ASGITransport(app=app), **opts)))

    async def run():
        async with app.router.lifespan_context(app):
            result = await client.request("http://127.0.0.1:8765/mcp/gtm", "probe",
                                          {"competitor": "X型-1", "lookup": "model"}, verify_weekly=True)
            assert result["checks"]["weekly_edition"]["weeks"][-1] == "26W49"
            assert result["checks"]["session"] == "established"
            assert result["structuredContent"]["coverage"]["distinct_hits"] == 1
            assert result["checks"]["invalid_auth"] == 401
            assert result["checks"]["outside_grant"] == "rejected"
            assert result["checks"]["narrowed"]["coverage"]["own_count"] == 1
            assert result["checks"]["unknown_sku"] == "unavailable"
    asyncio.run(run())


@pytest.mark.parametrize("fault", ["scope", "pointer", "source", "occupied"])
def test_failed_export_never_finalizes(release, fault):
    plan, stage, pointers = fixture(release)
    if fault == "scope":
        plan["scope_sha256"] = "0" * 64
    if fault == "source":
        plan["source"] = "other"
    if fault == "occupied":
        save(stage / "existing.json", {})
    calls = []

    def current(slug):
        if fault == "pointer" and slug in calls:
            return dict(pointers[slug], entry="switched")
        calls.append(slug)
        return pointers[slug]

    with pytest.raises(ValueError):
        export.export(plan, stage, current)
    assert not (stage / "release.json").exists()


async def check_sampling(port, path):
    calls = []

    async def sample(context, params):
        calls.append(params)
        evidence = json.loads(params.messages[0].content.text)["证据"]
        assert "E1" in evidence
        if len(calls) == 1:
            data = {"choices": [dict(key=f"Q{i}", style="direct") for i in range(1, 4)]}
        else:
            data = {"answers": [dict(question="还要看什么？", answer="先核实安装条件。", evidence_refs=["E1"])]}
        return types.CreateMessageResult(role="assistant", model="deterministic-test",
                                         content=types.TextContent(type="text", text=json.dumps(data)))

    headers = {"Authorization": "Bearer fixture-only"}
    url = f"http://127.0.0.1:{port}{path}"
    async with httpx.AsyncClient(headers=headers, trust_env=False) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, get_session_id):
            async with ClientSession(read, write, sampling_callback=sample) as session:
                await session.initialize()
                session_id = get_session_id()
                assert session_id
                initial = await session.call_tool(client.TOOL, {"competitor": "X"})
                report = initial.structuredContent
                assert report["generation"] == "rules" and len(report["follow_ups"]) == 3
                first = report["follow_ups"][0]
                follow = dict(analysis_id=report["analysis_id"], question=first["question"])
                direct = await session.call_tool(client.TOOL, dict(competitor="X", ai=True,
                                                  version=report["version"], follow_up=follow))
                assert direct.structuredContent["reply"] == first and not calls
                args = {"competitor": "X", "ai": True}
                result = await session.call_tool(client.TOOL, args)
                data = result.structuredContent
                assert data["generation"] == "client_ai", (result, len(calls))
                assert data["follow_ups"] == report["follow_ups"]
                assert data["analysis_id"] == report["analysis_id"]
                # A free question can refer back to the original report generated without sampling.
                args.update(version=report["version"], follow_up=dict(analysis_id=report["analysis_id"],
                                                                      question="还要看什么？"))
                follow = await session.call_tool(client.TOOL, args)
                assert follow.structuredContent["reply"]["answer"] == "先核实安装条件。"
                assert follow.structuredContent["follow_ups"] == report["follow_ups"]
                assert get_session_id() == session_id
                args["ai"] = False
                refused = await session.call_tool(client.TOOL, args)
                assert refused.structuredContent["generation"] == "fallback" and len(calls) == 2


async def check_developer_access(port, grant):
    url = f"http://127.0.0.1:{port}/mcp/gtm"
    token = "gtm_dev_" + "a" * 43
    primary = {"Authorization": "Bearer fixture-only"}
    developer = {"Authorization": "Bearer " + token}
    valid = dict(token_sha256=hashlib.sha256(token.encode()).hexdigest(), expires_at="2099-01-01T00:00:00Z")
    async with httpx.AsyncClient(headers=primary, trust_env=False) as http, \
            httpx.AsyncClient(headers=developer, trust_env=False) as dev:
        assert (await dev.post(url)).status_code == 401
        grant.write_text(json.dumps(valid))
        async with streamable_http_client(url, http_client=http) as (r, w, main_id), \
                streamable_http_client(url, http_client=dev) as (dr, dw, dev_id), \
                ClientSession(r, w) as main, ClientSession(dr, dw) as other:
            await main.initialize()
            await other.initialize()
            assert main_id() and dev_id() and main_id() != dev_id()
            assert (await main.list_tools()).tools == (await other.list_tools()).tools
            params = {"competitor": "X"}
            report = await other.call_tool(client.TOOL, params)
            assert not report.isError
            assert report.structuredContent == (await main.call_tool(client.TOOL, params)).structuredContent
            for visitor, foreign in [(http, dev_id()), (dev, main_id())]:
                response = await visitor.delete(url, headers={"Mcp-Session-Id": foreign})
                assert response.status_code == 404
            for invalid in ("{", json.dumps(dict(valid, expires_at="2001-01-01T00:00:00Z")),
                            json.dumps(dict(valid, expires_at="2099-01-01T00:00:00")),
                            json.dumps(dict(valid, token_sha256="b" * 64))):
                grant.write_text(invalid)
                for method in ("POST", "GET", "DELETE"):
                    res = await dev.request(method, url + "/ai", headers={"Mcp-Session-Id": dev_id()})
                    assert res.status_code == 401 and not res.content
            grant.unlink()
            assert (await dev.post(url, headers={"Mcp-Session-Id": dev_id()})).status_code == 401
            assert (await main.list_tools()).tools
            grant.write_text(json.dumps(valid))
            assert (await other.list_tools()).tools
        headers = list(primary.items()) + list(developer.items())
        assert (await http.post(url, headers=headers)).status_code == 401
        for bad in (token[:-1], token + "a", token[:-1] + "b"):
            assert (await dev.post(url, headers={"Authorization": "Bearer " + bad})).status_code == 401


def test_service_module_binds_loopback_and_runs_client(release):
    bundle(release, ("AX",), ranked=True)
    # Exercise the same module invocation and credential lookup as the installed systemd unit.
    secret = release.parent / "gtm-token"
    secret.write_text("fixture-only\n")
    env = dict(os.environ, CREDENTIALS_DIRECTORY=str(release.parent))
    env.pop("CATFORGE_GTM_TOKEN", None)
    grant = release.parent / "developer.json"
    env["CATFORGE_GTM_DEVELOPER_GRANT"] = str(grant)
    log = release.parent / "service.log"
    with log.open("w") as output:
        proc = subprocess.Popen([sys.executable, "-B", "-s", "-m", "catforge_gtm.cli",
                                 "--release", str(release), "--port", "0"],
                                stderr=output, stdout=output, env=env)
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline and proc.poll() is None:
                address = re.search(r"http://127\.0\.0\.1:(\d+)", log.read_text())
                if address:
                    break
                time.sleep(0.1)
            else:
                pytest.fail("MCP process failed to listen: " + log.read_text())
            result = subprocess.run([sys.executable, "-B", "-I", client.__file__, "X型-1", "--verify",
                                     "--port", address[1]], env=env, check=True, capture_output=True,
                                    text=True, timeout=35)
            payload = json.loads(result.stdout)
            assert payload["server"] == "catforge-gtm"
            assert payload["structuredContent"]["matches"][0]["own"]["sku"] == "A"
            assert payload["checks"]["narrowed"]["rankings"]["coverage"]["own_count"] == 1
            for args in (["X型-1"], ["--own", "A型-1"], ["--own", "A型-1", "X型-1"]):
                text = subprocess.check_output([sys.executable, "-B", "-I", client.__file__, *args,
                                                "--port", address[1], "--report"], env=env, text=True, timeout=25)
                assert "下一步" in text and "manifest_sha256" not in text
            for path in ("/mcp/gtm", "/mcp/gtm/ai"):
                asyncio.run(asyncio.wait_for(check_sampling(address[1], path), timeout=32))
            asyncio.run(asyncio.wait_for(check_developer_access(address[1], grant), timeout=25))
        finally:
            proc.terminate()
            proc.wait(timeout=10)
