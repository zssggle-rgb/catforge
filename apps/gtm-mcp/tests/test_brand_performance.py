import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm.brand_performance import BrandPerformance, read_brand_performance
from catforge_gtm.cli import MARKET_SIZE, application
from catforge_gtm.market_size import read_market_study
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def test_same_brand_comparable_growth_and_denominator(sized):
    study = read_market_study(sized)
    result = read_brand_performance(sized, study, "A", channel="电商")
    assert BrandPerformance.model_validate_json(result.model_dump_json()) == result
    assert result.market_members == 5 and result.brand_members == result.brand_own_members == 1
    channel, = result.channels
    assert channel.current_position.brand.revenue == 300
    assert channel.current_position.brand.revenue_share_pct != channel.matched.current.revenue_share_pct
    matched = channel.matched
    assert matched.revenue_growth_pct == Decimal("87.5") and matched.units_growth_pct == 50
    assert matched.current.average_cny == 100 and matched.average_delta_cny == 20
    assert matched.current.revenue_share_pct == 100 and matched.revenue_share_delta_pp == 0
    assert channel.products[0].matched_change.revenue_delta == 140
    assert channel.base_markets[0].change.revenue_delta == 140
    assert channel.series[0].matched_change.revenue_delta == 140


def test_brand_membership_is_separate_and_zero_base_rates_are_null(sized):
    study = read_market_study(sized)
    result = read_brand_performance(sized, study, "X", channel="另渠道")
    assert result.brand_own_members == 0 and result.brand_members == 1
    channel, = result.channels
    m = channel.matched
    assert m.previous.units == 0 and m.previous.revenue == 0 and m.previous.average_cny is None
    assert m.revenue_growth_pct is None and m.units_growth_pct is None and m.revenue_share_delta_pp is None
    assert channel.products[0].matched_change.units_delta == 1
    with pytest.raises(ValueError, match="未找到授权主品牌"):
        read_brand_performance(sized, study, "unlisted")


def test_brand_performance_and_position_keep_separate_mcp_routes(sized):
    async def run():
        async with client(application(sized, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == MARKET_SIZE.name)
            args = {"category_code": "REFRIGERATOR", "brand": "A", "channel": "电商"}
            position = await session.call_tool(tool.name, args)
            assert position.structuredContent["rows"] and "channels" not in position.structuredContent
            query = dict(args, view="brand_performance")
            report = await session.call_tool(tool.name, query)
            assert not report.isError
            data = report.structuredContent
            validate(data, tool.outputSchema)
            assert data["channels"][0]["base_markets"] and data["members"][0]["sku"] == "A"
            question = data["follow_ups"][0]
            again = await session.call_tool(tool.name, dict(query, version=data["version"], follow_up=dict(
                analysis_id=data["analysis_id"], question=question["question"])))
            assert again.structuredContent["reply"] == question
            assert (await session.call_tool(tool.name, dict(query, brand=None))).isError

    asyncio.run(run())
