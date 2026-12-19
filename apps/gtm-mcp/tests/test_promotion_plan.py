import asyncio
from dataclasses import replace

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.promotion_plan import PromotionInput, PromotionPlan, read_promotion_plan
from test_market_size import bundle, sized, snap
from test_retail import period
from test_transport import client


@pytest.fixture
def promotional(sized):
    weeks = tuple(f"26W{i:02}" for i in range(1, 9))
    sized.catalog.retail["A"] = tuple(period("A", week, 30, 3000, "电商") for week in weeks)
    sized.catalog.retail["B"] = tuple(period("B", week, 20, 1800, "电商") for week in weeks)
    return replace(sized, weekly_edition=sized.weekly_edition.model_copy(update={"weeks": weeks}))


BRIEF = {
    "objective": "inventory", "duration_weeks": 2, "seller_budget_cny": "700",
    "items": [{"sku": "A", "sibling": "B", "page_price_cny": "130", "regular_hand_price_cny": "100",
               "can_stack": True, "discounts": [{"mechanism": "shop_coupon", "amount_cny": "10", "seller_cny": "8"},
                                                {"mechanism": "platform_coupon", "amount_cny": "5", "seller_cny": "0"}]}],
}


def test_promotion_trial_reference_and_budget(promotional):
    study = read_market_study(promotional, SizingFilter(weeks=4))
    brief = PromotionInput.model_validate(BRIEF)
    result = read_promotion_plan(promotional, study, "电商", brief)
    assert result == PromotionPlan.model_validate_json(result.model_dump_json())
    item, = result.items
    assert item.offer.page_price_cny == 130 and item.offer.regular_hand_price_cny == 100
    assert item.promotional_hand_price_cny == 85 and item.revenue_reference_cny == 6000
    assert item.revenue_neutral_units == 71 and item.seller_outlay_at_neutral_cny == 568
    assert item.sibling_price_order_changes is True and result.within_declared_budget is True
    assert result.status == "draft"

    budget = brief.model_copy(update={"seller_budget_cny": 200})
    cost_risk = read_promotion_plan(promotional, study, "电商", budget)
    assert cost_risk.status == "partial" and cost_risk.within_declared_budget is False
    no_stack = brief.model_copy(update={"items": (brief.items[0].model_copy(update={"can_stack": None}),)})
    incomplete = read_promotion_plan(promotional, study, "电商", no_stack)
    assert incomplete.status == "partial" and incomplete.items[0].promotional_hand_price_cny is None
    assert incomplete.total_seller_outlay_at_neutral_cny is None
    with pytest.raises(ValueError, match="机型重复"):
        PromotionInput.model_validate({**BRIEF, "items": BRIEF["items"] * 2})


def test_promotion_mcp_and_authorization(promotional):
    async def run():
        async with client(cli.application(promotional, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)
            args = dict(category_code="REFRIGERATOR", view="promotion_plan", channel="电商", promotion_brief=BRIEF)
            validate(args, tool.inputSchema)
            first = await session.call_tool(tool.name, args)
            assert not first.isError
            data = first.structuredContent
            validate(data, tool.outputSchema)
            assert data["promotion_plan"]["items"][0]["revenue_neutral_units"] == "71"
            assert "活动安排" in first.content[0].text
            assert all(item in first.content[0].text for item in ("店铺券", "平台券", "568.00 元", "85.00 元", "130.00 元"))
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            next_turn = await session.call_tool(tool.name, dict(args, version=data["version"], follow_up=follow))
            assert next_turn.structuredContent["reply"] == data["follow_ups"][0]
            for bad in ({"view": "size"}, {"channel": "未知"}, {"version": "stale"},
                        {"promotion_brief": {"items": [{"sku": "X"}]}}, {"promotion_brief": None}):
                denied = await session.call_tool(tool.name, dict(args, **bad))
                assert denied.isError and not denied.structuredContent

    asyncio.run(run())
