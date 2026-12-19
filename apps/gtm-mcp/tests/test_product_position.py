import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.categories import RoutingError
from catforge_gtm.market_size import SizingFilter
from catforge_gtm.product_position import ProductPosition, read_product_position
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def test_position_uses_each_fields_own_denominator(sized):
    product = read_product_position(sized, "X型-1", lookup="model", channel="电商")
    assert product == ProductPosition.model_validate_json(product.model_dump_json())
    assert product == read_product_position(sized, "X", channel="电商")
    assert product.role == "competitor"
    base, left, right = product.places
    assert (base.field, left.field, right.field) == (None, "M1", "M2")
    assert product.retail[0].retail.units == 4 and product.retail[0].retail.revenue is None
    assert base.units_share_pct == 50 and left.units_share_pct == right.units_share_pct == 100
    assert base.units_rank == left.units_rank == right.units_rank == 1
    assert base.revenue_rank is None and base.ranked_revenue_skus == 2
    assert left.ranked_revenue_skus == 0 and left.size.current.revenue is None
    assert base.size.growth.units_pct == 50 and left.size.growth.units_pct is None
    assert base.size.current.revenue == Decimal("399.999")


def test_supplement_and_unassigned_stay_visible(sized):
    base = read_product_position(sized, "B", SizingFilter(weeks=2), channel="电商")
    assert base.product.source == "supplement" and len(base.places) == 1
    assert base.retail[0].retail.units is None and base.retail[0].retail.reported_volume_weeks == 1
    assert base.places[0].units_rank is None and base.places[0].units_share_pct is None
    unresolved = read_product_position(sized, "Y")
    assert unresolved.product.source == "unassigned" and not unresolved.places and unresolved.retail
    for sku, kwargs in (("C", {}), ("X", {"channel": "不存在"}), ("X", {"version": "stale"})):
        with pytest.raises(RoutingError):
            read_product_position(sized, sku, **kwargs)


def test_product_mcp_reports_position(sized):
    async def run():
        async with client(cli.application(sized, "fixture")) as session:
            args = dict(category_code="REFRIGERATOR", view="position", sku="X", channel="电商")
            result = await session.call_tool(cli.MARKET.name, args)
            assert not result.isError
            validate(result.structuredContent, cli.MARKET.outputSchema)
            data = result.structuredContent
            assert data["question_id"] == "MR-05" and len(data["places"]) == 3
            assert "单款市场位置" in result.content[0].text
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            second = await session.call_tool(cli.MARKET.name, dict(args, version=data["version"], follow_up=follow))
            assert second.structuredContent["reply"] == data["follow_ups"][0]
            for bad in (dict(args, sku=None), dict(args, band="高"), dict(args, market="厨房"),
                        dict(args, offset=1), dict(args, category_code="TV")):
                assert (await session.call_tool(cli.MARKET.name, bad)).isError

    asyncio.run(run())
