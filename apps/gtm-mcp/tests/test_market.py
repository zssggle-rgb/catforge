"""Membership must survive one-to-many evidence without expanding the allowed catalog."""

import asyncio
import json
import sys
from dataclasses import replace
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.catalog import Scope, Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.market import MarketFilter, MarketMap, read_market_map
from catforge_gtm.market_report import MarketRequest, get_market_map
from catforge_gtm.retail import MarketBands, WeeklyEdition
from catforge_gtm.semantic import Membership
from ops import client as probe
from test_knowledge import bundle, load
from test_transport import client


@pytest.fixture
def snap(tmp_path, bundle):
    snap = load(tmp_path, bundle())
    x = snap.knowledge.profiles["X"]
    # Two facts support the same question. A second battlefield shares that question.
    rel = next(r for r in x.relations if r.name == "购买问题支持入场")
    member = next(m for m in x.memberships if m.field)
    x.relations.extend([rel, rel.model_copy(update={"source": "second", "evidence": dict(field="M2", question="Q1")})])
    x.memberships.extend([member, member.model_copy(update=dict(node="second", field="M2", name="温控"))])
    x.definitions["second"] = x.definitions[member.node].model_copy(update=dict(node="second", code="M2"))
    snap.knowledge.profiles["B"].memberships.append(
        Membership(sku="B", market="厨房", node="market:base", basis="reviewed"))
    scope = Scope(**snap.scope.model_dump(), period="26W47", algorithm="test")
    return replace(snap, scope=scope)


def test_reusable_map_and_overlap(snap):
    data = read_market_map(snap)
    assert data == MarketMap.model_validate_json(data.model_dump_json())
    assert (data.authorized, data.unassigned, data.conflicts) == (5, 2, 0)
    m, = data.markets
    assert (m.count, m.supplement, m.with_fields) == (3, 1, 1)
    assert m.labels is None and [f.count for f in m.fields] == [1, 1]
    assert "成员SKU数" not in data.model_dump_json() and "C型" not in data.model_dump_json()
    for op, size in (("intersection", 1), ("union", 1), ("left_only", 0), ("right_only", 0)):
        q = MarketFilter(market="厨房", fields=["M1", "M2"], operation=op)
        result = read_market_map(snap, q)
        assert result.matches == size == getattr(result.overlap, op)
        assert result.overlap.intersection == 1
    direct, = read_market_map(snap, MarketFilter(market="厨房", fields=["M1"])).members
    assert direct == read_market_map(snap, MarketFilter(sku="X型-1", lookup="model")).members[0]
    assert direct.fields[0].questions == direct.fields[1].questions
    assert len(direct.fields[0].questions) == 1
    base = read_market_map(snap, MarketFilter(coverage="base_only"))
    assert [r.source for r in base.members] == ["graph", "supplement"]
    assert not base.members[1].fields and base.members[1].evidence_id == "reviewed"
    assert read_market_map(snap, MarketFilter(coverage="unassigned")).matches == 2


def test_whole_selection_before_paging(snap):
    def read(**args):
        return get_market_map({"REFRIGERATOR": snap}, MarketRequest(category_code="REFRIGERATOR", limit=1, **args))

    first = read()
    counts = first.market_map.participation
    assert not first.market_map.members[0].fields
    assert (counts.with_fields, counts.multiple, counts.max_fields, counts.links) == (1, 1, 2, 2)
    assert (counts.supplement, counts.graph_only_base, counts.unassigned, counts.conflicts) == (1, 1, 2, 0)
    assert read(offset=1, version=first.version).market_map.participation == counts
    assert "单款最多参与 2 个战场" in first.text() and "厨房选购示例" in first.text()
    assert "1 款仅有补充市场资料" in first.text() and "1 款有基础归属但缺直接战场关系" in first.text()
    paths = {e.field_path for e in first.provenance.evidence}
    assert {"/market_map/markets", "/market_map/participation", "/market_map/markets/0/fields/0"} <= paths
    base = read(coverage="base_only")
    assert base.market_map.matches == 2 and base.market_map.participation.links == 0
    assert "单款最多" not in base.text() and "选购示例" not in base.text()
    assert read(sku="X").market_map.participation is None
    both = dict(market="厨房", fields=["M1", "M2"])
    assert read(**both).market_map.participation.multiple == 1
    empty = read(**both, operation="left_only")
    assert empty.market_map.matches == empty.market_map.participation.max_fields == 0
    assert "没有匹配机型" in empty.text() and "单款最多" not in empty.text()


def test_missing_and_conflicting_links(snap):
    x = snap.knowledge.profiles["X"]
    x.memberships.append(Membership(sku="X", market="客厅", node="another"))
    issue = read_market_map(snap, MarketFilter(coverage="conflict"))
    assert issue.conflicts == 1 and issue.members[0].market is None
    assert issue.markets[0].count == 2 and not issue.markets[0].fields
    args = MarketRequest(category_code="REFRIGERATOR")
    assert get_market_map({"REFRIGERATOR": snap}, args).market_map.participation.conflicts == 1
    x.memberships.pop()
    x.relations[:] = [r for r in x.relations if r.name != "购买问题支持入场"]
    report = get_market_map({"REFRIGERATOR": snap}, MarketRequest(category_code="REFRIGERATOR", sku="X"))
    assert "具体选购问题待核" in report.text()
    missing = get_market_map({"REFRIGERATOR": snap}, args)
    assert missing.market_map.participation.missing_questions == 2
    assert "2 条关系的具体选购问题待核" in missing.text() and "选购示例" not in missing.text()
    x.memberships.append(x.memberships[1].model_copy(update={"market": "客厅"}))
    assert read_market_map(snap).conflicts == 1


def test_only_authorized_members(tmp_path, bundle):
    config = bundle()
    config["grant"] = dict(own=["A"], evidence=True)
    snap = load(tmp_path, config)
    data = read_market_map(snap)
    assert data.authorized == 1 and data.markets[0].count == 1 and not data.markets[0].fields
    for q in (MarketFilter(sku="X"), MarketFilter(market="厨房", fields=["M1"])):
        with pytest.raises(RoutingError):
            read_market_map(snap, q)
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
    with pytest.raises(RoutingError):
        read_market_map(snap)


def test_band_comparison_before_rounding(snap):
    basis = MarketBands(facts=snap.scope.fact_manifest_hash, battle=snap.knowledge.versions["battlefield"].manifest_sha256,
                        summary_sha256="a"*64, config_sha256="b"*64, period="26W47", channels=["平台"],
                        cuts={"厨房": [1000]}, labels={"厨房": ["低于1000", "1000及以上"]})
    with pytest.raises(ValueError):
        MarketBands.model_validate({**basis.model_dump(), "cuts": {"厨房": [1000, 1000]}})
    snap = replace(snap, market_bands=basis)
    weekly = WeeklyEdition(version="1"*64, weeks=["26W46"], release_sha256="2"*64,
                           weekly_sha256="3"*64, input_sha256="4"*64)
    snap = replace(snap, weekly_edition=weekly)
    assert read_market_map(snap).markets[0].cuts_cny == (1000,)
    with pytest.raises(RoutingError, match="未覆盖"):
        read_market_map(snap, MarketFilter(channel="平台"))
    snap = replace(snap, weekly_edition=weekly.model_copy(update={"weeks": ("26W47",)}))
    def row(sku, amount, quantity=10, week="26W47", channel="平台"):
        return Weekly(sku=sku, quantity=quantity, amount=amount, week=week, channel=channel,
                      source="verified", evidence_id=sku + week)
    snap.catalog.retail = {"A": (row("A", 10000),), "B": (row("B", Decimal("9999.99")),),
                           "X": (row("X", 0, 0), row("X", 11000, week="26W48"), row("X", 12000, channel="其他"))}
    args = dict(channel="平台", market="厨房")
    page = read_market_map(snap, MarketFilter(**args))
    assert page.markets[0].priced == 2
    report = get_market_map({"REFRIGERATOR": snap}, MarketRequest(category_code="REFRIGERATOR", **args))
    assert report.provenance.weekly_version == page.weekly_version == weekly.version
    assert [m.band for m in page.members] == ["1000及以上", "低于1000", None]
    assert read_market_map(snap, MarketFilter(**args, band="低于1000")).members[0].sku == "B"
    snap.catalog.retail["B"] = (row("B", 0),)
    page = read_market_map(snap, MarketFilter(**args))
    assert page.markets[0].priced == 1 and page.members[1].price_cny is None and page.members[1].band is None
    assert not read_market_map(snap, MarketFilter(**args, band="低于1000")).matches
    with pytest.raises(RoutingError):
        read_market_map(snap, MarketFilter(**args, band="虚构"))
    with pytest.raises(RoutingError):
        read_market_map(snap, MarketFilter(channel="未发布"))
    snap.catalog.retail.clear()
    with pytest.raises(RoutingError, match="同周成交均价"):
        read_market_map(snap, MarketFilter(**args, band="低于1000"))


@pytest.mark.parametrize("args", [
    dict(fields=["M1"]), dict(market="厨房", fields=["M1","M1"]), dict(coverage="conflict", market="厨房"),
    dict(band="低价"), dict(sku="A", market="厨房"), dict(offset=2), dict(operation="union"), dict(limit=True)])
def test_invalid_requests(args):
    with pytest.raises(ValueError):
        MarketRequest(category_code="REFRIGERATOR", **args)


def test_real_protocol_and_version(snap):
    async def run():
        async with client(cli.application(snap, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_market_map")
            assert tool.annotations.readOnlyHint
            args = dict(category_code="REFRIGERATOR", market="厨房", limit=2)
            validate(args, tool.inputSchema)
            result = await session.call_tool(tool.name, args)
            assert not result.isError, result.content
            data = result.structuredContent
            validate(data, tool.outputSchema)
            assert "市场地图" in result.content[0].text and "优先问题" not in result.content[0].text
            assert len(data["follow_ups"]) == 3 and data["market_map"]["next_offset"] == 2
            leaders = next(i["answer"] for i in data["follow_ups"] if "最多" in i["question"])
            assert "并列" in leaders and "省电" in leaders and "温控" in leaders
            args["version"] = data["version"]
            two = await session.call_tool(tool.name, dict(args, offset=2))
            assert two.structuredContent["market_map"]["members"][0]["sku"] == "X"
            assert two.structuredContent["market_map"]["next_offset"] is None
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            same = await session.call_tool(tool.name, dict(args, follow_up=follow))
            assert same.structuredContent["reply"] == data["follow_ups"][0]
            for bad in [dict(args, offset=2, follow_up=follow), dict(args, offset=3), dict(args, version="bad"),
                        dict(args, category_code="TV"), dict(args, fields=["bad"]), dict(args, market="未知")]:
                assert (await session.call_tool(tool.name, bad)).isError
    asyncio.run(run())


def test_cli(monkeypatch, capsys):
    async def request(url, token, args, verify, *, name, verify_weekly):
        assert name == cli.MARKET.name and args == {"category_code": "TV", "market": "客厅"}
        return dict(structuredContent={"report": True}, text="彩电市场地图")
    monkeypatch.setenv("CATFORGE_GTM_TOKEN", "fixture")
    monkeypatch.setattr(probe, "request", request)
    monkeypatch.setattr(sys, "argv", ["client", "--category", "TV", "--market-map",
                                      json.dumps({"market": "客厅"}), "--report"])
    probe.main()
    assert "彩电市场地图" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["client", "--market-map", "{}"])
    with pytest.raises(SystemExit):
        probe.main()
