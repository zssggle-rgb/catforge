"""Verified T2 fixtures, with explicit per-question links for the UI and program consumers."""

import asyncio

import pytest
from jsonschema import validate

from catforge_gtm.campaign import CampaignBrief, build_campaign
from catforge_gtm.catalog import Material, Selector
from catforge_gtm.cli import PROFILE, application, collection_application
from catforge_gtm.definition import CORE, read_product_definitions
from catforge_gtm.demand import ConsumerDemand, read_consumer_demands
from catforge_gtm.message_strategy import MessageStrategy, build_message_strategy
from catforge_gtm.profile import ProfileRequest, get_sku_profile
from catforge_gtm.semantic import Definition, Relation
from test_categories import samples
from test_knowledge import bundle, load
from test_transport import client

ARGS = {"sku": "A", "profile_type": "consumer_demand"}


@pytest.fixture
def snap(tmp_path, bundle):
    s = load(tmp_path, bundle())
    p = s.knowledge.profiles["A"]
    sku = s.catalog.products["A"].node
    q = p.questions[0]
    item = q.paths[0].model_copy(update={"support": "需保持S1@T1的节能模式开启；参数P.test=0，单位待核"})
    p.questions[0] = q.model_copy(update={"paths": (item,)})
    s.catalog.materials["A"] += (Material(kind="audience_text", evidence_id="a1", source="sample",
                                         value="重视节能的家庭"),)

    def node(kind, key, title, attrs=None):
        p.definitions[key] = Definition(domain="battlefield", kind=kind, code=key, node=key, title=title,
                                        attributes=attrs or {})

    def link(src, dst, name, **ev):
        p.relations.append(Relation(domain="battlefield", source=src, target=dst, name=name, evidence=ev))

    for key, name in (("A10", "日常节能"), ("A11", "关注费用")):
        node("common_audience", key, name)
        link(sku, key, "面向目标客群", audience_id="local", code=key, source_ids=["a1"], audience="重视节能的家庭")
        link(q.node, key, "同题目标客群", local="local", question="Q1")
    node("sku_parsed_scene", "U1", "夏季", {"本款场景": "夏季", "含义": "高温下用电"})
    node("common_scene", "SC1", "炎热天气")
    link(q.node, "U1", "使用场景", question="Q1", local="U1")
    link("U1", "SC1", "归入通用场景")
    for key, title in (("T1", "降低能耗"), ("T2", "控制开销"), ("T3", "无关任务")):
        node("sku_parsed_task", key, title, {"本款任务": title})
        if key != "T3":
            link(q.node, key, "用户任务", question="Q1", local=key)
    node("sku_product_group", "M1", "节能", {"顾客利益": "省电"})
    link(q.node, "M1", "本题回应产品分组", question="Q1", criterion="C1", position=1, group="M1")
    node("common_criterion", "CR1", "耗电量")
    standard = next(r.target for r in p.relations if r.name == "采用本款选择标准")
    link(standard, "CR1", "归入通用关注点")
    return s


def report(s, sku="A"):
    return get_sku_profile({"REFRIGERATOR": s}, ProfileRequest(**{**ARGS, "sku": sku}))


def test_mcp_exposes_message_strategy_with_the_same_evidence(snap):
    anchor = snap.catalog.products["A"].node
    product = snap.knowledge.profiles["A"]
    point = next(d for d in product.definitions.values() if d.kind == "sku_parsed_selling_point")
    product.definitions["M1"].attributes.update({"角色": CORE, "卖点明细": [point.code]})
    product.relations.extend((
        Relation(domain="battlefield", source=anchor, target="M1", name=CORE, evidence={"group": "M1"}),
        Relation(domain="battlefield", source="M1", target=point.node, name="产品分组卖点",
                 evidence={"group": "M1", "point": point.code}),
    ))
    selector = Selector(role="own", value="A")
    definition = read_product_definitions(snap, [selector])["A"]
    demand = read_consumer_demands(snap, [selector])["A"]
    expected = build_message_strategy(definition, demand, focus_need="Q1")

    async def run():
        async with client(application(snap, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == PROFILE.name)
            args = dict(sku="A", profile_type="message_strategy", focus_need="Q1")
            validate(args, tool.inputSchema)
            result = await session.call_tool(tool.name, args)
            assert not result.isError
            data = result.structuredContent
            validate(data, tool.outputSchema)
            assert MessageStrategy.model_validate(data["strategy"]) == expected
            assert expected.status == "draft" and "首位候选" in result.content[0].text
            assert "适用" in result.content[0].text and len(data["follow_ups"]) == 3
            alias = await session.call_tool(tool.name, dict(args, sku="A型-1", lookup="model", version=snap.version))
            assert alias.structuredContent == data
            target = {"audience": "重视节能"}
            focused = await session.call_tool(tool.name, dict(args, message_focus=target))
            assert not focused.isError
            review = focused.structuredContent
            validate(review, tool.outputSchema)
            assert review["analysis_id"] != data["analysis_id"]
            assert review["strategy"]["message_focus"]["audience"] == target["audience"]
            # The fixture explicitly says the unit is unresolved. An audience match alone
            # must not upgrade this to a publishable claim.
            assert "建议改为" not in review["report"]["findings"][0]["detail"]
            assert "单位" in review["report"]["findings"][0]["detail"]
            assert review["strategy"]["selection"] == "missing"
            assert review["strategy"]["reviews"][0]["suggestion"] is None
            assert review["strategy"]["messages"][0]["action"] == "hold"
            assert review["strategy"]["messages"][0]["routes"][0]["need_number"] == "Q1"
            for wrong in (dict(args, message_focus={"topics": ["未知"]}),
                          dict(sku="A", profile_type="product_definition", message_focus=target)):
                denied = await session.call_tool(tool.name, wrong)
                assert denied.isError and not denied.structuredContent
            no_focus = await session.call_tool(tool.name, dict(sku="X", profile_type="message_strategy"))
            assert not no_focus.isError and no_focus.structuredContent["status"] == "partial"
            brief = {"goal": "comparison", "channels": [{"channel": "product_page", "availability": "available"}]}
            campaign_args = dict(args, profile_type="campaign_plan", campaign_brief=brief)
            validate(campaign_args, tool.inputSchema)
            campaign = await session.call_tool(tool.name, campaign_args)
            assert not campaign.isError
            validate(campaign.structuredContent, tool.outputSchema)
            plan = build_campaign(expected, CampaignBrief.model_validate(brief))
            assert campaign.structuredContent["campaign"] == plan.model_dump(mode="json")
            assert "商品详情页" in campaign.content[0].text and "观察指标" in campaign.content[0].text
            focused_request = dict(campaign_args, message_focus=target)
            scoped = await session.call_tool(tool.name, focused_request)
            assert not scoped.isError
            validate(scoped.structuredContent, tool.outputSchema)
            result = scoped.structuredContent
            assert result["campaign"]["delivery"]["selection"] == "missing"
            assert result["campaign"]["message"] is None and not result["campaign"]["pace"]
            assert result["campaign"]["channels"][0]["task"]["status"] == "blocked"
            assert result["campaign"]["delivery"]["message_focus"]["audience"] == target["audience"]
            question = result["follow_ups"][1]
            repeated = await session.call_tool(tool.name, dict(focused_request, version=result["version"],
                follow_up={"analysis_id": result["analysis_id"], "question": question["question"]}))
            assert repeated.structuredContent["reply"] == question
            assert repeated.structuredContent["analysis_id"] == result["analysis_id"]
            incomplete = await session.call_tool(tool.name, dict(campaign_args, sku="X", focus_need=None))
            assert incomplete.structuredContent["status"] == "partial"
            assert incomplete.structuredContent["campaign"]["message"] is None
            script_args = dict(campaign_args, profile_type="content_script", script_brief={"channel": "product_page"})
            validate(script_args, tool.inputSchema)
            script = await session.call_tool(tool.name, script_args)
            # The unit is unresolved in this fixture. Even without an explicit
            # message_focus, the script must retain the upstream hold.
            assert not script.isError and script.structuredContent["status"] == "partial"
            validate(script.structuredContent, tool.outputSchema)
            held = script.structuredContent["content_script"]
            assert held["review"]["selection"] == "missing"
            assert not held["sections"] and not held["preview_sections"] and not held["review"]["claims"]
            assert "暂不出稿" in script.content[0].text
            for bad in [dict(args, version="stale"), dict(args, category_code="TV"), dict(args, sku="no grant"),
                        dict(args, focus_need="Q99"), dict(args, profile_type="consumer_demand"),
                        dict(args, campaign_brief=brief), dict(campaign_args, version="stale"),
                        dict(campaign_args, script_brief={}), dict(script_args, script_brief={"scene": "U99"})]:
                denied = await session.call_tool(tool.name, bad)
                assert denied.isError and not denied.structuredContent
            snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
            denied = await session.call_tool(tool.name, args)
            assert denied.isError and not denied.structuredContent

    asyncio.run(run())


def test_common_labels_are_not_people_and_context_is_local(snap):
    batch = read_consumer_demands(snap, [Selector(role="own", value="A"), Selector(role="competitor", value="X")])
    item = report(snap)
    d = item.demand
    assert d == batch["A"] == ConsumerDemand.model_validate_json(d.model_dump_json())
    assert d.status == "ok" and len(d.originals) == 1 and d.version == snap.version
    need, = d.needs
    a, = need.audiences
    assert len(a.tags) == 2 and a.source_ids == ("a1",)
    assert need.scenes[0].tags[0].name == "炎热天气"
    assert [t.name for t in need.tasks] == ["降低能耗", "控制开销"]
    assert "无关任务" not in item.model_dump_json()
    c, = need.criteria
    assert c.standard == "耗电" and c.groups[0].name == "省电"
    assert c.responses[0].common[0].name == "耗电量"
    assert c.responses[0].quotes[0].excerpt == "节能"
    assert "S1@T1" not in item.text() and "P.test" not in item.text() and "登记值为0" in item.text()
    assert "S1@T1" in d.model_dump_json()
    assert batch["X"].status == "partial" and not batch["X"].needs[0].audiences
    assert not batch["X"].needs[0].scenes and not batch["X"].needs[0].tasks
    assert "重视节能" not in batch["X"].model_dump_json()


@pytest.mark.parametrize("source", ['{"A3":"注重健康制冰的家庭"}', {"A3": "注重健康制冰的家庭"}])
def test_local_audience_stays_on_its_own_criterion(snap, source):
    p = snap.knowledge.profiles["A"]
    p.relations[:] = [r for r in p.relations if r.name != "同题目标客群"]
    standard = next(r.target for r in p.relations if r.name == "采用本款选择标准")
    native = p.definitions[standard].attributes["native"]
    native["本款客群"] = source
    item = report(snap)
    n = item.demand.needs[0]
    assert not n.audiences and n.criteria[0].local_audiences == {"A3": "注重健康制冰的家庭"}
    assert "该标准涉及的人群　注重健康制冰的家庭" in item.text() and "未归入通用标签" in item.text()
    assert "关注费用" not in item.text() and item.status == "partial"
    native["本款客群"] = "缺少可关联的客群编号"
    assert not report(snap).demand.needs[0].criteria[0].local_audiences


def test_no_backfill_from_unrelated_group_or_premise(snap):
    p = snap.knowledge.profiles["A"]
    q = p.questions[0]
    path = q.paths[0].model_copy(update={"point": None, "response": None, "prerequisites": ("S1",),
                                          "quote": None, "evidence_ids": ()})
    p.questions[0] = q.model_copy(update={"paths": (path,)})
    p.relations[:] = [r for r in p.relations if r.name not in ("直接回应购买问题", "用户任务")]
    item = report(snap)
    n = item.demand.needs[0]
    assert n.gaps == ("用户任务", "直接回应") and n.criteria[0].groups
    assert n.criteria[0].responses[0].point is None
    assert "未找到直接关联" in item.text() and "降低能耗" not in item.text()


def test_only_audience_or_no_evidence(snap):
    snap.knowledge.profiles["A"].questions.clear()
    item = report(snap)
    assert item.status == "partial" and not item.demand.needs and "重视节能" in item.text()
    assert "夏季" not in item.text() and len(item.follow_ups) == 3
    snap.catalog.materials["A"] = ()
    item = report(snap)
    assert item.status == "unavailable" and not item.follow_ups
    snap.catalog.grant = snap.catalog.grant.model_copy(update={"evidence": False})
    with pytest.raises(PermissionError):
        read_consumer_demands(snap, [Selector(role="own", value="A")])


@pytest.mark.parametrize("edge,key,value", [("使用场景", "local", "U9"), ("用户任务", "question", "Q9"),
                                            ("本题回应产品分组", "group", "M2"),
                                            ("面向目标客群", "source_ids", ["other-sku"]),
                                            ("直接回应购买问题", "criterion", "C9"),
                                            ("采用本款选择标准", "position", 2)])
def test_broken_links_fail_closed(snap, edge, key, value):
    link = next(e for e in snap.knowledge.profiles["A"].relations if e.name == edge and key in e.evidence)
    link.evidence[key] = value
    with pytest.raises(ValueError):
        report(snap)


def test_mcp_same_tool_separate_profiles_and_followups(snap):
    async def run():
        async with client(application(snap, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == PROFILE.name)
            validate(ARGS, tool.inputSchema)
            output = await session.call_tool(tool.name, ARGS)
            data = output.structuredContent
            assert not output.isError and data["demand"]["question_id"] == "CI-04"
            assert "definition" not in data and len(data["follow_ups"]) == 3
            validate(data, tool.outputSchema)
            for ref in data["provenance"]["evidence"]:
                field = data
                for key in ref["field_path"].split("/")[1:]:
                    field = field[int(key)] if isinstance(field, list) else field[key]
                assert field
            by_model = dict(ARGS, sku="A型-1", lookup="model", category_code="REFRIGERATOR")
            assert (await session.call_tool(tool.name, by_model)).structuredContent == data
            for q in data["follow_ups"]:
                follow = dict(analysis_id=data["analysis_id"], question=q["question"])
                args = dict(ARGS, version=data["version"], follow_up=follow)
                assert (await session.call_tool(tool.name, args)).structuredContent["reply"] == q
            for bad in [dict(args, sku="X"), dict(args, profile_type="product_definition"),
                        dict(ARGS, version="old"), dict(ARGS, category_code="TV"), dict(ARGS, sku="未授权")]:
                result = await session.call_tool(tool.name, bad)
                assert result.isError and not result.structuredContent
        async with client(collection_application(samples(), "fixture")) as session:
            bad = await session.call_tool(PROFILE.name, dict(ARGS, sku="X", category_code="RANGE_HOOD"))
            assert bad.isError and not bad.structuredContent
    asyncio.run(run())
