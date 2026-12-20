import pytest

from catforge_gtm.catalog import Material, Product, ProductScope
from catforge_gtm.definition import CORE, Benefit, ProductDefinition, Quote, SellingPoint
from catforge_gtm.demand import Audience, ConsumerDemand, ContextItem, Criterion, Need, Response, Target
from catforge_gtm.message_strategy import MessageFocus, MessageStrategy, build_message_strategy, render_message_strategy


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
