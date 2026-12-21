"""SDK regression coverage for the two contracts on the same URL and snapshot."""
import asyncio
import hashlib
import json
import sys
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from catforge_gtm.public_api import public_application
from catforge_gtm.pair_study import aligned_claim
from catforge_gtm.public_contract import Competition, Monitor, Pair, Single
from catforge_gtm.public_legacy import IMPACT, MONITOR, PAIR, SINGLE, legacy
from ops import client as probe
from test_categories import samples
from test_product_diagnosis import with_history
from test_transport import URL

CODE = "REFRIGERATOR"


def test_public_release_probe_enforces_exact_tool_list(monkeypatch):
    tools = [IMPACT, SINGLE, PAIR, MONITOR]

    async def request(url, token, args, verify, *, name, verify_weekly):
        assert verify and name == IMPACT
        return {"tools": tools}

    monkeypatch.setattr(probe, "request", request)
    monkeypatch.setenv("CATFORGE_GTM_TOKEN", "fixture")
    monkeypatch.setattr(sys, "argv", ["client", "X", "--verify"])
    probe.main()
    tools.append("private")
    with pytest.raises(RuntimeError, match="公网工具清单异常"):
        probe.main()
    monkeypatch.setattr(sys, "argv", ["client", "X", "--verify", "--port", "46482"])
    probe.main()


def collection():
    items = samples()
    items[CODE] = with_history(items[CODE])
    return items


@asynccontextmanager
async def session(app, version=None, token="fixture"):
    headers = {"Authorization": "Bearer " + token}
    if version:
        headers["CatForge-API-Version"] = version
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), headers=headers) as h:
        async with streamable_http_client(URL, http_client=h) as (r, w, sid):
            async with ClientSession(r, w) as c:
                await c.initialize()
                yield c, h, sid


async def ask(c, tool, **params):
    result = await c.call_tool(tool, params)
    assert not result.isError, result.content[0].text
    d = result.structuredContent
    assert d["summary"] in result.content[0].text
    return d


def test_public_versions_and_sessions():
    async def run():
        app = public_application(collection(), "fixture")
        async with app.router.lifespan_context(app):
            async with session(app) as (c, http, sid):
                tools = (await c.list_tools()).tools
                assert [t.name for t in tools] == [IMPACT, SINGLE, PAIR, MONITOR]
                assert "view" not in tools[1].inputSchema["properties"]
                assert "own" not in tools[0].inputSchema["properties"]
                assert (await c.call_tool(SINGLE, {"own": "A", "detail": "full"})).isError
                assert (await c.call_tool(MONITOR, {"category_code": "冰箱"})).isError
                assert (await http.post(URL, headers={"CatForge-API-Version": "1.4"})).status_code == 400
                assert (await http.post(URL, headers=[("CatForge-API-Version", "1.2"),
                                                     ("CatForge-API-Version", "1.3")])).status_code == 400
                body = {"jsonrpc": "2.0", "id": 44, "method": "tools/list"}
                headers = {"mcp-session-id": sid(), "CatForge-API-Version": "1.3",
                           "Accept": "application/json, text/event-stream"}
                assert (await http.post(URL, headers=headers, json=body)).status_code == 404
                assert (await c.call_tool(PAIR, {"own": "A", "competitor": "X"})).isError
                first = await ask(c, PAIR, own="A", competitor="X", category_code=CODE)
            async with session(app, "1.2") as (c, _, _):
                assert (await c.list_tools()).tools == tools
                assert first == await ask(c, PAIR, own="A", competitor="X", category_code=CODE)
                assert first["schema_version"] == "1.2"
                for tool, args in [(SINGLE, dict(own="A")), (IMPACT, dict(competitor="X", category_code=CODE)),
                                   (MONITOR, dict(product="X", category_code=CODE))]:
                    await ask(c, tool, **args)
            async with session(app, "1.3") as (c, _, _):
                specs = (await c.list_tools()).tools
                assert [t.name for t in specs] == list(legacy({}))
                for t in specs:
                    assert not {"plan", "prompt", "compact", "focus"} & t.inputSchema["properties"].keys()
                assert (await c.call_tool(SINGLE, {"own": "A", "view": "price_adjustment"})).isError
                assert (await c.call_tool(PAIR, {"own": "A", "competitor": "X", "view": "iteration_plan"})).isError
        app = public_application(collection(), "fixture", enable_experts=False)
        async with app.router.lifespan_context(app):
            async with session(app) as (_, h, _):
                assert (await h.post(URL, headers={"CatForge-API-Version": "1.3"})).status_code == 400
    asyncio.run(run())


def test_full_report_and_followups(tmp_path):
    key = "gtm_dev_" + "a" * 43
    path = tmp_path / "grant"
    path.write_text(json.dumps({"token_sha256": hashlib.sha256(key.encode()).hexdigest(),
                                "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}))

    async def run():
        app = public_application(collection(), "fixture", developer_grant=path)
        async with app.router.lifespan_context(app):
            async with session(app, "1.3") as (c, _, _):
                for tool, args in [(IMPACT, dict(competitor="X", view="dynamics")),
                                   (IMPACT, dict(competitor="X", view="rankings")),
                                   (IMPACT, dict(own="A")), (SINGLE, dict(own="A")),
                                   (SINGLE, dict(own="A", view="business_performance")),
                                   (PAIR, dict(own="A", competitor="X")),
                                   (PAIR, dict(own="A", competitor="X", view="competitive_comparison")),
                                   (SINGLE, dict(own="A", view="diagnosis"))]:
                    b = await ask(c, tool, **args)
                    assert b["schema_version"] == "1.3" and len(b["follow_ups"]) == 3
                    assert "sections" not in b["report"] and "reply" not in b
                    locked = dict(args, analysis_id=b["analysis_id"], version=b["version"])
                    f = await ask(c, tool, **locked, detail="full")
                    for field in ("analysis_id", "summary", "subjects", "follow_ups", "provenance", "gaps"):
                        assert b[field] == f[field]
                    assert f["report"]["sections"]
                    assert all(b["report"][k] == f["report"][k] for k in b["report"])
                    refs = {e["id"] for e in f["provenance"]["evidence"]}
                    for x in f["report"]["sections"] + b["follow_ups"] + b["report"]["findings"]:
                        assert x["evidence_refs"] and set(x["evidence_refs"]) <= refs
                    for question in b["follow_ups"]:
                        follow = dict(analysis_id=b["analysis_id"], key=question["key"])
                        reply = await ask(c, tool, **args, version=b["version"], follow_up=follow)
                        assert reply["reply"] == question
                assert (await ask(c, SINGLE, **locked, channel="电商"))["status"] == "stale_analysis"
                for update in ({"version": "old"}, {"version": None}, {"own": "B"}, {"analysis_id": "错"},
                               {"view": "overview"}, {"displayed_summary": "changed"}):
                    stale = await ask(c, SINGLE, **{**locked, **update})
                    assert stale["status"] == "stale_analysis" and "data" not in stale
                free = dict(analysis_id=b["analysis_id"], question="下一步呢？")
                answer = await ask(c, SINGLE, **args, version=b["version"], ai=True, follow_up=free)
                assert answer["generation"] == "fallback" and answer["reply"]["answer"]
            async with session(app, "1.3", key) as (c, _, _):
                assert (await ask(c, SINGLE, **locked))["status"] == "stale_analysis"
    asyncio.run(run())


def test_window_missing_zero_and_roles():
    async def run():
        snaps = collection()
        cat = snaps[CODE].catalog
        rows = cat.retail["A"]
        cat.retail["A"] = (*rows[:5], rows[5].model_copy(update={"quantity": 0}), rows[6])
        app = public_application(snaps, "fixture")
        async with app.router.lifespan_context(app), session(app, "1.3") as (c, _, _):
            catalog = await ask(c, MONITOR)
            assert len(catalog["data"]["categories"]) == 2
            full = await ask(c, MONITOR, version=catalog["version"], analysis_id=catalog["analysis_id"], detail="full")
            assert full["status"] == "ok"
            args = dict(category_code=CODE, product="A")
            r = await ask(c, MONITOR, **args)
            f = await ask(c, MONITOR, **args, detail="full", analysis_id=r["analysis_id"], version=r["version"])
            assert f["status"] == "partial" and len(f["data"]["series"][0]["rows"]) == 1
            direct = await ask(c, MONITOR, **args, detail="full")
            again = await ask(c, MONITOR, **args, version=direct["version"], analysis_id=direct["analysis_id"])
            assert again["analysis_id"] == direct["analysis_id"] and again["scope"] == direct["scope"]
            points = direct["data"]["series"][0]["rows"]
            assert len(points) == 8 and points[-1]["units"] is None and points[-3]["units"] == "0"
            assert points[-2]["growth_pct"] is None
            old = await ask(c, MONITOR, **args, weeks=2, end_week="26W07", detail="full")
            assert old["data"]["series"][0]["rows"] == points[-3:-1]
            assert (await c.call_tool(MONITOR, dict(args, weeks=9))).isError
            assert (await c.call_tool(MONITOR, dict(args, end_week="26W09"))).isError
            assert (await ask(c, MONITOR, category_code="RANGE_HOOD", product="X"))["subjects"][0]["sku"] == "X"
            assert (await ask(c, SINGLE, own="X"))["status"] == "unavailable"
            assert (await ask(c, SINGLE, own="A", category_code="未开放"))["status"] == "unavailable"
            assert (await c.call_tool(IMPACT, {"competitor": "X", "own_skus": ["X"]})).isError
            assert (await ask(c, PAIR, own="A", competitor="B"))["status"] == "unavailable"
    asyncio.run(run())


@pytest.mark.parametrize("cls,params", [
    (Competition, dict(own="A", competitor="X")), (Competition, dict(own="A", view="dynamics")),
    (Competition, dict(competitor="X", channel="电商")), (Single, dict(own="A", compact=True)),
    (Single, dict(own="A", follow_up=dict(analysis_id="x", question="q"))),
    (Single, dict(own="A", follow_up=dict(analysis_id="x", question="q", key="Q1"), ai=True)),
    (Pair, dict(own="A", competitor="X", conditions=[])), (Monitor, dict(weeks=3)),
    (Monitor, dict(category_code=CODE, weeks=53)), (Monitor, dict(category_code=CODE, weeks=True)),
    (Monitor, dict(category_code=CODE, offset=1)), (Monitor, dict(category_code=CODE, offset=1, product="A", version="a")),
])
def test_request_boundaries(cls, params):
    with pytest.raises(ValueError):
        cls(**params)


def test_alias_requires_selection_and_role_and_version():
    async def run():
        snaps = collection()
        ice = snaps[CODE]
        for sku in ("A", "B"):
            item = ice.catalog.products[sku]
            ice.catalog.products[sku] = item.model_copy(update={"brand": "示例", "model": "BCD-510" + sku})
        alternate = replace(ice, scope=ice.scope.model_copy(update={"category_code": "TV"}))
        app = public_application({CODE: ice, "TV": alternate}, "fixture")
        async with app.router.lifespan_context(app), session(app, "1.3") as (c, _, _):
            for tool, args in [(MONITOR, dict(product="示例510")), (IMPACT, dict(own="示例510")),
                               (PAIR, dict(own="示例510", competitor="X")), (SINGLE, dict(own="示例510"))]:
                response = await ask(c, tool, category_code=CODE, **args)
                assert response["status"] == "choose_model" and "data" not in response
                assert [x["sku"] for x in response["options"]] == ["A", "B"]
                assert (await ask(c, tool, category_code=CODE, version="stale", **args))["status"] == "stale_analysis"
            assert (await ask(c, IMPACT, category_code="TV", own="A"))["status"] == "unsupported_view"
            assert (await ask(c, SINGLE, category_code="TV", own="B", view="diagnosis"))["status"] == "unsupported_view"
    asyncio.run(run())


def test_only_responses_for_aligned_axes_with_quotes():
    a = SimpleNamespace(point=SimpleNamespace(name="嵌入"), quotes=["q"], common_codes=["width"], prerequisites=())
    b = SimpleNamespace(point=None, quotes=(), common_codes=["energy"])
    need = SimpleNamespace(factor="参数", criteria=[SimpleNamespace(responses=[a, b])])
    assert "未见直接回应" in aligned_claim("甲", need, ("energy",))
    assert aligned_claim("甲", need, ("width",)) == "甲主打嵌入"


def test_missing_week_and_zero_have_different_pressure_reasons():
    async def run():
        for reason in ("missing_weeks", "undefined_price"):
            snaps = collection()
            cat = snaps[CODE].catalog
            old = cat.retail["X"]
            zero = old[-1].model_copy(update={"quantity": 0, "amount": 0})
            cat.retail["X"] = old[:-1] if reason == "missing_weeks" else (*old[:-1], zero)
            app = public_application(snaps, "fixture")
            async with app.router.lifespan_context(app), session(app, "1.3") as (c, _, _):
                args = dict(category_code=CODE, competitor="X", view="dynamics", detail="full")
                r = await ask(c, IMPACT, **args)
                assert r["status"] == "partial" and r["data"]["signals"][0]["reason"] == reason
                assert "双方缺少" not in str(r["gaps"])
                if reason == "undefined_price":
                    assert r["data"]["signals"][0]["comparisons"][-1]["other_minus_own_cny"] is None
    asyncio.run(run())
