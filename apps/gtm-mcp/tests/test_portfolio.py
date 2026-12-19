import asyncio

import pytest
from jsonschema import validate

from catforge_gtm.catalog import Material
from catforge_gtm.cli import MARKET_SIZE, application
from catforge_gtm.market_size import MarketSlice, SizingFilter, read_market_study
from catforge_gtm.portfolio import Portfolio, read_portfolio
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def test_portfolio_matched_contribution_and_price_band_moves(sized):
    sized.catalog.materials["A"] = (
        Material(kind="parameter", label="product_series", value="系列示例", evidence_id="series", source="fixture"),
        Material(kind="parameter", label="online_week", value="2026年01周", evidence_id="online", source="fixture"),
    )
    sized.catalog.materials["B"] = (
        Material(kind="parameter", label="product_series", value="-", evidence_id="series-missing", source="fixture"),
        Material(kind="parameter", label="three_series_brand", value=" ", evidence_id="blank", source="fixture"),
    )
    study = read_market_study(sized)
    report = read_portfolio(sized, study, channel="电商")
    assert Portfolio.model_validate_json(report.model_dump_json()) == report
    assert report.category_coverage.members == 5 and report.portfolio_coverage.members == 2
    members = {m.sku: m for m in report.members}
    assert members["A"].series == "系列示例" and members["A"].online_cohort == "registered_before"
    assert members["B"].series is None and members["B"].registered_online_week is None
    assert {r.evidence_id for r in members["B"].metadata} == {"series-missing", "blank"}
    channel, = report.channels
    assert channel.market.current.units == 8 and channel.own.current.units == 4
    assert channel.own.current.observed_skus == 2 and channel.own.previous.observed_skus == 1
    assert channel.matched_change.units_delta == 1 and channel.matched_change.revenue_delta == 140
    a, b = channel.products
    assert a.matched_change == channel.matched_change and a.observed_turn == "positive_in_both"
    assert b.observed_turn == "first_positive_in_window" and b.matched_change is None
    assert b.previous.units is None and b.first_positive.week == "26W03"
    bands = {r.label: r.matched_change for r in channel.groups if r.dimension == "price_band"}
    assert bands["厨房 · 低"].revenue_delta == -160
    assert bands["厨房 · 高"].revenue_delta == 300
    for axis in {g.dimension for g in channel.groups}:
        changes = [r.matched_change for r in channel.groups if r.dimension == axis and r.matched_change]
        assert sum(c.revenue_delta for c in changes) == channel.matched_change.revenue_delta
        assert sum(c.units_delta for c in changes) == channel.matched_change.units_delta
    assert {g.label for g in channel.groups if g.dimension == "series"} == {"A · 系列示例", "系列未知"}


def test_portfolio_empty_cohort_and_stale_ledger(sized):
    study = read_market_study(sized, SizingFilter(weeks=2))
    report = read_portfolio(sized, study, channel="电商")
    assert report.channels[0].matched_change is None
    assert read_portfolio(sized, study, MarketSlice(market="厨房", fields=("M1",))).portfolio_coverage.members == 0
    with pytest.raises(ValueError, match="没有该品牌"):
        read_portfolio(sized, study, brand="市场外品牌")
    map_ = study.market_map.model_copy(update={"version": "stale"})
    with pytest.raises(ValueError, match="范围或版本"):
        read_portfolio(sized, study.model_copy(update={"market_map": map_}))


def test_portfolio_mcp_and_paged_sku_coverage(sized):
    async def run():
        async with client(application(sized, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == MARKET_SIZE.name)
            args = dict(category_code="REFRIGERATOR", view="portfolio", channel="电商", limit=1)
            first = await session.call_tool(tool.name, args)
            assert not first.isError
            data = first.structuredContent
            validate(data, tool.outputSchema)
            assert data["members"][0]["sku"] == "A"
            assert data["channels"][0]["next_offset"] == 1
            second = await session.call_tool(tool.name, dict(args, offset=1, version=data["version"]))
            assert second.structuredContent["members"][0]["sku"] == "B"
            assert second.structuredContent["channels"][0]["groups"] == data["channels"][0]["groups"]
            follow_up = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            follow = await session.call_tool(tool.name, dict(args, version=data["version"], follow_up=follow_up))
            assert follow.structuredContent["reply"] == data["follow_ups"][0]
            denied = await session.call_tool(tool.name, dict(args, offset=1))
            assert denied.isError

    asyncio.run(run())
