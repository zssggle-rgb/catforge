import asyncio

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.battlefield_strength import read_battlefield_strength
from catforge_gtm.market_size import MarketSlice, SizingFilter, read_market_study
from catforge_gtm.portfolio import read_portfolio
from catforge_gtm.portfolio_plan import PortfolioPlan, build_portfolio_plan
from catforge_gtm.product_layout import project_product_layout
from test_product_layout import _maps, bundle, sized, snap, valued  # noqa: F401
from test_transport import client


def test_market_scope_and_distinct_portfolio_and_layout_windows(valued):
    latest, value, demand = _maps(valued)
    layout = project_product_layout(valued, latest, value, demand, "电商")
    strength = read_battlefield_strength(latest, value, valued.catalog.grant.own, market="厨房", channel="电商")
    rolling = read_market_study(valued, SizingFilter(weeks=2))
    portfolio = read_portfolio(valued, rolling, MarketSlice(market="厨房"), channel="电商")
    plan = build_portfolio_plan(rolling, layout, portfolio, strength, market="厨房", channel="电商")
    assert plan.model_dump(mode="json") == PortfolioPlan.model_validate_json(plan.model_dump_json()).model_dump(mode="json")
    assert plan.layout_week == "26W03" and plan.business.windows.current == ("26W02", "26W03")
    assert all(r.market_position.role == "own" for r in plan.roles)
    assert len(plan.roles) == plan.business.portfolio_coverage.members
    assert plan.unknown_series and all(r.role == "verify" for r in plan.roles)
    with pytest.raises(ValueError, match="不一致"):
        build_portfolio_plan(rolling, layout, portfolio, strength.model_copy(update={"version": "other"}),
                             market="厨房", channel="电商")


def test_strength_must_cover_selected_market_battlefields_channel_and_price_bands(valued):
    latest, value, demand = _maps(valued)
    layout = project_product_layout(valued, latest, value, demand, "电商")
    rolling = read_market_study(valued, SizingFilter(weeks=2))
    portfolio = read_portfolio(valued, rolling, MarketSlice(market="厨房"), channel="电商")
    own = valued.catalog.grant.own
    strength = read_battlefield_strength(latest, value, own, market="厨房")
    assert build_portfolio_plan(rolling, layout, portfolio, strength, market="厨房", channel="电商").roles
    other_channel = read_battlefield_strength(latest, value, own, market="厨房", channel="另渠道")
    wider_market = read_battlefield_strength(latest, value, own, channel="电商")
    first, *remaining = strength.battlefields
    channels = tuple(row.model_copy(update={"price_cells": row.price_cells[1:]}) if row.channel == "电商" else row
                     for row in first.channels)
    for supplied, message in (
        (other_channel, "渠道"),
        (wider_market, "战场范围"),
        (strength.model_copy(update={"battlefields": tuple(remaining)}), "战场范围"),
        (strength.model_copy(update={"battlefields": (first.model_copy(update={"member_skus": ()}), *remaining)}), "授权成员"),
        (strength.model_copy(update={"battlefields": (first.model_copy(update={"channels": channels}), *remaining)}), "价带"),
    ):
        with pytest.raises(ValueError, match=message):
            build_portfolio_plan(rolling, layout, portfolio, supplied, market="厨房", channel="电商")


def test_portfolio_plan_mcp_reuses_market_size(valued):
    args = dict(category_code="REFRIGERATOR", view="portfolio_plan", channel="电商", weeks=2)

    async def run():
        async with client(cli.application(valued, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)
            response = await session.call_tool(tool.name, args)
            assert not response.isError, response.content
            data = response.structuredContent
            validate(data, tool.outputSchema)
            assert data["portfolio_plan"]["question_id"] == "PI-03"
            assert len(data["portfolio_plan"]["roles"]) == len(valued.catalog.grant.own)
            q = data["follow_ups"][0]
            follow = dict(analysis_id=data["analysis_id"], question=q["question"])
            reply = await session.call_tool(tool.name, dict(args, version=data["version"], follow_up=follow))
            assert reply.structuredContent["reply"] == q
            for change in ({"channel": None}, {"version": "stale"}, {"category_code": "TV"}):
                assert (await session.call_tool(tool.name, {**args, **change})).isError

    asyncio.run(run())
