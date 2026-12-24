import asyncio

import pytest
from jsonschema import validate

from catforge_gtm.cli import BRAND, MARKET, PAIR, PERFORMANCE, PROFILE, TOOL, application
from catforge_gtm.observations import CopyRevision
from catforge_gtm.products import PairRequest, PerformanceRequest, compare, performance
from catforge_gtm.sample import sample
from test_choices import bundle as choices_bundle
from test_knowledge import bundle, load
from test_release import release
from test_retail import extra, period, review
from test_transport import client


def verify(data, tool):
    validate(data, tool.outputSchema)
    refs = data["provenance"]["evidence"]
    assert len(data["follow_ups"]) == 3
    for evidence in refs:
        value = data
        for part in evidence["field_path"].split("/")[1:]:
            value = value[int(part)] if isinstance(value, list) else value[part]
        assert value
    assert data["summary"] and data["report"]["focus"]


def test_sdk_three_workflows_and_continuation():
    async def run():
        async with client(application(sample(), "fixture")) as session:
            tools = (await session.list_tools()).tools
            assert [t.name for t in tools] == [TOOL.name, PERFORMANCE.name, PAIR.name, PROFILE.name]
            results = []
            for t, args in zip(tools, [{"competitor": "X"}, {"own": "A"}, {"own": "A", "competitor": "X"}]):
                reply = await session.call_tool(t.name, args)
                assert not reply.isError, reply.content
                data = reply.structuredContent
                verify(data, t)
                assert "你可能还想问" in reply.content[0].text
                if t.name in (PERFORMANCE.name, PAIR.name):
                    assert "销量环比 +40.00%" in reply.content[0].text
                    assert data["status"] == "ok" and not data["gaps"]
                    assert data["own"]["selling_point_change"] == "assumed_unchanged"
                    assert "scenarios" not in str(t.inputSchema) + str(t.outputSchema)
                    assert not any(x in reply.content[0].text + str(data["follow_ups"]) for x in
                                   ("硬性条件", "安装或预算", "入选条件", "原声覆盖", "顾客偏好", "购买理由", "卖点变化"))
                results.append(data)
                follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
                again = await session.call_tool(t.name, dict(args, version=data["version"], follow_up=follow))
                assert again.structuredContent["reply"] == data["follow_ups"][0]
                # No sampling callback was registered. The same endpoint must keep all rule answers.
                fallback = await session.call_tool(t.name, dict(args, ai=True))
                assert fallback.structuredContent["generation"] == "fallback"
                assert fallback.structuredContent["follow_ups"] == data["follow_ups"]
                follow["analysis_id"] = "another"
                assert (await session.call_tool(t.name, dict(args, version=data["version"], follow_up=follow))).isError
            impact, single, pair = results
            assert impact["version"] == single["version"] == pair["version"]
            assert single["own"] == pair["own"]
            assert pair["differences"][-1]["own_minus_other_units"] == "2"
            assert single["own"]["retail"]["totals"][-1]["growth_rate"] == "40.00"
            assert pair["other"]["retail"]["channels"]["样例电商"][-1]["growth_rate"] == "-7.69"
            assert pair["differences"][-1]["other_growth_rate"] == "-7.69"
            assert not impact.get("own")
            for t, args in [(PERFORMANCE, {"own": "X"}), (PAIR, {"own": "A", "competitor": "B"}),
                            (PERFORMANCE, {"own": "A", "sibling": "A"}),
                            (PAIR, {"own": "A", "competitor": "X", "version": "old"})]:
                denied = await session.call_tool(t.name, args)
                assert denied.isError and not denied.structuredContent
    asyncio.run(run())


def test_dependent_capabilities(tmp_path, bundle):
    config = bundle()
    config["grant"] = dict(own=["A"], evidence=True)
    snap = load(tmp_path, config)
    async def run():
        async with client(application(snap, "fixture")) as session:
            tools = (await session.list_tools()).tools
            assert [t.name for t in tools] == [PERFORMANCE.name, PROFILE.name, MARKET.name, BRAND.name]
            assert (await session.call_tool(PAIR.name, {"own": "A", "competitor": "X"})).isError
    asyncio.run(run())


def test_history_trend_and_unavailable():
    snap = sample()
    snap.catalog.retail.clear()
    missing = performance(snap, PerformanceRequest(own="A", channel="缺报"))
    assert not missing.own.retail.totals and missing.gaps and missing.status == "partial"
    snap.catalog.materials.clear()
    absent = performance(snap, PerformanceRequest(own="A"))
    assert not absent.follow_ups and absent.status == "unavailable"
    assert absent.own.selling_point_change is None
    revisions = [CopyRevision(sku="A", period=f"2026-0{i}-01", source="同一载体", evidence_id=f"r{i}",
                              titles=(title,)) for i, title in enumerate(("旧", "新"), 1)]
    snap = extra(snap, weekly=[period("A", f"26W{i:02}", i, 100*i) for i in range(1, 27)],
                 revisions=revisions, reviews=[review(1)])
    result = performance(snap, PerformanceRequest(own="A", sibling="B"))
    assert "半年趋势" in result.text()
    assert "旧" in result.text() and "新" in result.text()
    assert result.own.selling_point_change == "changed"
    assert result.own.feedback[0].support == 1
    with pytest.raises(ValueError):
        performance(snap, PerformanceRequest(own="A", version="absent"))


@pytest.mark.parametrize("history,expected", [
    ([("店铺", "旧")], "assumed_unchanged"),
    ([("店铺", "旧"), ("官网", "新")], "assumed_unchanged"),
    ([("店铺", "旧"), ("店铺", "旧")], "unchanged"),
    ([("店铺", "旧"), ("店铺", "新"), ("店铺", "新")], "unchanged"),
    ([("店铺", "旧"), ("官网", "旧"), ("店铺", "新")], "changed"),
])
def test_only_report_observed_changes(history, expected):
    revisions = [CopyRevision(sku="A", period=f"2026-0{i}-01", source=source, evidence_id=f"r{i}",
                              titles=(title,)) for i, (source, title) in enumerate(history, 1)]
    snap = extra(sample(), revisions=revisions[::-1])
    for report in (performance(snap, PerformanceRequest(own="A")),
                   compare(snap, PairRequest(own="A", competitor="X"))):
        assert report.status == "ok" and not report.gaps
        assert report.own.selling_point_change == expected
        assert any("卖点变化" in f.label for f in report.report.findings) == (expected == "changed")
        if expected != "changed":
            assert "最近改了哪条卖点" not in str(report.follow_ups)


def test_pair_reuses_graph_without_screening(tmp_path, bundle):
    snap = load(tmp_path, bundle())
    single = performance(snap, PerformanceRequest(own="A"))
    assert single.placements[0].confidence == "direct"
    assert any("节能" in q.question and "第 1 项" in q.answer for q in single.follow_ups)
    verify(single.model_dump(mode="json"), PERFORMANCE)
    with pytest.raises(ValueError, match="scenarios"):
        PairRequest(own="A", competitor="X", scenarios=[
            {"name": "抽屉", "conditions": [{"metric": "drawer_removal_90"}]}])
    request = PairRequest(own="A", competitor="X")
    result = compare(snap, request)
    assert result.comparison.rows[0].basis == "shared_axis"
    assert "scenarios" not in result.model_dump()["comparison"]
    assert all(x not in result.text() for x in ("预算", "入选条件", "硬性条件"))
    verify(result.model_dump(mode="json"), PAIR)


def test_single_only_uses_outgoing_authorized_choices(release):
    snap = choices_bundle(release, ("AX", "XB"))
    report = performance(snap, PerformanceRequest(own="A"))
    assert [edge.peer for edge in report.alternatives] == ["X"]
    assert not performance(snap, PerformanceRequest(own="B")).alternatives
