import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.battlefield_strength import read_battlefield_strength
from catforge_gtm.new_product import NewProductPlan, build_new_product_plan
from catforge_gtm.product_layout import project_product_layout
from catforge_gtm.product_value_report import ValueMapInput, ValueMapRequest
from test_product_layout import _maps, bundle, sized, snap, valued  # noqa: F401
from test_transport import client


def test_candidates_require_overlap_on_exact_question_and_scope(valued):
    rows = valued.catalog.retail["X"]
    valued.catalog.retail["X"] = tuple(r.model_copy(update={"amount": Decimal(500)})
                                      if (r.week, r.channel) == ("26W03", "电商") else r for r in rows)
    study, product, consumer = _maps(valued)
    layout = project_product_layout(valued, study, product, consumer, "电商")
    strength = read_battlefield_strength(study, product, valued.catalog.grant.own, market="厨房", channel="电商")
    result = build_new_product_plan(study, layout, consumer, strength, market="厨房", channel="电商")
    assert result == NewProductPlan.model_validate_json(result.model_dump_json())
    candidate, = result.candidates
    assert candidate.position.value == "VALUE2" and candidate.position.observed_revenue == 500
    assert candidate.references[0].sku == "X" and candidate.references[0].evidence_ids
    assert candidate.position.status == "observed_gap" and result.market_observation.current.units == 8
    other = next(label for label in ("低", "高") if label != candidate.position.band)
    assert not build_new_product_plan(study, layout, consumer, strength, market="厨房", channel="电商",
                                     band=other).candidates
    with pytest.raises(ValueError, match="不一致"):
        build_new_product_plan(study, layout, consumer, strength.model_copy(update={"version": "other"}),
                               market="厨房", channel="电商")
    own = valued.catalog.grant.own
    all_channels = read_battlefield_strength(study, product, own, market="厨房")
    assert build_new_product_plan(study, layout, consumer, all_channels, market="厨房", channel="电商") == result
    other_channel = read_battlefield_strength(study, product, own, market="厨房", channel="另渠道")
    wider_market = read_battlefield_strength(study, product, own, channel="电商")
    incomplete = strength.model_copy(update={"battlefields": strength.battlefields[1:]})
    for supplied, message in ((other_channel, "渠道"), (wider_market, "战场范围"), (incomplete, "战场范围")):
        with pytest.raises(ValueError, match=message):
            build_new_product_plan(study, layout, consumer, supplied, market="厨房", channel="电商")


def test_new_product_mcp_and_older_value_request_signature(valued):
    legacy = dict(category_code="REFRIGERATOR")
    assert ValueMapRequest(**legacy).model_dump(exclude={"market", "channel", "field"}) == ValueMapInput(**legacy).model_dump()
    args = dict(legacy, view="new_product", market="厨房", channel="电商")

    async def run():
        async with client(cli.application(valued, "fixture")) as session:
            tool = next(x for x in (await session.list_tools()).tools if x.name == cli.VALUE_MAP.name)
            result = await session.call_tool(tool.name, args)
            assert not result.isError, result.content
            data = result.structuredContent
            assert data["new_product_plan"]["question_id"] == "PI-01"
            validate(data, tool.outputSchema)
            q = data["follow_ups"][0]
            follow = dict(analysis_id=data["analysis_id"], question=q["question"])
            reply = await session.call_tool(tool.name, dict(args, version=data["version"], follow_up=follow))
            assert reply.structuredContent["reply"] == q
            for change in ({"band": "超出"}, {"version": "stale"}, {"weeks": 2}, {"channel": "未授权"}):
                assert (await session.call_tool(tool.name, {**args, **change})).isError

    asyncio.run(run())
