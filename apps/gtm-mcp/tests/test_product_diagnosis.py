import asyncio
from dataclasses import replace

import pytest
from jsonschema import validate

from catforge_gtm.catalog import Selector, Weekly
from catforge_gtm.cli import PERFORMANCE, application
from catforge_gtm.brief import Options
from catforge_gtm.product_diagnosis import concise, diagnosis_report, read_diagnosis
from catforge_gtm.retail import WeeklyEdition
from catforge_gtm.sample import sample
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client

OWN = Selector(role="own", value="A")
SIBLING = Selector(role="own", value="B")


def with_history(snapshot):
    weeks = tuple(f"26W{i:02d}" for i in range(1, 9))
    edition = WeeklyEdition(version="1" * 64, weeks=weeks, release_sha256="2" * 64,
                            weekly_sha256="3" * 64, input_sha256="4" * 64)
    snapshot.catalog.retail = {
        sku: tuple(Weekly(sku=sku, week=w, channel="电商", quantity=q, amount=q * p,
                          source="fixture", evidence_id=f"{sku}:{w}")
                   for w, q, p in zip(weeks, units, prices, strict=True))
        for sku, units, prices in (
            ("A", [10] * 4 + [8] * 4, [100] * 4 + [110] * 4),
            ("B", [10] * 4 + [15] * 4, [100] * 8),
            ("X", [8] * 4 + [8, 9, 10, 11], [120] * 4 + [120, 110, 100, 90]),
        )
    }
    return replace(snapshot, weekly_edition=edition)


def test_diagnosis_checks_against_market_and_named_sibling(sized):
    snapshot = with_history(sized)
    result = read_diagnosis(snapshot, OWN, SIBLING)
    c, = result.channels
    assert c.market and c.market.comparable_other_skus > 0
    assert c.market.other_units_delta > 0 and c.market.own_units_share_delta_pp < 0
    assert c.sibling and c.sibling.units_growth_pct == 50
    states = {r.factor: r.status for r in c.checks}
    assert states["sibling"] == states["market"] == "counterexample"
    assert states["own_price"] == "supports" and states["consumer"] == "unknown"


def test_ranked_peer_pressure_and_missing_week():
    snapshot = with_history(sample())
    result = read_diagnosis(snapshot, OWN)
    peer, = result.peers
    assert peer.relation == "published_rank" and peer.relation_evidence_ids
    assert peer.dynamics["电商"].pressure == "watch"
    assert result.channels[0].peer_alignment["X"].status == "counterexample"
    assert "反向变化" in diagnosis_report(result, Options()).text()
    assert "最近三周均价差和销量差" in concise(diagnosis_report(result, Options())).text()
    assert next(c for c in result.channels[0].checks if c.factor == "competition").status == "supports"
    snapshot.catalog.retail["X"] = tuple(r for r in snapshot.catalog.retail["X"] if r.week != "26W07")
    unavailable = read_diagnosis(snapshot, OWN)
    assert next(c for c in unavailable.channels[0].checks if c.factor == "competition").status == "unknown"
    with pytest.raises(ValueError, match="不同"):
        read_diagnosis(snapshot, OWN, OWN)


def test_manager_report_stops_at_incomplete_observations(sized):
    snapshot = with_history(sized)
    snapshot.catalog.retail["A"] = snapshot.catalog.retail["A"][:-1]
    report = concise(diagnosis_report(read_diagnosis(snapshot, OWN), Options()))
    assert "4/4→3/4周" in report.text() and "暂停判断" in report.text()
    assert "近4周较前4周销量" not in report.text() and "品牌内" not in report.text()


def test_diagnosis_mcp_keeps_views_and_followups(sized):
    async def run():
        snapshot = with_history(sized)
        async with client(application(snapshot, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == PERFORMANCE.name)
            request = {"own": "A", "sibling": "B", "view": "diagnosis", "channel": "电商"}
            first = await session.call_tool(tool.name, request)
            assert not first.isError
            data = first.structuredContent
            validate(data, tool.outputSchema)
            assert data["question_id"] == "BA-06" and data["sibling"]["sku"] == "B"
            brief = await session.call_tool(tool.name, dict(request, compact=True))
            short = brief.structuredContent
            validate(short, tool.outputSchema)
            assert short["analysis_id"] == data["analysis_id"] and short["report"] == data["report"]
            assert "own" not in short and short["identity"]["sku"] == "A"
            assert short["manager_report"] == brief.content[0].text
            assert "近13周较前13周销量待核。近4周较前4周销量40→32台" in short["manager_report"]
            assert "26W07→26W08销量8→8台" in short["manager_report"]
            assert "末周仍低于前4周" in short["manager_report"]
            assert all(q["question"] in short["manager_report"] for q in short["follow_ups"])
            assert "销额4,000.00元→3,520.00元" in brief.content[0].text
            assert "没有可展示的对照机型" in brief.content[0].text
            for item in short["provenance"]["evidence"]:
                finding = short["report"]["findings"][int(item["field_path"].split("/")[3])]
                assert finding["detail"] == item["excerpt"]
            q = data["follow_ups"][0]
            follow = await session.call_tool(tool.name, dict(request, version=data["version"], follow_up=dict(
                analysis_id=data["analysis_id"], question=q["question"])))
            assert follow.structuredContent["reply"] == q
            brief_reply = await session.call_tool(tool.name, dict(request, compact=True, version=data["version"],
                                                   follow_up=dict(analysis_id=data["analysis_id"], question=q["question"])))
            assert brief_reply.content[0].text == q["answer"]
            overview = await session.call_tool(tool.name, {"own": "A", "sibling": "B"})
            assert overview.structuredContent["other"]["identity"]["sku"] == "B"
            missing = await session.call_tool(tool.name, dict(request, sibling="X"))
            assert missing.isError
    asyncio.run(run())
