import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.brand_position import BrandPosition, read_brand_position
from catforge_gtm.catalog import Weekly, canonical_hash
from catforge_gtm.market_competition import concentration
from catforge_gtm.market_size import (Component, MarketSlice, MarketStudy, SizingFilter, battlefield_intersections,
                                     channel_sizes, composition, coverage_counts, market_members, read_market_study)
from catforge_gtm.market_size_report import SizingData
from catforge_gtm.products import PairRequest, compare
from catforge_gtm.retail import MarketBands, WeeklyEdition
from test_knowledge import bundle
from test_market import snap
from test_transport import client


@pytest.fixture
def sized(snap):
    weekly = WeeklyEdition(version="1" * 64, weeks=["26W01", "26W02", "26W03"],
                           release_sha256="2" * 64, weekly_sha256="3" * 64, input_sha256="4" * 64)
    bands = MarketBands(facts=snap.scope.fact_manifest_hash, battle=snap.knowledge.versions["battlefield"].manifest_sha256,
                        summary_sha256="a" * 64, config_sha256="b" * 64, period="26W02", channels=["电商"],
                        cuts={"厨房": [100]}, labels={"厨房": ["低", "高"]})
    rows = (
        ("A", "26W02", "电商", 2, 160), ("A", "26W03", "电商", 3, 300),
        ("B", "26W03", "电商", 1, Decimal("99.999")),
        ("X", "26W02", "电商", 0, 0), ("X", "26W03", "电商", 4, None),
        ("X", "26W02", "另渠道", 0, 0), ("X", "26W03", "另渠道", 1, 140),
        ("X", "26W01", "另渠道", 100, 10000),
    )
    snap.catalog.retail = {
        sku: tuple(Weekly(sku=sku, week=week, channel=channel, quantity=qty, amount=amount,
                          source="test", evidence_id=f"{sku}:{week}:{channel}")
                   for code, week, channel, qty, amount in rows if code == sku)
        for sku in ("A", "B", "X")
    }
    return replace(snap, weekly_edition=weekly, market_bands=bands)


def test_same_week_denominator_and_unknowns(sized):
    study = read_market_study(sized)
    assert study == MarketStudy.model_validate_json(study.model_dump_json())
    assert study.windows.current == ("26W03",) and study.windows.previous == ("26W02",)
    members = market_members(study)
    coverage = coverage_counts(members)
    assert (coverage.members, coverage.unassigned, coverage.base_only, coverage.supplement) == (5, 2, 2, 1)
    other, current = channel_sizes(study, members)
    assert (current.current.expected_cells, current.current.observed_cells,
            current.current.units_cells, current.current.revenue_cells) == (5, 3, 3, 2)
    assert current.current.units == 8 and current.current.revenue == Decimal("399.999")
    assert current.growth.matched_skus == 1
    assert (current.growth.current_units, current.growth.units_pct, current.growth.revenue_pct) == (3, 50, Decimal("87.5"))
    assert other.current.revenue == 140 and other.growth.previous_units == 0 and other.growth.units_pct is None
    sku = {comp.key: comp for comp in composition(study, members, current, "sku")}
    assert sku["A"].units_share_pct == Decimal("37.5")
    assert sku["X"].revenue is None and sku["X"].revenue_share_pct is None
    assert len([row for row in sku.values() if row.observed_cells == 0]) == 2
    bands = {comp.label: comp for comp in composition(study, members, current, "price_band")}
    assert bands["厨房 · 高"].units == 3 and bands["厨房 · 低"].units == 1
    assert bands["未分档"].units == 4 and bands["未分档"].members == 3
    assert sum(item.revenue for item in bands.values() if item.revenue is not None) == current.current.revenue
    assert next(item for item in composition(study, members, current, "market") if item.key is None).units is None


def test_overlapping_fields_use_set_denominators(sized):
    study = read_market_study(sized)
    both = MarketSlice(market="厨房", fields=("M1", "M2"))
    for operation in ("intersection", "union"):
        members = market_members(study, both.model_copy(update={"operation": operation}))
        assert [m.sku for m in members] == ["X"]
        assert coverage_counts(members).memberships == 2
        assert battlefield_intersections(members) == {("M1", "M2"): 1}
        assert channel_sizes(study, members)[-1].current.units == 4
    assert market_members(study, both.model_copy(update={"operation": "left_only"})) == ()
    assert channel_sizes(study, ())[-1].current.units is None


def test_window_validation(sized):
    two = read_market_study(sized, SizingFilter(weeks=2))
    assert two.windows.current == ("26W02", "26W03") and two.windows.previous == ()
    assert all(row.growth.units_pct is None for row in channel_sizes(two, market_members(two)))
    with pytest.raises(ValueError, match="不重叠"):
        read_market_study(sized, SizingFilter(compare_week="26W03"))
    with pytest.raises(ValueError, match="未覆盖"):
        read_market_study(sized, SizingFilter(compare_week="25W03"))


def test_protocol_and_version(sized):
    async def run():
        async with client(cli.application(sized, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_market_size")
            args = {"category_code": "REFRIGERATOR", "dimension": "sku", "channel": "电商", "limit": 2}
            validate(args, tool.inputSchema)
            result = await session.call_tool(tool.name, args)
            assert not result.isError, result.content
            data = result.structuredContent
            validate(data, tool.outputSchema)
            assert "市场容量与份额" in result.content[0].text
            assert data["coverage"]["members"] == 5 and data["channels"][0]["next_offset"] == 2
            assert data["provenance"]["weekly_version"] == sized.weekly_edition.version
            old_request = dict(args, offset=0, displayed_summary=None, week=None, weeks=1,
                               compare_week=None, market=None, fields=[], operation="intersection", coverage="all")
            old_id = canonical_hash([
                "suggestions-v1", "SizingData", {key: data[key] for key in SizingData.model_fields},
                old_request, data["report"], data["follow_ups"], data["provenance"]["evidence"],
            ])
            assert data["analysis_id"] == old_id
            question = data["follow_ups"][0]["question"]
            continued = await session.call_tool(tool.name, dict(args, view="size", brand=None, version=data["version"],
                                                follow_up={"analysis_id": old_id, "question": question}))
            assert not continued.isError and continued.structuredContent["reply"] == data["follow_ups"][0]
            second = await session.call_tool(tool.name, dict(args, offset=2, version=data["version"]))
            assert not second.isError and second.structuredContent["channels"][0]["next_offset"] == 4
            for bad in (dict(args, version="stale"), dict(args, market="未知"), dict(args, channel="未知"),
                        dict(args, offset=2), dict(args, category_code="TV")):
                assert (await session.call_tool(tool.name, bad)).isError

        async with client(cli.application(replace(sized, weekly_edition=None), "fixture")) as session:
            assert cli.MARKET_SIZE.name not in {t.name for t in (await session.list_tools()).tools}

    asyncio.run(run())


@pytest.fixture
def brand_sized(sized):
    for sku, brand in (("A", "甲牌"), ("B", "乙牌"), ("X", "丙牌")):
        product = sized.catalog.products[sku]
        sized.catalog.products[sku] = product.model_copy(update={"brand": brand, "sub_brand": "同名系列"})
    sized.catalog.retail["B"] = (sized.catalog.retail["B"][0].model_copy(update={"quantity": Decimal(3)}),)
    return sized


def test_brand_position_uses_price_slice_and_competition_ranks(brand_sized):
    study = read_market_study(brand_sized)
    result = read_brand_position(study, "甲牌")
    assert result == BrandPosition.model_validate_json(result.model_dump_json())
    home = next(r for r in result.rows if not r.market and r.channel == "电商")
    assert home.brand.units == 3 and home.units_rank == 2 and home.brands_with_units == 3
    assert home.brand.revenue == 300 and home.revenue_rank == 1 and home.brands_with_revenue == 2
    assert home.denominator.revenue == Decimal("399.999")
    high = next(r for r in result.rows if r.band == "高")
    assert high.denominator.revenue == 300 and high.denominator.expected_cells is None
    assert high.revenue_rank == 1 and high.brand.revenue_share_pct == 100
    assert high.relative_position == "above_channel_baseline"
    low = next(r for r in result.rows if r.band == "低")
    assert low.relative_position == "unknown" and low.brand is None and low.revenue_rank is None
    field = next(r for r in result.rows if r.field and r.channel == "另渠道")
    assert field.brand is None and field.denominator.revenue == 140
    other = read_brand_position(study, "乙牌", channel="电商")
    assert other.rows[0].units_rank == home.units_rank == 2
    with pytest.raises(ValueError, match="授权主品牌"):
        read_brand_position(study, "同名系列")


def test_brand_view_protocol(brand_sized):
    async def run():
        async with client(cli.application(brand_sized, "fixture")) as session:
            args = {"category_code": "REFRIGERATOR", "brand": "甲牌", "channel": "电商", "limit": 1}
            first = await session.call_tool(cli.MARKET_SIZE.name, args)
            assert not first.isError
            data = first.structuredContent
            validate(data, cli.MARKET_SIZE.outputSchema)
            assert data["question_id"] == "MR-01" and data["next_offset"] == 1
            assert data["rows"][0]["units_rank"] == 2
            assert "市场地位图" in first.content[0].text
            assert "观察销量" in first.content[0].text and "销量份额" in first.content[0].text
            assert "销量第 2/3" in first.content[0].text and "销额第 1/2" in first.content[0].text
            second = await session.call_tool(cli.MARKET_SIZE.name, dict(args, offset=1, version=data["version"]))
            assert not second.isError and second.structuredContent["rows"][0]["market"] == "厨房"
            args_without_channel = {key: value for key, value in args.items() if key != "channel"}
            mixed = await session.call_tool(cli.MARKET_SIZE.name, args_without_channel)
            next_page = await session.call_tool(cli.MARKET_SIZE.name, dict(args_without_channel,
                                                offset=mixed.structuredContent["next_offset"], version=data["version"]))
            assert not next_page.isError
            assert mixed.structuredContent["rows"][0]["channel"] != next_page.structuredContent["rows"][0]["channel"]
            for bad in (dict(args, brand="未知"), dict(args, view="competition"),
                        dict(args, channel="未知"), dict(args, market="未知"),
                        dict(args, market="厨房", fields=["M1"]), dict(args, offset=10, version=data["version"])):
                assert (await session.call_tool(cli.MARKET_SIZE.name, bad)).isError

    asyncio.run(run())


def test_competition_uses_observed_revenue_and_keeps_ties():
    def group(key, pct):
        return Component(key=key, label=key or "未知", members=1, observed_cells=1,
                         units=None, revenue=pct, units_share_pct=None, revenue_share_pct=pct)

    shares = (group("A", 25), group("B", 25), group("C", 20), group("D", 16), group("E", 14),
              group("未报", None), group("已报零", 0))
    result = concentration(shares)
    assert result.observed_brands == 5 and result.leading_brands == ("A", "B")
    assert result.close_rivals == ("C",) and result.lead_gap_pp == 0
    assert result.hhi == 2102
    assert result.effective_brands == Decimal(10_000) / 2102
    unknown = concentration((group("A", 75), group(None, 25)))
    assert unknown.unknown_brand_revenue == 25 and unknown.hhi is None and not unknown.leading_brands
    assert concentration((group("零", 0), group("未报", None))).hhi is None


def test_competition_mcp_mapped_members_and_missing_base(sized):
    async def run():
        async with client(cli.application(sized, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_market_size")
            args = {"category_code": "REFRIGERATOR", "view": "competition", "channel": "另渠道", "limit": 1}
            validate(args, tool.inputSchema)
            first = await session.call_tool(tool.name, args)
            assert not first.isError, first.content
            data = first.structuredContent
            validate(data, tool.outputSchema)
            assert data["question_id"] == "CR-03" and data["coverage"]["members"] == 5
            assert data["intersections"] == [{"left": "M1", "right": "M2", "members": 1}]
            field, = data["battlefields"]
            channel, = field["channels"]
            assert channel["current"]["hhi"] == "10000"
            assert channel["current"]["effective_brands"] == "1"
            assert channel["comparable"]["skus"] == 1
            assert channel["comparable"]["previous"]["hhi"] is None
            assert channel["comparable"]["change"] == "unavailable"
            second = await session.call_tool(tool.name, dict(args, offset=1, version=data["version"]))
            assert not second.isError and second.structuredContent["next_offset"] is None
            assert second.structuredContent["battlefields"][0]["member_skus"] == field["member_skus"] == ["X"]
            for bad in (dict(args, version="stale"), dict(args, market="未知"),
                        dict(args, market="厨房", fields=["M1", "M2"]), dict(args, offset=1)):
                assert (await session.call_tool(tool.name, bad)).isError

    asyncio.run(run())


def test_pair_shares_and_growth_use_same_channel_members(sized):
    weeks = tuple(f"26W{w:02d}" for w in range(1, 27))
    sized = replace(sized, weekly_edition=sized.weekly_edition.model_copy(update={"weeks": weeks}))
    for sku, revenue in (("A", 30), ("B", 10), ("X", 20)):
        sized.catalog.retail[sku] = tuple(
            Weekly(sku=sku, week=week, channel="电商", quantity=3 if sku == "A" and i >= 22 else 2,
                   amount=revenue, source="test", evidence_id=f"{sku}:{week}")
            for i, week in enumerate(weeks))

    query = PairRequest(own="A", competitor="X", channel="电商", view="competitive_comparison")
    data = compare(sized, query)
    validate(data.model_dump(mode="json"), cli.PAIR.outputSchema)
    assert data.own.definition.product.sku == data.own.demand.product.sku == "A"
    assert data.competitor.definition.product.sku == data.competitor.demand.product.sku == "X"
    assert any(r.basis == "shared_axis" for r in data.comparison.rows)
    sales = data.channels["电商"]
    assert (sales.recent.units_difference, sales.recent.revenue_difference) == (4, 40)
    assert sales.recent.units_growth_difference_pp == 50
    assert sales.recent.price_difference_cny == 0
    assert sales.recent_shares.own_revenue_share_pct == 50
    assert sales.recent_shares.competitor_revenue_share_pct == Decimal(100) / 3
    assert sales.recent_shares.size.current.revenue == 240
    sized.catalog.retail["X"] = sized.catalog.retail["X"][:-1]
    partial = compare(sized, query).channels["电商"]
    assert partial.recent.competitor.current.reported_revenue_weeks == 3
    assert partial.recent.revenue_difference is None
    assert partial.recent_shares.own_revenue_share_pct is partial.recent_shares.competitor_revenue_share_pct is None
