import asyncio

import pytest
from jsonschema import validate

from catforge_gtm.brand_performance import read_brand_performance
from catforge_gtm.brand_risk import BrandRisk, read_brand_risk
from catforge_gtm.catalog import Weekly
from catforge_gtm.cli import MARKET_SIZE, application
from catforge_gtm.consumer_map import read_consumer_map
from catforge_gtm.market_environment import read_environment
from catforge_gtm.market_size import SizingFilter, read_market_study
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def _rows(snapshot):
    for sku, values in (("A", (100, 90, 80)), ("X", (100, 110, 140)), ("B", (100, 100, 100))):
        snapshot.catalog.retail[sku] = tuple(
            Weekly(sku=sku, week=f"26W{i:02}", channel="电商", quantity=1, amount=amount,
                   evidence_id=f"{sku}:{i}", source="fixture") for i, amount in enumerate(values, 1))
    return snapshot


def _risk(snapshot, selected=SizingFilter()):
    study = read_market_study(snapshot, selected)
    environment = read_environment(snapshot, study, read_consumer_map(snapshot, selected), channel="电商")
    brand = read_brand_performance(snapshot, study, "A", channel="电商")
    return read_brand_risk(snapshot, study, brand, environment)


def test_persistent_risk_has_same_three_window_cohort(sized):
    result = _risk(_rows(sized))
    assert BrandRisk.model_validate_json(result.model_dump_json()) == result
    assert result.earlier_window == ("26W01",)
    assert result.category_dependence == "selected_category_only"
    first = result.signals[0]
    assert "persistent_share_loss" in first.flags
    assert first.persistent.market_skus >= 2 and first.persistent.brand_skus == 1
    old, previous, current = first.persistent.share_pct
    assert old > previous > current
    c, = result.concentration
    assert c.gross_growth == 0 and c.largest_growth_share_pct is None
    assert c.gross_decline == 10 and c.top_three_decline_share_pct == 100


def test_no_full_history_keeps_consecutive_loss_unknown(sized):
    result = _risk(_rows(sized), SizingFilter(weeks=2))
    assert not result.earlier_window
    assert all(s.persistent is None and "persistent_share_loss" not in s.flags for s in result.signals)
    assert result.concentration[0].gross_growth is None
    study = read_market_study(sized)
    brand = read_brand_performance(sized, study, "A")
    env = read_environment(sized, study, read_consumer_map(sized))
    with pytest.raises(ValueError, match="版本"):
        read_brand_risk(sized, study, brand.model_copy(update={"version": "stale"}), env)


def test_brand_risk_pages_and_old_views(sized):
    async def run():
        async with client(application(_rows(sized), "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == MARKET_SIZE.name)
            args = dict(category_code="REFRIGERATOR", brand="A", view="brand_risk", channel="电商", limit=1)
            first = await session.call_tool(tool.name, args)
            assert not first.isError
            data = first.structuredContent
            validate(data, tool.outputSchema)
            assert data["priority_signals"] and data["next_offset"] == 1
            more = await session.call_tool(tool.name, dict(args, offset=1, version=data["version"]))
            assert more.structuredContent["concentration"] == data["concentration"]
            answer = data["follow_ups"][0]
            later = await session.call_tool(tool.name, dict(args, version=data["version"], follow_up=dict(
                analysis_id=data["analysis_id"], question=answer["question"])))
            assert later.structuredContent["reply"] == answer
            brand = await session.call_tool(tool.name, dict(args, view="brand_performance"))
            assert brand.structuredContent["question_id"] == "BA-01"
            assert (await session.call_tool(tool.name, dict(args, brand=None))).isError
    asyncio.run(run())
