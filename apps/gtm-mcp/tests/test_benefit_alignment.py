from types import SimpleNamespace

import pytest

from catforge_gtm.benefit_alignment import align, directional, project
from catforge_gtm.decision_evidence import Connection, ValueSource


def profile(text, *, statement=None, restricted=False, held=False, category="RANGE_HOOD", sku="X"):
    link = Connection(standard=f"{sku}/R1", point="S1", label="卖点", concern="问题",
                      reasons=["H1"], axes=["a"], parameters=[])
    claim = ValueSource(kind="claim", value=text, evidence_id="p/E1.1", label="功能", links=[link])
    card = dict(source="v", limits=[], reasons={"H1": dict(role="核心", text=statement or text)},
                evidence_scope=dict(version=1, source="v", sku=sku, paths={}, closed=False, fields=[], slots=[],
                                    priority=[] if restricted else ["H1"], holds=["H1"] if held else [],
                                    disputed=[], compare_only=["H1"] if restricted else [], background=[]))
    pack = SimpleNamespace(cards={sku: card}, decision_sources={sku: (claim, claim)}, drivers={"a": "维护"})
    return project(pack, sku, category)


def test_independent_results_and_conditional_direction():
    a = profile("监测烟道压力和油烟大小，自动调节风速，防止倒灌")
    b = profile("根据烟道阻力自动调节风压", sku="Y")
    assert len(a.core) == 2
    assert {align(u, b).state for u in a.core} == {"部分", "未证实"}
    assert align(b.core[0], a).state == "主打"
    assert all(len(u.evidence) == 1 for u in a.core)


@pytest.mark.parametrize("claim,state", [
    ("免拆洗", "具备"), ("自动清洁", "未证实"), ("内部自动清洁", "部分"),
    ("无需拆机", "具备"), ("不能免拆洗", "未证实"), ("磁吸油网轻松拆洗", "未证实"),
])
def test_cleaning_is_not_a_synonym_for_no_disassembly(claim, state):
    b = profile(claim, restricted=True)
    assert not b.core
    assert align(profile("免拆洗").core[0], b).state == state


def test_held_and_motor_durability_are_not_positive_claims():
    u = profile("保持持久大吸力").core[0]
    assert align(u, profile("电机耐用", statement="长期保持吸力")).state == "仅理由"
    assert align(u, profile("保持持久大吸力", held=True)).state == "未证实"
    assert align(u, profile("电机长效耐用")).state == "未证实"


def test_operations_are_not_added_to_result_count():
    a = profile("一键启动内部自动清洁，无需拆机，自动提示清洗")
    assert {x.label for x in a.operations} == {"手动触发", "机器执行", "无需拆机", "提示清洗"}
    assert {u.label for u in a.core} == {"内部日常免拆洗", "自动清洗"}
    assert [x.label for x in profile("无需拆机即可日常保养", restricted=True).operations] == ["无需拆机"]


def test_conditions_and_outcomes_have_distinct_denominators():
    a = profile("玻璃面板防油抗污抗指纹，一擦即净不留痕")
    assert len(a.core) == 3
    assert sorted(len(u.conditions) for u in a.core) == [0, 0, 2]
    b = profile("玻璃面板抗指纹")
    assert "部分" in [align(u, b).state for u in a.core]


def test_new_category_and_dimension_only_fallback():
    assert profile("自动投放洗衣液", category="WASHER").core[0].label == "自动投放洗涤剂"
    a = profile("自定义说法", category="new")
    assert a.core[0].level == "维度"
    assert align(a.core[0], a).state == "同维度"


@pytest.mark.parametrize("grade,state", [("D", "主打"), ("P", "部分"), ("U", "未证实"), ("S", "未证实")])
def test_directional_review_caps_positive_match(grade, state):
    a = profile("免拆洗")
    b = profile("免拆洗", sku="Y")
    check = SimpleNamespace(reasons=("H1", "H1"), match=grade)
    assert directional(a.core[0], a, b, [check]).state == state
    assert directional(b.core[0], b, a, []).state == "主打"
