import asyncio
from decimal import Decimal

import pytest

from catforge_gtm.business_performance import read_business_performance
from catforge_gtm.catalog import OfferDetail, Selector, read_facts
from catforge_gtm.cli import PERFORMANCE, application
from catforge_gtm.sample import sample
from test_comparison import price_release
from test_retail import period
from test_transport import client

OWN = Selector(role="own", value="A")


def test_windows_keep_channels_separate_and_retain_zero():
    source = sample()
    source.catalog.retail = {
        "A": tuple(period("A", f"26W{i:02}", q, a) for i, (q, a) in enumerate(
            [(1, 100)] * 18 + [(0, 0)] * 4 + [(2, 400), (1, 500), (1, 500), (1, 500)], 1)),
        "B": (period("B", "26W26", 1, 200, "平台"),),
    }
    result = read_business_performance(source, OWN)
    assert result.total_basis == "unverified_channel_additivity"
    assert result.total_trend is None and not result.retail.totals
    assert result.retail.channels["专业"][-1].units == 1
    assert result.channel_trends["平台"].recent.current.reported_volume_weeks == 0
    trend = result.channel_trends["专业"]
    assert trend.recent.previous.units == trend.recent.previous.revenue == 0
    assert trend.recent.previous.average_cny is trend.recent.units_growth_pct is trend.recent.revenue_growth_pct is None
    assert trend.recent.current.revenue == 1900
    assert trend.recent.current.average_cny == 380
    assert trend.long_term.current.reported_volume_weeks == 13
    assert trend.long_term.units_growth_pct == Decimal("-23.08")
    assert trend.lowest_week.week == "26W01"
    assert result.share is None and result.share_gap == "requires_mr05_denominator"
    assert read_business_performance(source, OWN, channel="专业").total_trend == trend
    source.catalog.retail["A"] = source.catalog.retail["A"][:-1]
    missing = read_business_performance(source, OWN, channel="专业").total_trend
    assert missing.recent.current.last_week == "26W26"
    assert missing.recent.current.reported_volume_weeks == 3
    assert missing.recent.current.units is missing.recent.units_growth_pct is None


def offer(row_id, day, price, **fields):
    return OfferDetail(**dict(dict(source="market_order", raw_row_id=str(row_id), evidence_id=f"q{row_id}",
                                  platform="京东商城", shop="京东旗舰店", platform_sku="A-1",
                                  goods_id="item", hour="08", page_price_cny=130, goods_promotion="券",
                                  day=f"2026-01-{day:02}", collected_at=f"2026-01-{day:02} 08:00:00",
                                  low_hand_price_cny=price), **fields))


def test_low_quote_days_hold_listing_and_terms_fixed():
    snap = sample()
    snap.catalog.market_order_offers["A"] = (
        offer(1, 1, 100), offer(2, 1, 100), offer(3, 2, 100), offer(4, 4, 100),
        offer(5, 5, 90), offer(6, 5, 110), offer(7, 6, 99999),
        offer(8, 3, 100, goods_promotion=None), offer(9, 2, 120, shop="京东自营旗舰店"),
    )
    snap.catalog.offers["A"] = (offer(10, 3, 101),)
    data = read_business_performance(snap, OWN, channel="absent")
    assert not data.retail.observations and data.excluded_quote_count == 1
    assert len(data.offers) == 4
    listing = next(g for g in data.offers if len(g.observations) == 6)
    assert listing.low_cny == 100
    assert listing.shop_role == "unknown"
    assert listing.observed_days == 4 and listing.unobserved_days_in_span == 1
    assert [r.observed_days for r in listing.low_runs] == [2, 1]
    assert [d.day for d in listing.conflicting_days] == [5]
    assert next(g for g in data.offers if g.shop == "京东自营旗舰店").shop_role == "channel"
    assert read_business_performance(snap, Selector(role="competitor", value="X")).role == "competitor"
    with pytest.raises(ValueError, match="未找到"):
        read_business_performance(snap, Selector(role="own", value="X"))
    with pytest.raises(ValueError, match="发布版本"):
        read_business_performance(snap, OWN, version="stale")


def test_market_order_binding_checks_source_edge_and_grant(tmp_path, scope, grant):
    updated = price_release(tmp_path, scope, kind="market_order_prices")
    catalog = read_facts(tmp_path / "facts", updated, grant)
    assert set(catalog.market_order_offers) == {"A"}
    assert catalog.market_order_offers["A"][0].raw_row_id == "1"
    assert not catalog.offers
    hidden = read_facts(tmp_path / "facts", updated, grant.model_copy(update={"evidence": False}))
    assert not hidden.market_order_offers
    wrong = price_release(tmp_path, updated, fault="cross", kind="competitor_prices")
    with pytest.raises(ValueError, match="报价指向"):
        read_facts(tmp_path / "facts", wrong, grant)


def test_ba05_mcp_opt_in_and_alias_followup():
    async def run():
        snap = sample()
        async with client(application(snap, "fixture")) as session:
            args = {"own": "A", "view": "business_performance"}
            reply = await session.call_tool(PERFORMANCE.name, args)
            assert not reply.isError
            data = reply.structuredContent
            assert data["status"] == "partial" and data["business_performance"]["retail"]["channels"]
            assert data["business_performance"]["total_basis"] == "single_channel"
            assert data["business_performance"]["offers"] == []
            full = await session.call_tool(PERFORMANCE.name, dict(args, own=snap.catalog.view("A").model, lookup="model"))
            assert full.structuredContent == data
            follow = {"analysis_id": data["analysis_id"], "question": "市场份额需要什么依据？"}
            continued = await session.call_tool(PERFORMANCE.name, dict(args, version=data["version"], follow_up=follow))
            assert continued.structuredContent["reply"]["answer"].startswith("市场份额待 MR-05")
            legacy = await session.call_tool(PERFORMANCE.name, {"own": "A", "sibling": "B"})
            assert legacy.structuredContent["other"]["identity"]["sku"] == "B"
            for patch in ({"own": "X"}, {"sibling": "B"}, {"version": "stale"}):
                assert (await session.call_tool(PERFORMANCE.name, dict(args, **patch))).isError
            empty = await session.call_tool(PERFORMANCE.name, dict(args, channel="未覆盖渠道"))
            assert empty.structuredContent["status"] == "unavailable"

    asyncio.run(run())


def test_ba05_mcp_omits_cross_channel_values_from_payload_and_text():
    async def run():
        snap = sample()
        snap.catalog.retail["A"] += (period("A", "26W02", 400, 700, "平台"),)
        args = {"own": "A", "view": "business_performance"}
        async with client(application(snap, "fixture")) as session:
            combined = (await session.call_tool(PERFORMANCE.name, args))
            data = combined.structuredContent["business_performance"]
            assert data["total_trend"] is None and not data["retail"]["totals"]
            assert "成交渠道的可加性未核" in combined.content[0].text
            assert "/business_performance/total_trend" not in str(combined.structuredContent["provenance"])
            narrowed = await session.call_tool(PERFORMANCE.name, dict(args, channel="平台"))
            only = narrowed.structuredContent["business_performance"]
            assert only["total_basis"] == "single_channel"
            assert only["total_trend"] == data["channel_trends"]["平台"]
            assert len(only["retail"]["totals"]) == 1
            assert only["retail"]["totals"][0]["units"] == "400"

    asyncio.run(run())


def test_overview_resumes_legacy_t7_analysis_id():
    # Captured from the unmodified overview on the same synthetic snapshot.
    previous_id = "7890c1fd9cfefcbfbd906c55bcdcb9222148c67b28e61a50fcc348ed7a67679e"
    previous_question = "「嵌入」在厂家资料里怎样呈现？"

    async def run():
        snap = sample()
        async with client(application(snap, "fixture")) as session:
            for view in ({}, {"view": "overview"}):
                args = dict(own="A", version=snap.version, **view)
                report = await session.call_tool(PERFORMANCE.name, args)
                data = report.structuredContent
                assert data["analysis_id"] == previous_id
                follow_up = {"analysis_id": previous_id, "question": previous_question}
                resumed = await session.call_tool(PERFORMANCE.name, dict(args, follow_up=follow_up))
                assert resumed.structuredContent["reply"] == data["follow_ups"][0]
            new_view = await session.call_tool(PERFORMANCE.name, {"own": "A", "view": "business_performance"})
            assert new_view.structuredContent["analysis_id"] != previous_id

    asyncio.run(run())
