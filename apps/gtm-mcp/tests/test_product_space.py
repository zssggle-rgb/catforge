import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.product_space import ProductSpace, SpaceSelection, read_product_space
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


@pytest.fixture
def space_sized(sized):
    for sku, qty in (("B", 2), ("X", 6)):
        sized.catalog.retail[sku] = tuple(row.model_copy(update={"quantity": Decimal(qty),
                                                                "amount": Decimal(qty * 100)})
                                         if row.week == "26W03" and row.channel == "电商" else row
                                         for row in sized.catalog.retail[sku])
    return sized


def test_space_uses_comparable_volume_and_price(space_sized):
    result = read_product_space(space_sized, "A型-1", lookup="model", channel="电商")
    assert result == ProductSpace.model_validate_json(result.model_dump_json())
    row, = result.scenarios
    assert row.price_band == "高" and len(row.comparable_peers) == 2
    assert row.comparable_units == row.observed_market_units == 11
    assert row.reference_basis == "peer_median" and row.added_units == 1 and row.added_revenue == 100
    specified = read_product_space(space_sized, "A", channel="电商", selection=SpaceSelection(target_share_pct=50))
    row, = specified.scenarios
    assert row.reference_basis == "user_target" and row.added_units == Decimal("2.5") and row.added_revenue == 250
    no_increase = read_product_space(space_sized, "A", channel="电商", selection=SpaceSelection(target_share_pct=0))
    assert no_increase.scenarios[0].added_units == 0


def test_space_union_and_missing_reference(space_sized):
    union = read_product_space(space_sized, "X", channel="电商", selection=SpaceSelection(reference_fields=("M1", "M2")))
    row, = union.scenarios
    assert row.selected_members == 1 and row.observed_market_units == 6
    assert "少于两款" in row.missing and row.added_units is None
    assert read_product_space(space_sized, "X", channel="另渠道").scenarios[0].added_units is None
    assert not read_product_space(space_sized, "Y").scenarios
    with pytest.raises(ValueError, match="直接战场"):
        read_product_space(space_sized, "A", selection=SpaceSelection(reference_fields=("M1",)))


def test_space_uses_existing_mcp(space_sized):
    async def run():
        async with client(cli.application(space_sized, "fixture")) as session:
            args = dict(category_code="REFRIGERATOR", view="space", sku="A", channel="电商", target_share_pct=50)
            result = await session.call_tool(cli.MARKET.name, args)
            assert not result.isError
            data = result.structuredContent
            validate(data, cli.MARKET.outputSchema)
            assert data["question_id"] == "MR-06" and data["scenarios"][0]["added_units"] == "2.5"
            assert "情景增量" in result.content[0].text
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            replay = await session.call_tool(cli.MARKET.name, dict(args, version=data["version"], follow_up=follow))
            assert replay.structuredContent["reply"] == data["follow_ups"][0]
            for bad in (dict(args, target_share_pct=110), dict(args, view="position"),
                        dict(args, reference_fields=["M1", "M1"])):
                assert (await session.call_tool(cli.MARKET.name, bad)).isError

    asyncio.run(run())
