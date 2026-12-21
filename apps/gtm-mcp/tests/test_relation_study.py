"""Static relationships stay directional, even when both reports mention the same pair."""
from types import SimpleNamespace

import pytest

from catforge_gtm.categories import RoutingError
from catforge_gtm.impact_report import ImpactRequest, explain_impact
from catforge_gtm.relation_study import build
from catforge_gtm.research import present
from catforge_gtm.sample import sample
from test_choices import bundle
from test_release import release


def brief(s, prompt, **args):
    full = explain_impact(s, ImpactRequest(**{"view": "both", **args}))
    query = SimpleNamespace(prompt=prompt, follow_up=None, with_evidence=True, plan=True)
    return present(full, query, "CR-05", build)


def test_reverse_keeps_own_board_separate_from_opposite_choice(release):
    s = bundle(release, pairs=("XB",), ranked=True)
    # This fixture publishes only the first two places. A raw rank of 4 is unavailable.
    short = brief(s, "看原榜", competitor="X")
    assert "第4" not in short.manager_report and "截断" in short.manager_report
    s.rankings.boards["A"] = s.rankings.boards["A"].model_copy(update={"top_n": 10})
    result = brief(s, "X型-1跟哪些我品争顾客", competitor="X")
    assert result.subjects == ("X型-1",)
    assert result.sections[0].label == "先看B B型-1"
    assert "X X型-1把B B型-1列为方案竞品" in result.sections[0].body
    assert "未见B B型-1把X X型-1" in result.sections[1].body
    assert "1款仅见榜单关联" in result.manager_report
    assert "1款我品缺原榜" in result.manager_report
    assert "本款竞品缺原榜" in result.manager_report
    assert len(result.follow_ups) == 3
    assert "X X型-1在A A型-1的榜上第4" in result.follow_ups[0].answer
    assert "省空间" in result.follow_ups[1].answer
    assert "从竞品出发1款" in result.follow_ups[2].answer
    assert "/matches/0/competitor_to_own" in result.evidence_paths
    assert brief(s, "覆盖得全吗", competitor="X").sections[0].label == "查询范围"
    board = brief(s, "X型-1在A型-1榜上排第几", competitor="X")
    assert board.subjects == ("X型-1", "A型-1")
    assert "第4" in board.sections[0].body and "B型-1" not in board.manager_report


def test_forward_does_not_merge_channels_or_dimensionally_different_tasks(release):
    s = bundle(release, pairs=("AX", "XA"), ranked=True)
    for key, channel, task in [(("A", "X"), "平台电商", "平嵌"), (("X", "A"), "专业电商", "净化")]:
        edge = s.choices.edges[key]
        detail = edge.rationale
        decision = detail.decision.model_copy(update={"task": task})
        detail = detail.model_copy(update={"decision": decision, "channel": channel})
        s.choices.edges[key] = edge.model_copy(update={"rationale": detail})
    result = brief(s, "A型-1有哪些备选", own="A")
    assert "平台电商" in result.sections[0].body and "平嵌" in result.sections[0].body
    assert "专业电商" in result.sections[1].body and "净化" in result.sections[1].body
    assert "其他选购关联" not in result.manager_report
    assert "去重后，1款" in result.manager_report
    assert "专业电商" in brief(s, "只看净化", own="A").sections[0].body
    reverse = brief(s, "只看专业电商", own="A")
    assert "专业电商" in reverse.manager_report and "平台电商" not in reverse.manager_report
    direct = brief(s, "A型-1有哪些直接竞品", own="A")
    assert "未查到符合要求的直接竞品" in direct.sections[0].body


def test_no_quote_as_transaction_and_no_unpublished_claims(release):
    s = bundle(release, pairs=("AX",))
    edge = s.choices.edges["A", "X"]
    d = edge.rationale
    change = dict(reason="省下335元", limits=("须核实价差", "开启功能后适用"),
                  decision=d.decision.model_copy(update={"gain": "更低价格"}))
    s.choices.edges["A", "X"] = edge.model_copy(update={"rationale": d.model_copy(update=change)})
    result = brief(s, "谁是备选？", competitor="X")
    assert "335" not in result.manager_report and "开启功能后适用" in result.manager_report
    assert "缺原榜" in result.manager_report and "核对同等购买条件" in result.manager_report
    assert not any("更低价格" in a.answer for a in result.follow_ups)
    with pytest.raises(RoutingError):
        build(explain_impact(s, ImpactRequest(competitor="unknown")), "查竞品")


def test_authorization_and_sparse_choices(release):
    s = bundle(release, pairs=("XA",), members="AX", visible=False)
    data = brief(s, "查竞品", competitor="X")
    assert "覆盖1款" in data.manager_report
    assert "具体取舍需另核" in data.manager_report
    assert "窄柜" not in data.model_dump_json()
    assert "未查到不能排除竞争" in brief(s, "还有谁", competitor="X", own_skus=["B"]).manager_report
    assert "未查到符合要求的" in brief(s, "仅平台电商", own="A").manager_report


def test_rank_only_keeps_top_n_ties_and_missing_choice_graph():
    s = sample()
    pair = s.rankings.pairs["B", "X"]
    s.rankings.pairs["B", "X"] = pair.model_copy(update={"tied": 2})
    result = brief(s, "查排名", competitor="X", view="rankings")
    assert "并列第2" in result.sections[0].body
    assert "缺少本款选购关系" in result.manager_report
    smaller = brief(s, "竞品排名", competitor="X", view="rankings", top_n=1)
    assert "并列第2" not in smaller.manager_report
    assert "前1名及并列" in smaller.manager_report
    assert "第1" in brief(s, "排名", own="A", view="rankings").manager_report


def test_same_type_mixed_relations_preserve_other_models_and_scoped_absence(release):
    s = bundle(release)
    for key in [("B", "X"), ("X", "B")]:
        edge = s.choices.edges[key]
        detail = edge.rationale.model_copy(update={"channel": "测试渠道"})
        s.choices.edges[key] = edge.model_copy(update={"rationale": detail})
    result = brief(s, "查全部", competitor="X")
    assert "其他选购关联" in result.manager_report
    assert "B型-1" in result.sections[0].label and "A型-1" in result.options[0].label
    missing = brief(s, "原榜呢", competitor="X")
    assert "未见上榜记录" in missing.sections[0].body
