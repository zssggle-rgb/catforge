"""Synthetic graph paths. The same concern and driver intentionally appear on both sides."""
from types import SimpleNamespace

import pytest

from catforge_gtm.benefit_alignment import align, directional, project
from catforge_gtm.decision_evidence import Connection, ValueSource


def profile(category, *passages, reason="日常使用更便利", restricted=False, sku="A"):
    sources = []
    for i, passage in enumerate(passages, 1):
        slot, point, label, text = (i, i, "功能", passage) if isinstance(passage, str) else passage
        link = Connection(standard=f"{sku}/R1", point=f"S{point}", label=label, concern="便利性",
                          reasons=["H1"], axes=["a"], parameters=[])
        sources.append(ValueSource(kind="claim", value=text, evidence_id=f"row/{slot}/E{slot}.{i}",
                                   label=label, links=[link]))
    card = dict(source="v", limits=[], reasons={"H1": dict(role="核心", text=reason)},
                evidence_scope=dict(version=1, source="v", sku=sku, paths={}, closed=False, fields=[], slots=[],
                                    priority=[] if restricted else ["H1"], holds=[], disputed=[],
                                    compare_only=["H1"] if restricted else [], background=[]))
    pack = SimpleNamespace(cards={sku: card}, decision_sources={sku: sources}, drivers={"a": "便利性"})
    return project(pack, sku, category)


def results(item):
    return [u for u in item.core if u.level == "结果"]


@pytest.mark.parametrize("category,left,right", [
    ("TV", "防眩屏", "超低反射屏幕"),
    ("TV", "抗眩光", "减少环境光反射"),
    ("TV", "防反射屏", "减少屏幕倒影"),
    ("AC", "内机自清洁", "蒸发器自动清洗"),
    ("AC", "空调内部自清洁", "内机洁净"),
    ("REFRIGERATOR", "制冰水路抑菌", "制冰系统抗菌"),
    ("WASHER", "洗衣液智能投放", "自动添加洗涤剂"),
    ("RANGE_HOOD", "无需拆机清洗", "免拆洗"),
    ("RANGE_HOOD", "无需手动拆洗", "免拆机"),
    ("REFRIGERATOR", "快速出冰", "即刻取冰"),
    ("REFRIGERATOR", "出冰速度更快", "快速出冰"),
    ("REFRIGERATOR", "储冰量大", "储冰更多"),
    ("FREEZER", "停电保冷", "断电锁冷"),
    ("ELECTRIC_WATER_HEATER", "缩短接力洗等待时间", "两人接续洗浴无需等待"),
    ("ELECTRIC_WATER_HEATER", "热水量更多", "供水量更大"),
    ("ELECTRIC_WATER_HEATER", "热水续接更快", "续接时间短"),
])
def test_equivalent_results_are_symmetric_and_keep_the_quotes(category, left, right):
    a = profile(category, left)
    b = profile(category, right, sku="B")
    x, = results(a)
    y, = results(b)
    assert align(x, b).state == align(y, a).state == "主打"
    ref, = align(x, b).evidence
    assert b.evidence[ref].passages == (right,)
    assert b.evidence[ref].basis == "原句"


@pytest.mark.parametrize("category,left,right", [
    ("TV", "防眩光", "减少运动画面拖影"),
    ("AC", "机内自清洁", "自动净化室内空气"),
    ("AC", "蒸发器抑菌", "室内空气抑菌"),
    ("AC", "室内机低噪运行", "室外机静音运行"),
    ("WASHER", "洗衣液自动投放", "自动投放柔顺剂"),
    ("WASHER", "洗衣筒抑菌", "衣物抑菌"),
    ("RANGE_HOOD", "吸烟不碰头", "嵌入后与橱柜齐平"),
    ("REFRIGERATOR", "大容量储冰", "快速出冰"),
    ("REFRIGERATOR", "冷藏室净味", "制冰系统除味"),
    ("FREEZER", "断电保冷", "快速冷冻"),
    ("ELECTRIC_WATER_HEATER", "热水量提升", "缩短接力洗等待时间"),
    ("ELECTRIC_WATER_HEATER", "持续供水时间更长", "热水续接更快"),
    ("ELECTRIC_WATER_HEATER", "缩短首次加热等待", "缩短接力洗等待时间"),
])
def test_shared_driver_never_substitutes_for_another_object_or_outcome(category, left, right):
    a, b = profile(category, left), profile(category, right)
    assert results(a) and results(b)
    assert all(align(u, b).state == "未证实" for u in results(a))
    assert all(align(u, a).state == "未证实" for u in results(b))


@pytest.mark.parametrize("category,left,right", [
    ("WASHER", "安装总深580mm", "机身深度580mm"),
    ("REFRIGERATOR", "储冰量60块", "60分钟出冰"),
    ("ELECTRIC_WATER_HEATER", "供水量100升", "续接时间10分钟"),
])
def test_bare_measurements_are_distinct_dimensions_only(category, left, right):
    a, b = profile(category, left), profile(category, right)
    u, = a.core
    assert u.level == "维度"
    assert align(u, a).state == "同维度"
    assert align(u, b).state == "未证实"


def test_multiple_results_are_independent_and_exclude_repeated_synonyms():
    item = profile("REFRIGERATOR", "大容量储冰，快速出冰", "即刻取冰")
    assert len(results(item)) == 2
    assert sorted(len(u.evidence) for u in item.core) == [1, 2]
    assert not item.unresolved


@pytest.mark.parametrize("text", ["清洗提醒", "自动清洗提示", "自动提醒清洗", "提醒启动自清洁"])
def test_reminders_do_not_establish_execution_even_with_a_stronger_title(text):
    item = profile("RANGE_HOOD", (1, 1, "自动清洗", text), reason="自动清洗")
    assert not results(item)
    assert [op.label for op in item.operations] == ["提示清洗"]
    assert align(results(profile("RANGE_HOOD", "自动清洗"))[0], item).state == "仅理由"


def test_operations_are_local_to_the_supporting_passage():
    item = profile("RANGE_HOOD", "一键启动照明", "提示清洗", "自动启动清洗", "无需拆机")
    quotes = {op.label: {q for ref in op.evidence for q in item.evidence[ref].quotes}
              for op in item.operations}
    assert quotes == {"提示清洗": {"E2.2"}, "自动触发": {"E3.3"}, "机器执行": {"E3.3"},
                      "无需拆机": {"E4.4"}}
    manual = profile("RANGE_HOOD", "一键自清洁")
    assert {op.label for op in manual.operations} == {"机器执行", "手动触发"}


@pytest.mark.parametrize("other_slot,other_point", [(2, 1), (1, 2)])
def test_context_cannot_cross_sources_or_points(other_slot, other_point):
    item = profile("FREEZER", (1, 1, "提醒", "断电报警"), (other_slot, other_point, "保温", "长效保冷"))
    assert not results(item)


def test_only_connected_qualifiers_are_cited_and_review_remains_directional():
    item = profile("RANGE_HOOD", (1, 1, "调节", "根据烟道阻力"), (1, 1, "调节", "自动调节风压"),
                   (1, 2, "监测", "检测油烟浓度"), (1, 1, "调节", "不碰头"))
    unit = next(u for u in item.core if u.label == "自动调节排烟强度")
    assert unit.conditions == ("烟道阻力",)
    ref, = unit.evidence
    assert item.evidence[ref].quotes == ("E1.1", "E1.2")
    peer = profile("RANGE_HOOD", "根据烟道压力自动调节风量", restricted=True, sku="B")
    assert align(unit, peer).state == "具备" and not peer.core
    check = SimpleNamespace(reasons=(), left=("E1.2",), right=("E1.1",), match="S")
    assert directional(unit, item, peer, [check]).state == "未证实"


def test_conditions_do_not_leak_from_unrelated_reasons_or_disputed_text():
    bright = profile("TV", "强光下防眩")
    ordinary = profile("TV", "低反屏", "强光下亮度提升")
    a, = results(bright)
    b, = results(ordinary)
    assert a.conditions and not b.conditions
    assert align(a, ordinary).state == "部分"
    assert align(b, bright).state == "主打"
    assert align(a, profile("TV", "低反屏", reason="强光防眩", restricted=True)).state == "部分"


@pytest.mark.parametrize("text", ["不支持抗眩光", "能否防眩？", "普通机型低反屏", "未配备防眩屏",
                                  "低反应时间", "低反差显示", "低反光效果待确认"])
def test_no_inference_from_negation_questions_or_unrelated_substrings(text):
    assert not results(profile("TV", text))


def test_independent_clauses_do_not_supply_objects_or_conditions():
    washer = profile("WASHER", "自动投放柔顺剂，洗衣液手动添加")
    assert [u.label for u in results(washer)] == ["自动投放柔顺剂"]
    assert not results(profile("FREEZER", "断电提醒，日常保温"))
    assert not results(profile("FREEZER", "断电报警", "日常保温"))
    assert not results(profile("REFRIGERATOR", "20秒出冰"))
    assert not results(profile("ELECTRIC_WATER_HEATER", "供水量大于100升"))
    assert not results(profile("TV", "低反屏，强光提升亮度"))[0].conditions
    assert not profile("WASHER", "手动清洗滤网").operations
    both = profile("AC", "内机自清洁并净化室内空气")
    assert len(results(both)) == 2
    assert [op.label for op in both.operations] == ["机器执行"]


def test_graph_can_clarify_a_short_quote_but_cannot_reverse_it():
    supported = profile("RANGE_HOOD", "排烟顺畅", reason="高峰期排烟顺畅")
    u, = results(supported)
    assert u.conditions == ("高峰",)
    assert supported.evidence[u.evidence[0]].basis == "图谱解释"
    disputed = profile("RANGE_HOOD", "排烟顺畅", reason="高峰期排烟顺畅", restricted=True)
    assert align(u, disputed).state == "仅理由"
    denied = profile("RANGE_HOOD", "监测烟道压力，不支持自动调节风压", reason="根据烟道压力自动调节风压")
    assert not results(denied)


def test_conditions_need_joint_evidence_on_the_corresponding_result():
    combined = profile("TV", "强光下侧看防眩光")
    separate = profile("TV", "强光下防眩光", "侧视低反射")
    assert align(results(combined)[0], separate).state == "部分"
    assert align(results(separate)[0], combined).state == "主打"
    peer = profile("TV", "侧看抗眩光", "强光下低反屏", sku="B")
    assert directional(results(combined)[0], combined, peer, ()).state == "部分"
    assert directional(results(separate)[0], separate, peer, ()).state == "主打"


def test_usage_conditions_are_not_installation_claims():
    installed = profile("REFRIGERATOR", "平嵌安装与橱柜齐平")
    opened = profile("REFRIGERATOR", "90度开门能取出整个抽屉")
    assert align(results(installed)[0], opened).state == "未证实"
    assert align(results(opened)[0], installed).state == "未证实"
    assert align(results(opened)[0], profile("REFRIGERATOR", "90度开门可拉出抽屉")).state == "部分"


def test_a_confirmed_graph_target_qualifies_the_quote_without_becoming_a_new_action():
    drum = profile("WASHER", (1, 1, "内筒", "抑菌"))
    laundry = profile("WASHER", "抑菌", reason="衣物抗菌")
    x, = results(drum)
    y, = results(laundry)
    assert drum.evidence[x.evidence[0]].basis == laundry.evidence[y.evidence[0]].basis == "图谱解释"
    assert align(x, laundry).state == align(y, drum).state == "未证实"
    assert not results(profile("WASHER", "内筒与衣物抗菌"))
    assert not results(profile("RANGE_HOOD", "油网免拆洗"))[0].label.startswith("内部")


def test_multiple_passages_preserve_separate_measurements_and_results():
    item = profile("WASHER", "机身纤薄", "安装总深580毫米")
    assert len(results(item)) == 1
    dimension, = [u for u in item.core if u.level == "维度"]
    assert item.evidence[dimension.evidence[0]].passages == ("安装总深580毫米",)
    assert align(dimension, profile("WASHER", "机身深度580毫米")).state == "未证实"
