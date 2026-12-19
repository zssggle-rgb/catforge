import asyncio
from decimal import Decimal

from jsonschema import validate

from catforge_gtm.business_performance import read_business_performance
from catforge_gtm.catalog import Selector
from catforge_gtm.cli import PERFORMANCE, application
from catforge_gtm.price_adjustment import PriceAdjustment, build_price_adjustment
from catforge_gtm.sample import sample
from test_retail import period
from test_transport import client


def trials():
    snap = sample()
    snap.catalog.retail = {
        "A": tuple(period("A", f"26W{i:02}", 25, 2500) for i in range(1, 9)),
        "B": tuple(period("B", f"26W{i:02}", 25, 2600) for i in range(1, 9)),
    }
    return snap


def test_revenue_neutral_threshold_and_sibling_order():
    snap = trials()
    own = read_business_performance(snap, Selector(role="own", value="A"), channel="专业")
    sibling = read_business_performance(snap, Selector(role="own", value="B"), channel="专业")
    plan = build_price_adjustment(own, "专业", step_pct=Decimal(5), sibling=sibling)
    assert plan == PriceAdjustment.model_validate_json(plan.model_dump_json())
    hold, raise_price, lower_price = plan.price_options
    assert (hold.test_price_cny, hold.revenue_neutral_units) == (100, 100)
    assert (raise_price.test_price_cny, raise_price.revenue_neutral_units) == (105, 96)
    assert (lower_price.test_price_cny, lower_price.revenue_neutral_units) == (95, 106)
    assert raise_price.constant_volume_revenue_cny == 10500 and lower_price.required_units_change_pct == 6
    assert raise_price.sibling_price_order_changes is True and lower_price.sibling_price_order_changes is False
    assert plan.status == "partial" and plan.market_position is None and plan.competitor is None


def test_mcp_one_view_and_legacy_performance():
    async def run():
        snap = trials()
        async with client(application(snap, "fixture")) as session:
            args = dict(own="A", channel="专业", view="price_adjustment", sibling="B", price_step_pct="10")
            result = await session.call_tool(PERFORMANCE.name, args)
            assert not result.isError
            data = result.structuredContent
            validate(args, PERFORMANCE.inputSchema)
            validate(data, PERFORMANCE.outputSchema)
            assert data["price_adjustment"]["price_options"][2]["revenue_neutral_units"] == "112"
            assert "复查及恢复" in result.content[0].text
            alias = await session.call_tool(PERFORMANCE.name, dict(args, lookup="model",
                own=snap.catalog.view("A").model, sibling=snap.catalog.view("B").model))
            assert alias.structuredContent == data
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            continued = await session.call_tool(PERFORMANCE.name, dict(args, version=snap.version, follow_up=follow))
            assert continued.structuredContent["reply"] == data["follow_ups"][0]
            snap.catalog.retail["A"] = snap.catalog.retail["A"][:-1]
            missing = await session.call_tool(PERFORMANCE.name, args)
            assert missing.structuredContent["status"] == "unavailable"
            assert not missing.structuredContent["price_adjustment"]["price_options"]
            for bad in (dict(channel=None), dict(channel="无"), dict(own="X"), dict(version="stale"),
                        dict(price_step_pct="0"), dict(sibling="A"), dict(view="business_performance")):
                denied = await session.call_tool(PERFORMANCE.name, dict(args, **bad))
                assert denied.isError and not denied.structuredContent

    asyncio.run(run())
