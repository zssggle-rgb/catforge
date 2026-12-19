import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm.catalog import Weekly
from catforge_gtm.cli import MARKET_SIZE, application
from catforge_gtm.consumer_map import read_consumer_map
from catforge_gtm.market_environment import Environment, read_environment
from catforge_gtm.market_size import SizingFilter, read_market_study
from test_consumer_map import _link_tasks
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def _prepared(sized):
    _link_tasks(sized)
    sized.catalog.retail["X"] = tuple(
        r.model_copy(update={"amount": Decimal(200)}) if r.week == "26W03" and r.channel == "电商" else r
        for r in sized.catalog.retail["X"])
    return sized


def test_fixed_member_movements_and_overlaps(sized):
    snapshot = _prepared(sized)
    study, consumer = read_market_study(snapshot), read_consumer_map(snapshot)
    result = read_environment(snapshot, study, consumer)
    assert Environment.model_validate_json(result.model_dump_json()) == result
    assert result.own_members == 2 and result.coverage.members == 5
    assert result.unclassified_demand_members == 4 and result.demand_overlap_pairs == 1
    overall = result.shifts[0].channels[-1]
    assert overall.market.comparable_skus == 2 and overall.observed.current.observed_skus == 3
    assert overall.market.revenue_delta == 340 and overall.own.revenue_delta == 140
    assert overall.own_position == "lost_share" and overall.own.share_delta_pp == Decimal(-40)
    rival, = overall.gaining_rivals
    assert rival.movement.revenue_delta == 200
    a, b = [g for g in result.shifts if g.kind == "need"]
    assert a.members == b.members == ("A",)
    assert a.channels[-1].market.share_delta_pp == b.channels[-1].market.share_delta_pp == -40
    assert not a.channels[0].evidence_ids and a.channels[0].market.revenue_delta is None
    assert any(c.competition for s in result.shifts if s.kind == "battlefield" for c in s.channels)


def test_reject_watched_version_and_missing_base(sized):
    study = read_market_study(sized, SizingFilter(weeks=2))
    consumer = read_consumer_map(sized, SizingFilter(weeks=2))
    result = read_environment(sized, study, consumer)
    assert all(c.market.revenue_delta is None for shift in result.shifts for c in shift.channels)
    with pytest.raises(ValueError, match="周窗"):
        read_environment(sized, study, read_consumer_map(sized))


def test_environment_mcp_use_same_scope_and_pagination(sized):
    async def run():
        async with client(application(_prepared(sized), "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == MARKET_SIZE.name)
            query = dict(category_code="REFRIGERATOR", view="environment", channel="电商", limit=1)
            report = await session.call_tool(tool.name, query)
            assert not report.isError
            data = report.structuredContent
            validate(data, tool.outputSchema)
            assert data["shifts"][0]["kind"] == "scope" and data["next_offset"] == 1
            page = await session.call_tool(tool.name, dict(query, offset=1, version=data["version"]))
            assert page.structuredContent["shifts"][0]["kind"] == "market"
            assert page.structuredContent["highlights"] == data["highlights"]
            q = data["follow_ups"][0]
            resumed = await session.call_tool(tool.name, dict(query, version=data["version"], follow_up=dict(
                analysis_id=data["analysis_id"], question=q["question"])))
            assert resumed.structuredContent["reply"] == q
            assert (await session.call_tool(tool.name, dict(query, offset=1))).isError

    asyncio.run(run())
