"""The same product can be researched as a supplier or through buyers' criteria."""

import pytest

from catforge_gtm.brief import FollowRequest
from catforge_gtm.categories import RoutingError
from catforge_gtm.expert_dispatch import CategoryProfile, dispatch
from catforge_gtm.profile import ProfileRequest, get_sku_profile
from catforge_gtm.profile_study import build
from test_demand import snap as demand_snapshot  # noqa: F401
from test_knowledge import bundle  # noqa: F401
from test_profile import snap as product_snapshot  # noqa: F401


def _profile(snapshot, kind="product_definition", sku="A"):
    return get_sku_profile({"REFRIGERATOR": snapshot}, ProfileRequest(sku=sku, profile_type=kind))


def _text(draft):
    return draft.headline + "".join(s.label + s.body for s in draft.sections)


@pytest.mark.parametrize("kind,question", [("product_definition", "PR-05"), ("consumer_demand", "CI-04")])
def test_versioned_profile_delivery(request, kind, question):
    snap = request.getfixturevalue("product_snapshot" if kind == "product_definition" else "demand_snapshot")
    snapshots = {"REFRIGERATOR": snap}
    q = CategoryProfile(sku="A", compact=True, profile_type=kind, plan=True, prompt="介绍一下这款")
    brief = dispatch(snapshots, q)
    assert brief.question_id == question and "PICK" in brief.text()
    assert brief.subjects == (snap.catalog.products["A"].model,) and brief.record is None
    with_evidence = dispatch(snapshots, q.model_copy(update={"with_evidence": True}))
    assert with_evidence.analysis_id == brief.analysis_id and with_evidence.record
    assert with_evidence.record["analysis_id"] == brief.source_analysis_id
    assert with_evidence.record == _profile(snap, kind).model_dump(mode="json")
    original = brief.follow_ups[0]
    reply = q.model_copy(update={"version": brief.version, "follow_up": FollowRequest(
        analysis_id=brief.analysis_id, question=original.question)})
    assert dispatch(snapshots, reply).reply == original
    with pytest.raises(RoutingError):
        dispatch(snapshots, reply.model_copy(update={"prompt": "换了个问题"}))


def test_product_group_ids_not_points_or_endorsements(product_snapshot):
    full = _profile(product_snapshot)
    result = build(full, "核心价值是什么？")
    text = _text(result)
    assert "1 项核心价值" in text and "待机功耗为0" in text
    assert "配套卖点" in text and "品牌背书" in text and "厂家定位原文" in text
    assert "S1" not in text and result.sections[0].label == "低功耗运行"
    assert result.sections[0].evidence_refs == ("/definition/groups/0", "/definition/points/S1")
    earlier = build(full, "厂家定位原文是什么？")
    assert earlier.sections[0].body == "智能节能。"
    missing = build(_profile(product_snapshot, sku="X"), "核心价值")
    assert "缺少核心价值分组" in missing.headline and "未分组卖点" in _text(missing)
    assert "待机功耗" not in _text(missing)


def test_technical_constraints_and_conflicts_before_publication(product_snapshot):
    full = _profile(product_snapshot)
    d = full.definition
    point = d.points["S1"]
    spec = point.specifications[0].model_copy(update={"caution": "面板和整机的颜色口径待核。"})
    other = point.model_copy(update={
        "name": "银色面板", "statement": "仅限银色面板", "specifications": (spec,), "code": "a/b~c",
    })
    support = d.groups[1].model_copy(update={"benefit": "银色外观", "point_codes": (other.code,)})
    data = d.model_copy(update={"points": {**d.points, other.code: other}, "groups": (d.groups[0], support)})
    full = full.model_copy(update={"definition": data})
    result = build(full, "能否直接写银色面板做宣传？")
    assert "颜色口径待核" in result.headline and "低功耗运行" not in _text(result)
    assert result.sections[0].label.startswith("配套卖点") and "仅限银色" in result.sections[0].body
    assert "/definition/points/a~1b~0c" in result.sections[0].evidence_refs
    assert "直接依据" in build(full, "是否制冰").headline
    original = build(full, "上次问题为「查颜色」。本次问题为「节能怎么做到」")
    assert original.sections[0].label == "低功耗运行" and "银色面板" not in _text(original)


def test_unsupported_absolute_claims_and_quote_length(product_snapshot):
    full = _profile(product_snapshot)
    point = full.definition.points["S1"]
    quote = point.quotes[0].model_copy(update={"excerpt": "有限条件" * 301})
    expected = ("安装", "营养留存率", "净化效果", "防串味")
    update = {"name": "平嵌净化不串味", "statement": "营养保留率提升30%", "quotes": (quote,)}
    full.definition.points["S1"] = point.model_copy(update=update)
    result = build(full, "主打什么")
    assert all(x in result.sections[0].body for x in expected)
    assert "30%" not in _text(result) and not result.answers


def test_demand_role_ranking_and_prompt_override(demand_snapshot):
    full = _profile(demand_snapshot, "consumer_demand")
    n = full.demand.needs[0]
    c = n.criteria[0]
    r = c.responses[0]
    needs = [n, n.model_copy(update={"number": "Q2", "node": "other"})]
    for i, factor in enumerate(("净味", "保湿", "收纳", "静音", "制冰", "保修"), 3):
        point = r.point.model_copy(update={"name": factor + "方案"})
        response = r.model_copy(update={"point": point, "support": f"仅在{factor}模式生效"})
        detail = "搁架包换期限" if factor == "保修" else factor + "能力"
        standard = c.model_copy(update={"standard": detail, "responses": (response,)})
        needs.append(n.model_copy(update={"number": f"Q{i}", "factor": factor,
            "question": factor + "怎么样？", "criteria": (standard,), "tasks": (),
            "scenes": (), "role": "辅助考虑因素"}))
    full = full.model_copy(update={"demand": full.demand.model_copy(update={"needs": tuple(needs)})})
    result = build(full, "为谁解决什么问题？")
    assert "8 个选购问题" in result.headline and "重视节能的家庭" in result.headline
    assert "夏季" in result.sections[0].body and "登记值为0" in result.sections[0].body
    assert "S1@T1" not in _text(result) and "P.test" not in _text(result)
    assert result.sections[0].evidence_refs == ("/demand/needs/0", "/demand/needs/1")
    assert result.sections[3].importance == "详情" and len(result.answers) == 3
    focused = build(full, "囤货后怎么分开放？")
    assert "收纳" in focused.headline and "收纳方案" in focused.sections[0].body
    assert "保修" not in focused.headline
    both = build(full, "关心收纳和包换")
    assert "收纳" in both.headline and "保修" in both.headline
    assert "夏季" not in focused.sections[0].body and "耗电" not in focused.sections[0].body
    assert "消费者证据" in build(full, "实际买家占比有多少？").headline
    unsupported = build(full, "新婚家庭会不会要收纳？")
    assert "没有单列" in unsupported.headline and "新婚" not in _text(unsupported)


def test_demand_keeps_independent_standards_and_missing_links(demand_snapshot):
    full = _profile(demand_snapshot, "consumer_demand")
    n = full.demand.needs[0]
    c = n.criteria[0]
    second = c.model_copy(update={"local_audiences": {"A2": "老人"}, "standard": "适用模式",
        "responses": (c.responses[0].model_copy(update={
            "point": None, "support": None, "prerequisites": ("只适用常规模式",)}),)})
    n = n.model_copy(update={"criteria": (c, second), "scenes": ()})
    d = full.demand.model_copy(update={"needs": (n,)})
    draft = build(full.model_copy(update={"demand": d}), "为谁解决什么问题")
    body = draft.sections[0].body
    assert body.index("节能模式") < body.index("老人") < body.index("只适用常规模式")
    assert "未见直接关联" in body and "夏季" not in body
    assert draft.options[0].label == "场景范围"
    assert "先看" in build(full.model_copy(update={"demand": d}), "对老人有什么用").headline
    empty = full.model_copy(update={"demand": d.model_copy(update={"needs": (), "originals": ()})})
    no_paths = build(empty, "收纳方面呢")
    assert "缺少本款选购问题" in no_paths.sections[0].body and not no_paths.answers
