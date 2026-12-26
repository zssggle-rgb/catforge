import asyncio
import hashlib
from dataclasses import replace

import pytest

from catforge_gtm import cli
from catforge_gtm.catalog import Catalog
from catforge_gtm.categories import (MONITOR, ExpertMonitorRequest, MonitorRequest, RoutingError,
                                     expert_monitor, monitor, select)
from catforge_gtm.release import MonitorGrant, load_collection
from catforge_gtm.retail import WeeklyEdition
from catforge_gtm.sample import sample
from ops import export
from test_delivery import add_metrics, fixture
from test_release import release, save
from test_transport import client


def samples():
    edition = WeeklyEdition(version="1"*64, weeks=("26W01", "26W02"), release_sha256="2"*64,
                            input_sha256="3"*64, weekly_sha256="4"*64)
    first = replace(sample(), weekly_edition=edition)
    hood = sample()
    grant = MonitorGrant(own=[], competitors=["X"], evidence=True, monitor_only=True)
    hood = replace(hood, scope=hood.scope.model_copy(update={"category_code": "RANGE_HOOD"}),
                   catalog=Catalog(grant, hood.catalog.products, retail=hood.catalog.retail),
                   version="5"*64, weekly_edition=edition)
    return {"REFRIGERATOR": first, "RANGE_HOOD": hood}


def test_expert_identity_candidates_scoped_without_sales_or_public_fallback():
    snaps = samples()
    hood = snaps["RANGE_HOOD"]
    hood.catalog.products = dict(hood.catalog.products)
    hood.catalog.products["X"] = hood.catalog.products["X"].model_copy(
        update={"model": "34Q-AB/12", "brand": "样牌"})
    hood.catalog.products["UNLISTED"] = hood.catalog.products["X"].model_copy(update={"sku": "UNLISTED"})
    query = ExpertMonitorRequest(identity_prompt="样牌 ３４q-ab/12 价格")
    result = expert_monitor(snaps, query)
    assert result.brands == ("样牌",)
    assert [(r.sku, r.role, r.category_code, r.version) for r in result.matches] == [
        ("X", "competitor", "RANGE_HOOD", hood.version)]
    assert "channels" not in result.model_dump_json()
    assert not expert_monitor(snaps, ExpertMonitorRequest(identity_prompt="未登记")).matches
    for request in (lambda: MonitorRequest(identity_prompt="x"),
                    lambda: ExpertMonitorRequest(identity_prompt="x", channel="x", category_code="AC")):
        with pytest.raises(ValueError):
            request()


def test_monitor_uses_only_authorized_rows():
    snaps = samples()
    meta = monitor(snaps, MonitorRequest())
    assert [r.own_count for r in meta.categories] == [2, 0]
    q = MonitorRequest(category_code="RANGE_HOOD")
    result = monitor(snaps, q)
    assert result.categories[0].analysis == "monitor_only"
    assert [r.reported_skus for r in result.observations] == [1, 1]
    assert [r.units for r in result.observations] == [13, 12]
    assert result.observations[0].weighted_price == 3000
    assert [r.sku for r in result.products] == ["X"]
    by_model = monitor(snaps, MonitorRequest(category_code="RANGE_HOOD", lookup="model",
                                            product="样例-冰箱-X"))
    assert by_model.products == result.products
    missing = monitor(snaps, MonitorRequest(category_code="RANGE_HOOD", product="A"))
    assert missing.matches == 0 and not missing.products and not missing.observations
    assert "未找到" in missing.text()
    assert monitor(snaps, MonitorRequest(category_code="REFRIGERATOR", limit=1)).next_offset == 1
    for args in ({"channel": "未知"}, {"version": "old"}, {"category_code": "UNKNOWN"}):
        with pytest.raises(RoutingError):
            monitor(snaps, q.model_copy(update=args))
    for args in ({"product": "A"}, {"limit": 51}, {"offset": -1}, {"own": "A"}):
        with pytest.raises(ValueError):
            MonitorRequest(**args)


def test_routing_and_ambiguity():
    snaps = samples()
    first = snaps["REFRIGERATOR"]
    assert select(snaps, cli.CategoryPerformance(own="A")) is first
    assert select(snaps, cli.CategoryImpact(competitor="?", version=first.version)) is first
    with pytest.raises(RoutingError, match="多个品类"):
        select(snaps, cli.CategoryImpact(competitor="X"))
    for q in (cli.CategoryImpact(competitor="X", category_code="RANGE_HOOD"),
              cli.CategoryPerformance(own="A", category_code="RANGE_HOOD"),
              cli.CategoryPerformance(own="A", category_code="OTHER"),
              cli.CategoryPerformance(own="A", version="stale")):
        with pytest.raises(RoutingError):
            select(snaps, q)


def test_collection_sdk():
    async def run():
        snaps = samples()
        async with client(cli.collection_application(snaps, "fixture")) as session:
            assert [t.name for t in (await session.list_tools()).tools][-1] == MONITOR
            directory = await session.call_tool(MONITOR, {})
            identity = await session.call_tool(MONITOR, {"identity_prompt": "未指定机型"})
            assert identity.structuredContent["matches"] == []
            assert len(directory.structuredContent["categories"]) == 2
            res = await session.call_tool(MONITOR, {"category_code": "RANGE_HOOD", "product": "X"})
            assert res.structuredContent["products"][0]["channels"]["样例电商"][0]["units"] == "13"
            assert "13 台" in res.content[0].text
            for code in ("RANGE_HOOD", "REFRIGERATOR"):
                r = await session.call_tool(cli.TOOL.name, {"category_code": code, "competitor": "X"})
                if code == "RANGE_HOOD":
                    assert r.isError and not r.structuredContent and MONITOR in r.content[0].text
                else:
                    assert r.structuredContent["scope"]["category_code"] == code
            single = await session.call_tool(cli.PERFORMANCE.name, {"own": "A"})
            assert single.structuredContent["own"]["identity"]["sku"] == "A"
            pair = await session.call_tool(cli.PAIR.name, {"own": "A", "competitor": "X",
                                                           "category_code": "REFRIGERATOR"})
            assert pair.structuredContent["differences"]
    asyncio.run(run())


def test_manifest_pin_and_unsafe_entries(release):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent)
    for name in ("../TV", plan["category"]):
        with pytest.raises(ValueError):
            export.export_collection(dict(plan, additional_categories=[dict(plan, category=name)]),
                                     stage, lambda _: pointers.__getitem__)
    export.export_collection(plan, stage, lambda _: pointers.__getitem__)
    path = stage / "release.json"
    assert list(load_collection(path)) == [plan["category"]]
    root = export.read(path)
    sub = stage / "TV"
    sub.mkdir()
    child = sub / "release.json"
    save(child, root)
    for name, digest in (("TV", "a"*64), ("../TV", "a"*64), ("TV", hashlib.sha256(child.read_bytes()).hexdigest())):
        save(path, dict(root, category_releases={name: digest}))
        with pytest.raises(ValueError):
            load_collection(path)


def test_monitor_only_needs_explicit_zero_own(release):
    plan, stage, pointers = fixture(release)
    add_metrics(plan, release.parent, pool=True)
    with pytest.raises(ValueError):
        export.export(dict(plan, monitor_only=True), stage, pointers.__getitem__)
    with pytest.raises(ValueError):
        MonitorGrant(own=["A"], competitors=["X"], evidence=True, monitor_only=True)
