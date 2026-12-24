import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from catforge_gtm.catalog import Material, Product, ProductScope, Scope
from catforge_gtm.cli import PROFILE
from catforge_gtm.definition import CORE, Benefit, ProductDefinition, Quote, SellingPoint
from catforge_gtm.demand import Audience, ConsumerDemand, ContextItem, Criterion, Need, Response, Target
from catforge_gtm.message_strategy import (MessageFocus, MessageStrategy, build_message_strategy, compose_claim_review,
                                          render_message_strategy, selected_claim)
from catforge_gtm.profile import ProfileRequest, _describe_strategy
from catforge_gtm.transport import create_app
from test_transport import client


@pytest.fixture
def profiles():
    scope = ProductScope(instance="fixture", source_id="default", project_id="fixture",
                         category_code="REFRIGERATOR", snapshot="s1", fact_manifest_hash="a" * 64)
    product = Product(sku="A", model="冰箱样例-A", node="sku-A")
    common = dict(version="v1", scope=scope, product=product, editions={}, gaps=(), status="ok")
    points = {}
    for code, label, evidence_scope in (("S1", "分区存放", "linked_parameters"),
                                        ("S2", "净味效果", "check_parameters"),
                                        ("S3", "外观设计", "manufacturer_only"),
                                        ("S4", "抽屉取物", "manufacturer_only")):
        points[code] = SellingPoint(code=code, node=f"point-{code}", name=label, statement=label,
                                    interpretation=None, evidence_scope=evidence_scope, specifications=(),
                                    quotes=(Quote(evidence_id=f"raw-{code}", excerpt=label),))
    product_sources = tuple(Material(evidence_id=f"raw-{code}", kind="selling_point", source="fixture",
                                     raw_row_id=code, value=point.name) for code, point in points.items())
    group = Benefit(code="M1", node="group-M1", role=CORE, section="core", benefit="分类收纳",
                    point_codes=tuple(points))
    definition = ProductDefinition(**common, positioning=(), groups=(group,), points=points, ungrouped=(),
                                   originals=product_sources)
    responses = tuple(Response(point=Target(code=p.code, node=p.node, name=p.name), statement=p.statement,
                               common=(), common_codes=(), prerequisites=("按说明分区",), support="厂家描述",
                               quotes=p.quotes) for p in (points["S1"], points["S2"], points["S4"]))
    criterion = Criterion(code="C1", node="criterion-1", name="食材整理", standard="分区是否方便",
                          position=1, local_audiences={"A2": "经常备餐的家庭"},
                          groups=(Target(code=group.code, node=group.node, name=group.benefit),),
                          responses=responses)
    audience = Audience(local="A1", name="同题另一客群", tags=(), source_ids=("audience-1",))
    scene = ContextItem(code="U1", node="scene-U1", name="定期备餐", meaning=None, source_kind=None,
                        source_excerpt=None, tags=())
    need = Need(node="need-1", number="Q1", role="核心选购因素", question="怎么分开放食材？",
                factor="食材整理", audiences=(audience,), scenes=(scene,), tasks=(), criteria=(criterion,), gaps=())
    demand = ConsumerDemand(**common, needs=(need,), originals=(Material(evidence_id="audience-1",
                             kind="audience_text", source="fixture", value=audience.name),))
    return definition, demand


def test_orders_distinct_points_and_preserves_direct_evidence(profiles):
    definition, demand = profiles
    first = demand.needs[0]
    extra = first.model_copy(update={"node": "need-2", "number": "Q2", "scenes": (),
                                    "role": "辅助考虑因素"})
    result = build_message_strategy(definition, demand.model_copy(update={"needs": (extra, first)}))
    assert result.status == "draft" and result.review_status == "pending"
    assert [(m.point.code, m.action, m.confidence) for m in result.messages] == [
        ("S1", "lead", "conditional"), ("S4", "support", "limited"),
        ("S3", "deemphasize", "limited"), ("S2", "hold", "pending"),
    ]
    lead = result.messages[0]
    assert [r.need_number for r in lead.routes] == ["Q1", "Q2"]
    assert lead.proposed_angle == "分类收纳" and lead.routes[0].local_audiences == {"A2": "经常备餐的家庭"}
    assert not lead.routes[0].audiences and lead.routes[0].prerequisites == ("按说明分区",)
    assert result.sources[lead.point.quotes[0].evidence_id].raw_row_id == "S1"
    assert result == MessageStrategy.model_validate_json(result.model_dump_json())
    report = render_message_strategy(result)
    assert all(x in report for x in ("分区存放", "分类收纳", "经常备餐的家庭", "定期备餐", "按说明分区", "暂缓"))
    assert "同题另一客群" not in report


def test_incomplete_or_no_direct_context_keeps_unresolved_parts(profiles):
    definition, demand = profiles
    need, = demand.needs
    use = demand.model_copy(update={"needs": (need.model_copy(update={"scenes": ()}),)})
    partial = build_message_strategy(definition, use, focus_need="Q1")
    assert partial.status == "partial" and partial.messages[0].action == "support"
    assert "场景：待核" in render_message_strategy(partial)

    criterion, = need.criteria
    without_response = criterion.model_copy(update={"responses": (criterion.responses[0].model_copy(
        update={"point": None, "quotes": ()}),)})
    use = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (without_response,)}),)})
    partial = build_message_strategy(definition, use)
    assert all(m.action in ("deemphasize", "hold") and not m.routes for m in partial.messages)

    without_graph = definition.model_copy(update={"points": {}, "groups": ()})
    without_needs = demand.model_copy(update={"needs": ()})
    only_originals = build_message_strategy(without_graph, without_needs)
    assert only_originals.status == "partial" and len(only_originals.unmapped_originals) == 4
    assert "待核厂家原文" in render_message_strategy(only_originals)
    empty = build_message_strategy(without_graph.model_copy(update={"originals": ()}), without_needs)
    assert empty.status == "unavailable" and not empty.messages


def test_rejects_mismatches_and_missing_sources(profiles):
    definition, demand = profiles
    for updates in ({"version": "stale"}, {"product": demand.product.model_copy(update={"sku": "B"})},
                    {"scope": demand.scope.model_copy(update={"project_id": "outside"})}):
        with pytest.raises(ValueError, match="版本、范围或机型不一致"):
            build_message_strategy(definition, demand.model_copy(update=updates))
    with pytest.raises(ValueError, match="未找到所选"):
        build_message_strategy(definition, demand, focus_need="missing")
    with pytest.raises(ValueError, match="原文索引缺失"):
        build_message_strategy(definition.model_copy(update={"originals": ()}), demand)
    points = dict(definition.points)
    points["S1"] = points["S1"].model_copy(update={"node": "different-SKU"})
    with pytest.raises(ValueError, match="直接卖点或原文不一致"):
        build_message_strategy(definition.model_copy(update={"points": points}), demand)


def test_focus_changes_priority_only_within_the_same_direct_response(profiles):
    definition, demand = profiles
    first, = demand.needs
    criterion, = first.criteria
    kitchen = criterion.model_copy(update={"name": "嵌入尺寸", "standard": "橱柜齐平",
                                           "responses": (criterion.responses[-1],)})
    other = first.model_copy(update={"number": "Q2", "node": "need-2", "criteria": (kitchen,),
                                    "scenes": (first.scenes[0].model_copy(update={"name": "小户型厨房"}),)})
    demand = demand.model_copy(update={"needs": (first, other)})
    default = build_message_strategy(definition, demand)
    assert default.messages[0].point.code == "S1" and "message_focus" not in default.model_dump()
    focus = MessageFocus(topics=("小厨房", "嵌入"), audience="备餐")
    result = build_message_strategy(definition, demand, message_focus=focus)
    assert result.method_version == "1.1" and result.status == "draft"
    assert result == MessageStrategy.model_validate_json(result.model_dump_json())
    lead = result.messages[0]
    assert lead.point.code == "S4" and [r.need_number for r in lead.routes] == ["Q2"]
    assert "先量预留位" in render_message_strategy(result)
    assert next(m for m in result.messages if m.point.code == "S1").action == "deemphasize"
    for restriction in (MessageFocus(topics=("小厨房", "分区")), MessageFocus(audience="同题另一客群")):
        missing = build_message_strategy(definition, demand, message_focus=restriction)
        assert missing.status == "partial" and "未找到同时符合" in missing.gaps[0]
        assert all(not m.routes for m in missing.messages)
    assert build_message_strategy(definition, demand, focus_need="Q1", message_focus=focus).status == "partial"


def test_restricted_review_does_not_convert_missing_context_to_a_promise(profiles):
    definition, demand = profiles
    need, = demand.needs
    missing = demand.model_copy(update={"needs": (need.model_copy(update={"scenes": ()}),)})
    plan = build_message_strategy(definition, missing, message_focus=MessageFocus(topics=("分区",)))
    text = render_message_strategy(plan)
    assert "建议改为" not in text and "待核" in text and "暂缓" in text
    assert plan.messages[0].action == "support"
    with pytest.raises(ValueError):
        MessageFocus(topics=("未知",))


def _install_case(profiles):
    definition, demand = profiles
    need, = demand.needs
    base, = need.criteria
    # Record the supporting point before the more important size constraint. Both are
    # customer-facing statements, but "小占地" is not proof of fitting the recess.
    footprint = base.model_copy(update={"node": "footprint", "name": "占地", "standard": "小占地",
                                        "responses": (base.responses[0],)})
    fit = base.model_copy(update={"node": "fit", "name": "嵌入尺寸", "standard": "核对柜位与机身宽度",
                                  "local_audiences": {"A2": "老人家庭", "A3": "年轻人家庭"},
                                  "responses": (base.responses[-1],)})
    scene = need.scenes[0].model_copy(update={"name": "小户型的厨房"})
    need = need.model_copy(update={"scenes": (scene,), "criteria": (footprint, fit)})
    return definition, demand.model_copy(update={"needs": (need,)})


def test_installation_priority_and_exactly_one_scenario(profiles):
    definition, demand = _install_case(profiles)
    focus = MessageFocus(topics=("小厨房",), terms=("小厨房",))
    plan = build_message_strategy(definition, demand, message_focus=focus)
    lead, second = plan.messages[:2]
    assert lead.point.code == "S4" and second.point.code == "S1" and second.action == "support"
    claim = selected_claim(plan)
    assert claim.criterion_node == "fit" and claim.scene_nodes == ("scene-U1",)
    assert "安装图" in claim.suggestion and "不等于开孔" in "".join(claim.limits)
    assert "占地口径" in plan.reviews[1].suggestion
    report = _describe_strategy(plan, ProfileRequest(sku="A", profile_type="message_strategy", message_focus=focus))
    why = report.follow_ups[1]
    assert why.evidence_refs == ("E1", "E2") and second.reason in why.answer
    assert "分母为零" in report.follow_ups[2].answer
    need, = demand.needs
    for name in ("厨房", "小户型", "另一间厨房", "不适用于小厨房", "非小厨房"):
        other = need.model_copy(update={"scenes": (need.scenes[0].model_copy(update={"name": name}),)})
        missing = build_message_strategy(definition, demand.model_copy(update={"needs": (other,)}), message_focus=focus)
        assert missing.selection == "missing" and not selected_claim(missing)
    assert build_message_strategy(*profiles, message_focus=focus).selection == "missing"
    with pytest.raises(ValueError, match="不对应"):
        MessageFocus(topics=("小厨房",), terms=("囤菜",))


def test_same_point_reselects_path_and_revokes_old_copy(profiles):
    definition, demand = _install_case(profiles)
    need, = demand.needs
    other = need.model_copy(update={"node": "n3", "number": "Q3", "question": "怎样避免串味？",
                                    "criteria": (need.criteria[1].model_copy(update={"node": "odor", "name": "防串味",
                                                                                 "standard": "独立制冷"}),)})
    two = demand.model_copy(update={"needs": (other, need)})
    focus = MessageFocus(audience="老人")
    ambiguous = build_message_strategy(definition, two, message_focus=focus)
    assert ambiguous.selection == "choose" and not selected_claim(ambiguous)
    assert all(not r.suggestion for r in ambiguous.reviews) and "Q1" in ambiguous.gaps[0] and "Q3" in ambiguous.gaps[0]
    plan = build_message_strategy(definition, two, focus_need="Q1", message_focus=focus)
    claim = selected_claim(plan)
    assert claim.audience_ids == ("A2",) and claim.need_node == need.node
    odor = build_message_strategy(definition, two, focus_need="Q3", message_focus=MessageFocus(topics=("串味",)))
    assert selected_claim(odor).point_node == claim.point_node and selected_claim(odor).criterion_node == "odor"
    assert "串味" in selected_claim(odor).suggestion and "预留位" not in selected_claim(odor).suggestion
    for changed in (odor, build_message_strategy(definition, two, focus_need="Q1",
                                                message_focus=MessageFocus(audience="年轻人")),
                    plan.model_copy(update={"version": "v2"}), plan.model_copy(update={"sources": {}})):
        with pytest.raises(ValueError, match="原主张"):
            selected_claim(changed, expected=claim.binding)
    for topics in (("小厨房", "串味"), ("串味",)):
        conflict = build_message_strategy(definition, two, focus_need="Q1", message_focus=MessageFocus(topics=topics))
        assert conflict.selection == "missing" and not any(m.routes for m in conflict.messages)
        with pytest.raises(ValueError, match="撤下"):
            selected_claim(conflict, expected=claim.binding)


def test_negative_conditions_do_not_produce_a_claim_or_reuse_previous_assets(profiles):
    definition, demand = _install_case(profiles)
    need, = demand.needs
    fit = need.criteria[1].model_copy(update={"name": "安装方式", "standard": "适合嵌入"})

    def evaluate(standard, *, name="安装方式", scene="厨房不大", audience="老人家庭", focus="嵌入"):
        criterion = fit.model_copy(update={"name": name, "standard": standard, "local_audiences": {"A2": audience}})
        use = need.model_copy(update={"criteria": (criterion,), "scenes": (need.scenes[0].model_copy(
            update={"name": scene}),)})
        return build_message_strategy(definition, demand.model_copy(update={"needs": (use,)}), focus_need="Q1",
                                      message_focus=MessageFocus(topics=(focus,) if focus else (), audience="老人"))

    prior = selected_claim(evaluate("适合嵌入"))
    assert prior and selected_claim(evaluate("三侧无缝真平嵌"))
    assert selected_claim(evaluate("不可嵌入", focus=None)) is None
    assert selected_claim(evaluate("适合嵌入", focus="小厨房"))
    assert selected_claim(evaluate("担心串味", focus="串味"))
    assert selected_claim(evaluate("不同食材不串味", focus="串味"))
    for standard in ("不适合嵌入", "不支持嵌入", "不可嵌入", "不能嵌入", "不需要嵌入", "嵌入安装不支持",
                     "不支持平嵌，另有嵌入描述", "嵌入待核"):
        for name in ("安装方式", "嵌入尺寸"):
            plan = evaluate(standard, name=name)
            assert plan.selection == "missing" and selected_claim(plan) is None, standard
            assert not any(m.suggestion for m in plan.reviews)
            with pytest.raises(ValueError, match="撤下"):
                selected_claim(plan, expected=prior.binding)
    for variation in ({"scene": "不建议用于小厨房"}, {"scene": "不适合小厨房"}, {"audience": "没有老人的家庭"},
                      {"audience": "非老人家庭"}, {"audience": "老人除外"}):
        plan = evaluate("适合嵌入", focus="小厨房", **variation)
        assert plan.selection == "missing" and selected_claim(plan) is None
    # Recheck the path even when presented with a previously selected result.
    stale = evaluate("适合嵌入")
    lead = stale.messages[0]
    denied = lead.routes[0].model_copy(update={"standard": "不能嵌入"})
    changes = {"messages": (lead.model_copy(update={"routes": (denied,)}), *stale.messages[1:])}
    with pytest.raises(ValueError, match="路径"):
        selected_claim(stale.model_copy(update=changes), expected=prior.binding)


@pytest.mark.parametrize("options", [
    {"message_focus": MessageFocus()},
    {"message_focus": MessageFocus(), "focus_need": "Q1"},
    {"message_focus": MessageFocus(topics=("分区",))},
])
def test_explicit_counterevidence_precedes_every_optional_filter(profiles, options):
    definition, demand = profiles
    need, = demand.needs
    base, = need.criteria
    response = base.responses[0]

    def evaluate(standard, *, support="厂家描述", product=definition, reply=response):
        criterion = base.model_copy(update={"name": "分区存放", "standard": standard,
                                            "responses": (reply.model_copy(update={"support": support}),)})
        use = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (criterion,)}),)})
        return build_message_strategy(product, use, **options)

    prior = selected_claim(evaluate("分区存放"))
    assert prior is not None
    invalid = [evaluate("不支持分区存放"), evaluate("分区存放不可行"), evaluate("分区存放", support="不能分区存放")]
    # Change just the signed-off source excerpt in both upstream records. A positive
    # criterion does not outweigh the manufacturer's explicit rejection.
    point = definition.points["S1"]
    quote = point.quotes[0].model_copy(update={"excerpt": "不支持分区存放"})
    points = dict(definition.points, S1=point.model_copy(update={"quotes": (quote,)}))
    originals = tuple(m.model_copy(update={"value": quote.excerpt}) if m.evidence_id == quote.evidence_id
                      else m for m in definition.originals)
    invalid.append(evaluate("分区存放", product=definition.model_copy(update={"points": points, "originals": originals}),
                            reply=response.model_copy(update={"quotes": (quote,)})))
    for plan in invalid:
        assert plan.selection == "missing" and selected_claim(plan) is None
        blocked = next(m for m in plan.messages if m.point.code == "S1")
        assert blocked.action == "hold" and "反证" in blocked.reason
        assert not any(row.suggestion for row in plan.reviews)
        with pytest.raises(ValueError, match="已撤下"):
            selected_claim(plan, expected=prior.binding)


def test_pending_evidence_preserves_legacy_ranking_but_does_not_authorize_new_copy(profiles):
    definition, demand = profiles
    need, = demand.needs
    base, = need.criteria

    def evaluate(support, focus):
        response = base.responses[0].model_copy(update={"support": support})
        criterion = base.model_copy(update={"name": "分区存放", "standard": "分区存放", "responses": (response,)})
        use = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (criterion,)}),)})
        return build_message_strategy(definition, use, message_focus=focus)

    for text in ("效果待核", "未确认", "证据不足", "没有充分证据", "无法确认", "尚未验证", "不能据此证明",
                 "未提供证据", "未能证实分区存放", "无法证实分区存放", "不能直接比较", "不能横向对比",
                 "尚未提供有效的实测数据", "不能据此承诺效果", "不能直接与竞品比较", "不能直接与其他机型比较",
                 "不能与另一款产品直接做横向对比", "无证据", "无证据证明分区存放功能", "暂未明确分区状态",
                 "无分区存放功能的资料", "未提供分区存放功能的证据", "无法确认有无分区存放功能", "是否有分区功能"):
        legacy = evaluate(text, None)
        assert legacy.method_version == "1.0" and legacy.messages[0].action == "lead"
        assert legacy.messages[0].point.code == "S1" and legacy.messages[0].routes[0].upstream_support == text
        assert {"reviews", "message_focus", "selection"}.isdisjoint(legacy.model_dump())
        assert selected_claim(legacy) is None and "反证" not in render_message_strategy(legacy)
        review = evaluate(text, MessageFocus())
        item = next(m for m in review.messages if m.point.code == "S1")
        assert item.action == "hold" and item.confidence == "pending" and selected_claim(review) is None
        assert "尚待核实" in render_message_strategy(review) and "反证" not in render_message_strategy(review)
    for text in ("无霜功能", "三侧无缝真平嵌", "不同食材不串味"):
        assert selected_claim(evaluate(text, MessageFocus())) is not None
    for focus in (None, MessageFocus(), MessageFocus(topics=("分区",))):
        for text in ("不能分区存放", "效果待核，且不支持分区存放", "未提供分区存放功能", "未能实现分区存放",
                     "不能直接比较，且未提供分区存放功能", "未能实现分区存放，未提供证据",
                     "无分区存放功能", "并无分区存放功能", "不带分区存放功能", "不含分区存放功能",
                     "未搭载分区存放功能", "不具备分区存放功能", "未搭载无霜功能", "不 带 分区存放功能",
                     "不能直接与竞品比较，但本款无分区存放功能", "无分区存放功能且未提供测试证据", "没有无霜功能"):
            plan = evaluate(text, focus)
            item = next(m for m in plan.messages if m.point.code == "S1")
            assert item.action == "hold" and "反证" in item.reason and selected_claim(plan) is None


def test_withdrawn_quote_reselects_a_different_lead_without_reusing_material(profiles):
    definition, demand = _install_case(profiles)
    focus = MessageFocus(topics=("小厨房",))
    previous = selected_claim(build_message_strategy(definition, demand, message_focus=focus))
    need, = demand.needs
    old, fit = need.criteria
    source = next(m for m in definition.originals if m.evidence_id == "raw-S4")
    bad = definition.model_copy(update={"originals": tuple(m.model_copy(update={"value": "别的原话"}) if m == source
                                                           else m for m in definition.originals)})
    with pytest.raises(ValueError, match="引文"):
        build_message_strategy(bad, demand, message_focus=focus)
    # Rebuild both receipts without this quote. This is different from tampering with a signed reply.
    points = dict(definition.points, S4=definition.points["S4"].model_copy(update={"quotes": ()}))
    definition = definition.model_copy(update={"points": points, "originals": tuple(
        m for m in definition.originals if m != source)})
    fit = fit.model_copy(update={"responses": (fit.responses[0].model_copy(update={"quotes": ()}),)})
    demand = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (old, fit)}),)})
    result = build_message_strategy(definition, demand, message_focus=focus)
    assert selected_claim(result).point_node != previous.point_node
    assert not any(r.suggestion for r in result.reviews if r.point_node == previous.point_node)
    with pytest.raises(ValueError, match="原主张"):
        selected_claim(result, expected=previous.binding)


@pytest.mark.parametrize("topic,claim,criterion,condition,limit,check", [
    ("小厨房", "三侧不留缝嵌入，正面不凸出", "嵌入尺寸与占地", "需保持平嵌安装条件", "实际安装条件待核", "预留位"),
    ("串味", "双系统独立制冷，互不干扰", "串味控制", "需保持独立制冷开启", "缺少实测温度波动数据", "隔离方式"),
])
def test_only_documented_design_checks_survive_a_separate_field_test_gap(
        profiles, topic, claim, criterion, condition, limit, check):
    definition, demand = _install_case(profiles)
    need, = demand.needs
    _, base = need.criteria
    response, = base.responses
    raw = definition.points["S4"]
    focus = MessageFocus(topics=(topic,))

    def evaluate(support, excerpt=claim):
        quote = raw.quotes[0].model_copy(update={"excerpt": excerpt})
        sources = tuple(m.model_copy(update={"value": excerpt}) if m.evidence_id == quote.evidence_id else m
                        for m in definition.originals)
        point = raw.model_copy(update={"name": claim, "statement": claim, "quotes": (quote,)})
        product = definition.model_copy(update={"points": dict(definition.points, S4=point), "originals": sources})
        reply = response.model_copy(update={"statement": claim, "quotes": (quote,), "support": support})
        row = base.model_copy(update={"name": criterion, "standard": criterion, "responses": (reply,)})
        updated = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (row,)}),)})
        return build_message_strategy(product, updated, message_focus=focus)

    support = condition + "；" + limit
    approved = selected_claim(evaluate(support))
    assert approved and check in approved.suggestion and claim not in approved.suggestion
    assert support in "".join(approved.limits) and limit in render_message_strategy(evaluate(support))
    for plan in (evaluate(limit), evaluate(support, "外观设计"), evaluate(condition + "；证据不足"),
                 evaluate(support + "，单位待核"), evaluate(support + "，不具备该功能")):
        assert plan.selection == "missing" and selected_claim(plan) is None
        with pytest.raises(ValueError, match="已撤下"):
            selected_claim(plan, expected=approved.binding)


def test_area_with_its_own_quote_complements_the_same_dimension_criterion(profiles):
    definition, demand = _install_case(profiles)
    need, = demand.needs
    area, fit = need.criteria
    point = definition.points["S1"]
    text = "占地约0.5平方米"
    quote = point.quotes[0].model_copy(update={"excerpt": text})
    point = point.model_copy(update={"name": text, "statement": text, "quotes": (quote,)})
    sources = tuple(m.model_copy(update={"value": text}) if m.evidence_id == quote.evidence_id else m
                    for m in definition.originals)
    definition = definition.model_copy(update={"points": dict(definition.points, S1=point), "originals": sources})
    reply = area.responses[0].model_copy(update={"statement": text, "quotes": (quote,)})
    fit = fit.model_copy(update={"name": "嵌入尺寸与占地", "responses": (reply, *fit.responses)})
    demand = demand.model_copy(update={"needs": (need.model_copy(update={"criteria": (fit,)}),)})
    plan = build_message_strategy(definition, demand, message_focus=MessageFocus(topics=("小厨房",)))
    assert selected_claim(plan).point_node == "point-S4" and plan.messages[1].action == "support"
    assert "占地口径" in plan.reviews[1].suggestion and "不能替代" in plan.messages[1].reason


def _live_scope(case):
    scope = Scope(**case[0].scope.model_dump(), period="P", algorithm="M")
    return tuple(profile.model_copy(update={"scope": scope}) for profile in case)


def test_scope_subclass_binds_only_the_declared_fields_and_rechecks_after_transport(profiles):
    for case in (profiles, _live_scope(profiles)):
        plan = build_message_strategy(*case, message_focus=MessageFocus())
        original = selected_claim(plan)
        assert original is not None
        assert set(plan.model_dump()["scope"]) == set(ProductScope.model_fields)
        restored = MessageStrategy.model_validate(plan.model_dump())
        for value in (plan, restored, MessageStrategy.model_validate_json(plan.model_dump_json())):
            assert selected_claim(value, expected=original.binding) == original
            assert value.reviews == tuple(compose_claim_review(value, m) for m in value.messages)
        changed = restored.scope.model_copy(update={"project_id": "unrelated"})
        with pytest.raises(ValueError, match="原主张"):
            selected_claim(restored.model_copy(update={"scope": changed}), expected=original.binding)


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required only for the adapter contract test")
def test_python_findings_round_trip_through_the_actual_js_verifier(profiles):
    root = Path(__file__).resolve().parents[3]
    focus = MessageFocus(topics=("小厨房",), terms=("小厨房",))
    query = ProfileRequest(sku="冰箱样例-A", lookup="model", profile_type="message_strategy", message_focus=focus)
    async def transmit(case):
        result = build_message_strategy(*case, message_focus=focus)
        workflow = (PROFILE, ProfileRequest, lambda request: _describe_strategy(result, request))
        app = create_app("fixture", workflows={PROFILE.name: workflow}, check_current=lambda: None)
        async with client(app) as session:
            report = await session.call_tool(PROFILE.name, query.model_dump(mode="json", exclude_none=True))
            assert not report.isError and report.structuredContent["strategy"] == result.model_dump(mode="json")
            return report.structuredContent

    for case in (_install_case(profiles), profiles):
        data = asyncio.run(transmit(_live_scope(case)))
        subprocess.run(["node", "--input-type=module", "-e", """
            import assert from 'node:assert/strict';
            import {readFileSync} from 'node:fs';
            import study from './tools/openclaw/manager-answer/studies/CS-01.mjs';
            const data = JSON.parse(readFileSync(0, 'utf8'));
            const input = {prompt: '小厨房，冰箱样例-A先讲什么？', models: ['冰箱样例-A']};
            const ctx = {...input, args: study.args(input)};
            assert.ok(!('period' in data.scope) && !('algorithm' in data.strategy.scope));
            assert.equal(study.verify(data, ctx), true);
            assert.ok(study.present(data, ctx).primary.length);
            const wrong = structuredClone(data);
            wrong.scope.project_id = wrong.strategy.scope.project_id = 'unrelated';
            assert.throws(() => study.verify(wrong, ctx));
            data.strategy.reviews[0].need_node = 'wrong';
            assert.throws(() => study.verify(data, ctx));
        """], input=json.dumps(data, ensure_ascii=False), text=True, check=True, cwd=root, timeout=15)
