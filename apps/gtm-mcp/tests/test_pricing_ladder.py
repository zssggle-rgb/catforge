import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.catalog import Weekly
from catforge_gtm.portfolio import read_portfolio
from catforge_gtm.pricing_ladder import PricingLadder, build_pricing_ladder
from catforge_gtm.product_layout import LayoutCombination, project_product_layout
from test_product_layout import _maps, bundle, sized, snap, valued
from test_transport import client


def test_full_ladder_keeps_one_band_per_model_and_channel_ties(valued):
    for sku, amount in (("A", 120), ("B", 160)):
        valued.catalog.retail[sku] += (Weekly(sku=sku, week="26W03", channel="另渠道", quantity=1, amount=amount,
                                              source="fixture", evidence_id=f"compare:{sku}"),)
    study, value, consumer = _maps(valued)
    layout = project_product_layout(valued, study, value, consumer, "电商")
    portfolio = read_portfolio(valued, study, channel="电商")
    extra = LayoutCombination(value="VALUE2", need="task:choice/1", question_nodes=("test",))
    a, b = layout.members["A"], layout.members["B"]
    layout = layout.model_copy(update={"members": {**layout.members,
        "A": a.model_copy(update={"series": "示例系列", "pairs": (*a.pairs, extra)}),
        "B": b.model_copy(update={"series": "示例系列", "pairs": a.pairs}),
    }})
    own_ids = {"A", "B"}
    market = study.market_map.model_copy(update={"members": tuple(m.model_copy(update={"brand": "示例品牌"})
                                             if m.sku in own_ids else m for m in study.market_map.members)})
    study = study.model_copy(update={"market_map": market})
    result = build_pricing_ladder(study, portfolio, layout, compare_channel="另渠道")
    assert result == PricingLadder.model_validate_json(result.model_dump_json())
    assert set(result.members) == {"A", "B", "X", "Y", "Z"}
    assert result.members["A"].band == "高" and result.members["B"].band == "低"
    assert result.members["B"].price_cny == Decimal("99.999")
    assert result.members["X"].price_cny is None and result.members["X"].compare_price_cny == 140
    assigned = [sku for band in result.tiers for sku in band.market_members]
    assert sorted(assigned) == ["A", "B"] and set(result.unknown_band) == {"X", "Y", "Z"}
    series, = result.series_ranges
    assert series.priced_skus == ("B", "A") and series.highest_observed_cny == 100
    pair, = result.adjacent
    assert pair.alternate_order == "ties_or_reverses" and pair.upper_observed_only == ((extra.value, extra.need),)
    assert pair.shared_value_needs and pair.coverage == "both_linked" and pair.basis == "confirmed_series"
    assert pair.promotion_reference is None  # The exact observed gap is smaller than one cent.
    assert result.market_observed.revenue == Decimal("399.999")
    with pytest.raises(ValueError, match="同版布局"):
        build_pricing_ladder(study, portfolio, layout.model_copy(update={"version": "another"}))

    repriced = study.model_copy(update={"observations": tuple(row.model_copy(update={"amount": Decimal(330)})
        if (row.week, row.channel, row.sku) == ("26W03", "电商", "A") else row for row in study.observations)})
    revised_portfolio = read_portfolio(valued, repriced, channel="电商")
    price_range = build_pricing_ladder(repriced, revised_portfolio, layout).adjacent[0].promotion_reference
    assert price_range.minimum_cny == Decimal("100.00") and price_range.maximum_cny == Decimal("109.99")
    unknown = layout.model_copy(update={"members": {key: node.model_copy(update={"series": None})
                                                    for key, node in layout.members.items()}})
    fallback = build_pricing_ladder(study, portfolio, unknown)
    assert not fallback.series_ranges and fallback.brand_market_ranges[0].priced_skus == ("B", "A")
    assert fallback.adjacent[0].basis == "brand_market_reference" and fallback.adjacent[0].series is None


def test_pricing_mcp_single_week_and_full_scope(valued):
    async def run():
        async with client(cli.application(valued, "fixture")) as session:
            args = dict(category_code="REFRIGERATOR", view="pricing_ladder", channel="电商", compare_channel="另渠道")
            validate(args, cli.MARKET_SIZE.inputSchema)
            result = await session.call_tool(cli.MARKET_SIZE.name, args)
            assert not result.isError
            data = result.structuredContent
            validate(data, cli.MARKET_SIZE.outputSchema)
            assert len(data["pricing_ladder"]["members"]) == 5
            assert "常规价与活动价核对" in result.content[0].text
            for updates in ({"weeks": 2}, {"compare_channel": "电商"}, {"market": "厨房"}, {"version": "old"},
                            {"brand": "未知"}, {"view": "size"}):
                denied = await session.call_tool(cli.MARKET_SIZE.name, dict(args, **updates))
                assert denied.isError and not denied.structuredContent

    asyncio.run(run())
