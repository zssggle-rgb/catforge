"""BA-05 / CR-07 start from the graph archive, not stored manager text."""
import asyncio
from dataclasses import replace
from decimal import Decimal

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.business_performance import read_business_performance
from catforge_gtm.catalog import Selector
from catforge_gtm.categories import RoutingError
from catforge_gtm.expert_dispatch import CategoryImpact, CategoryPerformance, dispatch
from catforge_gtm.operating_findings import channels, contrast, observation, progression
from catforge_gtm.operating_study import chronology, joint_signal, priority
from catforge_gtm.operating_language import history, quote_note
from catforge_gtm.sample import sample
from test_business_performance import offer
from catforge_gtm.retail import WeeklyEdition, monday
from test_choices import bundle as with_choices
from test_knowledge import bundle
from test_manager_brief import models, series_snapshot
from test_market import snap
from test_market_size import sized
from test_release import release
from test_transport import client


def test_scope_and_evidence(sized):
    s = series_snapshot(sized)
    query = CategoryPerformance(own="A", focus="recovery", compact=True, plan=True)
    mapping = {"REFRIGERATOR": s}
    brief = dispatch(mapping, query)
    assert brief.records is None and "PICK" in brief.text()
    full = dispatch(mapping, query.model_copy(update={"with_evidence": True}))
    assert full.analysis_id == brief.analysis_id and full.records[0].sources
    assert full.records[0].channels[0].significance == "核查"
    assert all(k in full.evidence_paths for row in full.sections for k in row.evidence_refs)
    assert "80台→18台" in dispatch(mapping, CategoryPerformance(own="A", focus="units")).manager_report
    assert "实际销额" in dispatch(mapping, CategoryPerformance(own="A", focus="revenue")).manager_report
    result = dispatch(mapping, CategoryPerformance(own="B", other_own=["A"], focus="review"))
    assert result.subjects[0] == s.catalog.products["A"].model
    assert result.analysis_id != full.analysis_id and len(result.sections) >= 2
    for changes in (dict(other_own=["A"]), dict(other_own=["X"]), dict(reference_model="A"),
                    dict(channel="不存在"), dict(version="old")):
        with pytest.raises(RoutingError):
            dispatch(mapping, CategoryPerformance(own="A", focus="review", **changes))


def test_prices_zero_missing_and_offer(sized):
    s = series_snapshot(sized)
    mapping = {"REFRIGERATOR": s}
    p = read_business_performance(s, Selector(value="A", role="own"))
    row = channels(s, p)[0]
    assert row.trajectory == "连续减少" and row.peak_week == "26W05"
    assert row.excluding_peak_delta == -48
    assert observation((1, 0)) == "由正转零"
    assert observation((1, None)) == "末周缺报"
    assert observation((0, 1)) == "由零起量"
    assert progression((0, None, 1, 2)) == "缺周"
    data = dispatch(mapping, CategoryPerformance(own="A", reference_model="X", focus="prices"))
    assert "缺完整成交均价" in data.manager_report
    assert "报价" in dispatch(mapping, CategoryPerformance(own="A", focus="offers")).manager_report
    a = row.trend.recent
    def moved(x, y):
        return a.model_copy(update={"average_change_cny": Decimal(y-x),
            "previous": a.previous.model_copy(update={"average_cny":Decimal(x)}),
            "current": a.current.model_copy(update={"average_cny":Decimal(y)})})
    x, y = moved(110, 109), moved(100, 130)
    assert contrast(x, y).reversed and contrast(x, y).main == "other"
    assert contrast(y, x).main == "own" and contrast(x, y).current == -contrast(y, x).current
    assert chronology(monday("26W03"), monday("26W06"), s.weekly_edition.weeks).startswith("与近")
    short = replace(s, weekly_edition=s.weekly_edition.model_copy(update={"weeks":s.weekly_edition.weeks[-3:]}))
    assert channels(short, p)[0].significance == "补证"


def test_competition(release):
    edition = WeeklyEdition(version="1"*64, weeks=["26W01"], release_sha256="2"*64,
                            weekly_sha256="3"*64, input_sha256="4"*64)
    s = series_snapshot(replace(with_choices(release, ranked=True), weekly_edition=edition))
    mapping = models(s)
    q = CategoryImpact(competitor="样牌 BCD-405X", view="dynamics", compact=True, focus="impact",
                       own_skus=["样牌 BCD-405A"], with_evidence=True)
    r = dispatch(mapping, q)
    assert r.question_id == "CR-07" and r.events and r.subjects == ("BCD-405A", "BCD-405X")
    assert r.records[0].pairs[0].pressure == "watch"
    alias = CategoryImpact(competitor="样牌 BCD-405X", own="样牌 BCD-405A", focus="impact")
    assert dispatch(mapping, alias).analysis_id == r.analysis_id
    swapped = CategoryImpact(competitor="样牌 BCD-405A", own_skus=["BCD-405X"], lookup="model",
                             compact=True, plan=True, focus="impact", view="dynamics")
    assert dispatch(mapping, swapped).analysis_id == r.analysis_id
    prices = CategoryPerformance(own="BCD-405X", reference_model="BCD-405A", lookup="model",
                                 compact=True, plan=True, focus="prices")
    assert dispatch(mapping, prices).subjects == r.subjects
    for args in ({"plan": False}, {"own_skus":["样牌405"]}, {"own_skus":["UNKNOWN"]},
                 {"own_skus":["BCD-405X","BCD-405X"]}):
        with pytest.raises(RoutingError):
            dispatch(mapping, swapped.model_copy(update=args))
    assert joint_signal("unavailable", None).startswith("缺少")
    assert "不能据此确认" in r.manager_report and "BCD-4050B" not in r.text()
    assert dispatch(mapping, q.model_copy(update={"competitor": "样牌405"})).status == "choose_model"


def test_sdk_and_stale_replies(sized):
    async def run():
        async with client(cli.application(series_snapshot(sized), "fixture")) as session:
            query = dict(own="A", focus="review", compact=True)
            result = await session.call_tool(cli.PERFORMANCE.name, query)
            d = result.structuredContent
            assert not result.isError, result.content
            validate(d, cli.PERFORMANCE.outputSchema)
            assert d["method_version"] == "1.3" and d["manager_report"] == result.content[0].text
            assert d["follow_ups"]
            for item in d["follow_ups"]:
                q = dict(query, version=d["version"], follow_up={"analysis_id":d["analysis_id"], "question":item["question"]})
                r = await session.call_tool(cli.PERFORMANCE.name, q)
                assert r.content[0].text == item["answer"]
                assert (await session.call_tool(cli.PERFORMANCE.name, dict(q, focus="prices"))).isError
    asyncio.run(run())


def test_price_groups_exclude_unmatched_conditions_and_placeholders():
    s = sample()
    s.catalog.market_order_offers["A"] = (
        offer(1, 1, 100), offer(2, 2, 120), offer(3, 4, 100),
        offer(4, 1, 110, shop="第二店"), offer(5, 1, 110, shop="第三店", goods_promotion="其他"),
        offer(6, 2, 99999),
    )
    r = dispatch({"REFRIGERATOR":s}, CategoryPerformance(own="A", focus="offers", with_evidence=True))
    record = r.records[0]
    q = record.quotes
    assert (q.shops, q.low_shops, q.median) == (2, 1, 105)
    assert q.hit_days == 2 and q.low_runs == 2 and q.missing_days == 1
    assert q.later_higher and q.change_count == 1
    assert "无法确认" in quote_note(record)
    assert "99999" not in r.manager_report


def test_question_ranking_is_not_a_score(sized):
    s = series_snapshot(sized)
    a = channels(s, read_business_performance(s, Selector(value="A", role="own")))[0]
    def row(gap, status):
        rev = a.market.revenue.model_copy(update={"gap": Decimal(gap)})
        return a.model_copy(update={"significance": status, "market":a.market.model_copy(update={"revenue": rev})})
    assert priority(row(-100, "跟踪"), "review") < priority(row(-1, "核查"), "review")
    assert priority(row(300, "机会"), "learning") < priority(row(1, "机会"), "learning")
    assert "峰值" in history(a)
    assert "减少" in a.volume_and_share and "均价" in a.movement
    assert "不能" in dispatch({"REFRIGERATOR": s}, CategoryPerformance(own="A", focus="learning")).text()
