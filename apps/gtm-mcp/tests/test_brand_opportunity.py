import asyncio
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.brand_opportunity import BrandOpportunity, OpportunityRules, read_brand_opportunity
from catforge_gtm.catalog import Weekly
from catforge_gtm.market_size import read_market_study
from test_knowledge import bundle
from test_market import snap
from test_market_size import brand_sized, sized
from test_transport import client


def test_growth_candidates_share_a_deduplicated_capacity(brand_sized):
    study = read_market_study(brand_sized)
    x = next(m for m in study.market_map.members if m.sku == "X")
    members = tuple(m.model_copy(update={"fields": x.fields}) if m.sku == "A" else
                    m.model_copy(update={"brand": "甲牌"}) if m.sku == "Y" else m for m in study.market_map.members)
    rows = tuple(r.model_copy(update={"amount": Decimal(600), "quantity": Decimal(6)})
                 if r.sku == "X" and r.week == "26W03" and r.channel == "电商" else r for r in study.observations)
    rows += (Weekly(sku="Y", week="26W03", channel="电商", quantity=40, amount=4000,
                    source="test", evidence_id="Y-current"),)
    study = study.model_copy(update={"market_map": study.market_map.model_copy(update={"members": members}),
                                    "observations": rows})
    rules = OpportunityRules(min_market_revenue=100, min_matched_pct=60)
    report = read_brand_opportunity(study, "甲牌", rules, channel="电商")
    assert report == BrandOpportunity.model_validate_json(report.model_dump_json())
    assert [row.status for row in report.rows] == ["growth_candidate"] * 3
    assert report.footprints[0].members == 3
    assert report.footprints[0].observed_capacity.current.revenue == Decimal("999.999")
    assert report.rows[0].position.market_growth.revenue_pct > 0
    strict = read_brand_opportunity(study, "甲牌", OpportunityRules(min_market_revenue=100, min_matched_pct=100),
                                    channel="电商")
    base = next(row for row in strict.rows if not row.position.field)
    assert base.status == "unknown" and base.missing
    assert len(strict.footprints) == 1 and strict.footprints[0].members == 2


def test_opportunity_protocol(brand_sized):
    async def run():
        async with client(cli.application(brand_sized, "fixture")) as session:
            args = dict(category_code="REFRIGERATOR", brand="甲牌", view="opportunity", channel="电商", limit=1)
            result = await session.call_tool(cli.MARKET_SIZE.name, args)
            assert not result.isError
            data = result.structuredContent
            validate(data, cli.MARKET_SIZE.outputSchema)
            assert data["question_id"] == "MR-02" and data["row_count"] == 3
            assert "增长空间分布" in result.content[0].text
            assert data["rows"][0]["status"] == "unknown"
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            second = await session.call_tool(cli.MARKET_SIZE.name, dict(args, follow_up=follow, version=data["version"]))
            assert second.structuredContent["reply"] == data["follow_ups"][0]
            for bad in (dict(args, brand=None), dict(args, market="未知"), dict(args, view="size", rules={}),
                        dict(args, rules={"min_matched_pct": 0}), dict(args, rules={"slow_growth_pct": 20})):
                assert (await session.call_tool(cli.MARKET_SIZE.name, bad)).isError

    asyncio.run(run())


def test_opportunity_rules_validate_order():
    with pytest.raises(ValueError, match="低增长阈值"):
        OpportunityRules(fast_growth_pct=2, slow_growth_pct=3)
