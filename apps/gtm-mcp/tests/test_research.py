"""The four research views must share the same user question and evidence scope."""
import asyncio

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.categories import RoutingError
from catforge_gtm.expert_dispatch import CategoryImpact, CategoryPair, CategoryProfile, dispatch
from catforge_gtm.research import _trace, part
from catforge_gtm.sample import sample
from test_choices import bundle as choices
from test_knowledge import bundle
from test_manager_brief import models
from test_market import snap
from test_market_size import sized
from test_release import release
from test_transport import client


def test_selection_keeps_original_role_and_question_before_any_analysis():
    snapshots = models(sample())
    args = dict(compact=True, plan=True, prompt="样牌405 这款有什么特点？")
    for q, code, role in (
        (CategoryProfile(sku="样牌405", **args), "PR-05", "sku"),
        (CategoryProfile(sku="样牌405", profile_type="consumer_demand", **args), "CI-04", "sku"),
        (CategoryPair(own="A", competitor="样牌405", **args), "CR-06", "competitor"),
        (CategoryImpact(competitor="样牌405", view="both", **args), "CR-05", "competitor"),
    ):
        item = dispatch(snapshots, q)
        assert item.question_id == code and item.requested == "样牌405" and item.field == role
        assert item.status == "choose_model" and item.next_checks and "销量冲击" not in item.text()
        assert {x.sku for x in item.options} == ({"X", "Y", "A"} if role == "sku" else {"X", "Y"})
        with pytest.raises(RoutingError):
            dispatch(snapshots, q.model_copy(update={"version": "stale"}))


def test_routes_reject_non_research_options_and_invalid_evidence():
    data = models(sample())
    for changes in (dict(plan=True), dict(prompt="试试", ai=True), dict(prompt="测试", compact=False),
                    dict(prompt="试试", profile_type="message_strategy")):
        with pytest.raises(RoutingError):
            dispatch(data, CategoryProfile(**{"sku": "A", "compact": True, **changes}))
    for path in ("bad", "/invalid", "/rows/2", "/rows/-1", "/rows/not_an_index"):
        with pytest.raises(RoutingError):
            _trace({"rows": []}, [part("标题", "内容", path)])
    assert _trace({"rows": [{"a/1": None}]}, [part("缺口", "资料缺失", "/rows/0/a~11")]) == {
        "/rows/0/a~11": "/record/rows/0/a~11"}


def test_relation_sdk_and_evidence(release):
    snapshot = choices(release, pairs=("AX",), ranked=True)
    async def run():
        async with client(cli.application(snapshot, "fixture")) as session:
            args = dict(competitor="X", view="both", compact=True, plan=True, prompt="查全部备选")
            r = await session.call_tool(cli.TOOL.name, args)
            assert not r.isError, r.content
            d = r.structuredContent
            validate(d, cli.TOOL.outputSchema)
            assert d["question_id"] == "CR-05" and d["record"] is None
            e = await session.call_tool(cli.TOOL.name, dict(args, with_evidence=True, version=d["version"]))
            assert e.structuredContent["analysis_id"] == d["analysis_id"]
            assert e.structuredContent["record"]["matches"]
    asyncio.run(run())


def test_profiles_cannot_substitute_a_competitor_list_or_invert_a_demand_question():
    data = models(sample())
    args = dict(sku="A", compact=True, plan=True)
    for kind in ("product_definition", "consumer_demand"):
        with pytest.raises(RoutingError, match="competitor-relations"):
            dispatch(data, CategoryProfile(**args, profile_type=kind, prompt="同一渠道有哪些对手，静音怎么选？"))
    with pytest.raises(RoutingError, match="consumer_demand"):
        dispatch(data, CategoryProfile(**args, prompt="它为老人解决了哪些操作难题？"))


def test_planned_relations_keep_user_subjects_and_scope(release):
    snap = choices(release, pairs=("AX",), ranked=True)
    snapshots = {snap.scope.category_code: snap}
    args = dict(lookup="model", compact=True, plan=True, prompt="X型-1 在 A型-1 的榜单中排第几？")
    for pair in (dict(own="X型-1", competitor="A型-1"), dict(competitor="X型-1", own_skus=["A"])):
        report = dispatch(snapshots, CategoryImpact(**args, **pair, view="rankings"))
        assert report.subjects == ("X型-1", "A型-1") and report.focus == "rankings"
    for role, target in (("competitor", "A型-1"), ("own", "X型-1")):
        q = CategoryImpact(**{**args, role: target, "prompt": target + " 和谁竞争？"}, view="choices")
        assert dispatch(snapshots, q).subjects == (target,)
        with pytest.raises(RoutingError):
            dispatch(snapshots, q.model_copy(update={"trade_channel": "平台电商"}))


def test_pair_and_profile_sdk(sized):
    async def run():
        async with client(cli.application(sized, "fixture")) as session:
            for tool, params, code in (
                (cli.PAIR, dict(own="A", competitor="X"), "CR-06"),
                (cli.PROFILE, dict(sku="A"), "PR-05"),
                (cli.PROFILE, dict(sku="A", profile_type="consumer_demand"), "CI-04"),
            ):
                req = dict(params, compact=True, plan=True, prompt="帮我看看")
                r = await session.call_tool(tool.name, req)
                assert not r.isError, r.content
                validate(r.structuredContent, tool.outputSchema)
                assert r.structuredContent["question_id"] == code
                assert "PICK" in r.content[0].text
    asyncio.run(run())
