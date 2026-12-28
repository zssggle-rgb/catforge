"""Factory decision view. All products and their commercial results are synthetic."""
import json

import pytest

from ops import sku_decision as decision
from ops import sku_decision_report as report
from ops.export_sku_html import render
from ops.sku_decision_market import compare_weeks, outside_peak, price_tests, shares


def case():
    evidence = {}
    for n in range(9):
        for i in range(1, 6):
            evidence[f"{n}.{i}"] = [f"事项{n}.{i}", "甲未采用定时开关，乙配备定时开关。", "按时使用更方便。",
                                     ["P0.H1", "P1.H1"]]
    a = dict(price="100", previous_price="95", current="10", previous="12", latest="3",
             weekly_prices=["95", "95", "100", "100"], weekly_units=["6", "6", "7", "3"])
    b = dict(price="90", previous_price="92", current="12", previous="11", latest="2",
             weekly_prices=["92", "92", "90", "90"], weekly_units=["6", "5", "10", "2"])
    t = dict(型号={"P0": "甲 A", "P1": "乙 B"}, 成交完整=["P0", "P1"], 依据=evidence, 品类="OTHER",
             渠道="门店", 周期=["25W01", "25W02", "25W03", "25W04"], 成交={"P0": a, "P1": b},
             binding="binding", 固定样本=[], 补充规格={})
    refs = ["3.1", "4.1", "6.1"]
    return t, dict(binding="binding", focus="P1",
                   leads=[[f"选择{i}", "两款的使用时间有差异。", refs] for i in range(6)],
                   roles=[["P1", "时间管理", "预约有帮助", "随时使用", refs]],
                   groups=[dict(title="操作", rows=[["什么时候用", "随时", "定时", "计划使用", refs]])],
                   extra=["3.2", "3.3", "3.4", "3.5"], high=["随取随用", "不等待", "不适合远程", refs],
                   basic=[["开关", "均支持", "普及", refs]], latent=[["移动", "省力", "展示", refs]],
                   improve=[["关键功能缺失", "预约", "乙能预约", "考虑加装", refs]],
                   absence=[["预约", "3.1", "甲未采用定时开关", "乙配备定时开关"]],
                   weights=[["按时", "准时", "方便", "移动", refs], ["随时", "便捷", "灵活", "预约", refs]],
                   topic=["要等多久", "临时使用时有区别", refs], combo=["组合", "等待很久时无效", refs],
                   watch=[["竞品更便宜", "销量增长", "试价", refs]])


def test_reject_cross_product_unknown_and_duplicate_assertions():
    task, raw = case()
    decision.verify(task, decision.Decision.model_validate(raw))
    for update in [dict(binding="old"), dict(focus="X1"), dict(extra=[]),
                   dict(extra=["3.1", *raw["extra"]]), dict(roles=raw["roles"]*2),
                   dict(absence=[]), dict(absence=[["预约", "3.1", "甲未提到定时", "乙配备定时开关"]]),
                   dict(leads=raw["leads"][:1]*6), dict(topic=["问题", "回答", ["3.2"]]),
                   dict(watch=[["改价", "增长7837台", "向下调整", ["7.1"]]]),
                   dict(high=["操作", "缺报", "检查", ["4.1"]]), dict(high=["移动", "更方便", "限制", ["4.1"]]),
                   dict(topic=["变化", "回答", ["4.99"]])]:
        with pytest.raises(ValueError):
            decision.verify(task, decision.Decision.model_validate({**raw, **update}))


def test_ledger_windows_peak_reversal_and_sales_floor():
    t, _ = case()
    assert "增加2台" == price_tests(t, [], "P1")[0][-1]
    assert "排名反转" in outside_peak(t, "P1", "25W03")
    assert "45.45%" in shares(t)[0][1]
    assert len(compare_weeks(t, "P1")) == 4
    t["成交"]["P1"]["weekly_units"][-1] = None
    assert len(compare_weeks(t, "P1")) == 3
    assert not outside_peak(t, "P1", "25W03")
    t["成交完整"] = ["P0"]
    assert not price_tests(t, [], "")
    assert not shares(t)
    assert price_tests(t, [{"price": "80", "cut": "20"}], "")[0][-1] == "增加3台"


def test_six_chapters_export_and_all_or_nothing_batch(monkeypatch, tmp_path):
    t, a = case()
    monkeypatch.setattr(report, "task", lambda raw: t)
    raw = dict(view="sku_report", version="v", analysis_id="id",
               subjects=[dict(brand="甲", model="A/B", sku="own", role="own")],
               scope=dict(category_code="OTHER", previous=["25W01", "25W02"], current=["25W03", "25W04"]),
               data=dict(sku_report=dict(products=[dict(sku="own")],
                                         business=dict(desk_references={"P0.H1": "r", "P1.H1": "s"}),
                                         price_volume_analysis=dict(peak_week="25W03"))))
    a["extra"].sort()
    t["依据"]["0.1"][1] = "当心<script>"
    html = render(raw, decision=a, category="用品")
    assert "<script>" not in html and "&lt;script&gt;" in html
    assert html.count("<section ") == 7 and html.count('class="lead"') == 7
    assert "随取随用" in html and "关键功能缺失" in html and "P1.H1" not in html
    assert "本期" in html and "事项4.5" in html and "事项3.2" in html
    folder = tmp_path / "inputs"
    responses = tmp_path / "responses"
    folder.mkdir()
    responses.mkdir()
    (folder / "case.json").write_text(json.dumps(raw))
    target = tmp_path / "target"
    with pytest.raises(ValueError):
        decision.generate(folder, target, responses, {}, "stub")
    assert not target.exists()
    (responses / "case.json").write_text(json.dumps(a))
    decision.generate(folder, target, responses, {"OTHER": "用品"}, "stub")
    assert (target / "html" / "甲用品-A／B-竞品分析报告.html").read_text() == html
    assert (target / "analysis" / "case.json").exists()
    assert (target / "receipt.json").exists()
    with pytest.raises(ValueError):
        decision.generate(folder, target, responses, {}, "stub")


def test_prepare_requires_desk_and_exact_version(tmp_path):
    p = tmp_path / "source"
    p.mkdir()
    (p / "brief.json").write_text(json.dumps(dict(view="sku_report", data={"sku_report": {}})))
    with pytest.raises(ValueError, match="逐项业务分析"):
        decision.prepare(p, tmp_path / "target")
    with pytest.raises(ValueError):
        decision.task({"view": "overview"})


def test_same_period_recalculation_uses_unrounded_difference():
    from ops.sku_decision_market import position

    assert position("101.234", "99.006") == "贵2.23元"
    assert position("99.006", "101.234") == "便宜2.23元"
    assert position("0", "0") == "持平"


def test_mixed_observation_preserves_each_models_own_clause():
    from ops.sku_decision_market import outside_rivals

    t, _ = case()
    t["型号"].update(X1="甲 M01", X2="乙 M02")
    t["成交"].update(X1={"price": "81", "current": "8"}, X2={"price": "82", "current": "12"})
    t["依据"]["2.1"] = ["榜外", "甲M01小巧。", "乙M02宽大。", ["X1", "X2"]]
    rows = outside_rivals(t)
    assert [r[2] for r in rows] == ["乙M02宽大。", "甲M01小巧。"]


def test_sales_pressure_switches_for_changed_peers_without_product_rules():
    from ops.sku_decision_market import changes

    t, _ = case()
    t["依据"] = {k: row for k, row in t["依据"].items() if not k.startswith("7.")}
    assert "末周销量排名" in changes(t, "P1")
    s = t["成交"]["P1"]
    s.update(price="120", previous="20")
    s["weekly_units"][-1] = "6"
    assert "双方价格" in changes(t, "P1")
    s["weekly_prices"][-1] = "120"
    assert "高价位" in changes(t, "P1")
    s.update(price="85", current="5", previous="11")
    s["weekly_prices"][-1] = "80"
    s["weekly_units"][-1] = "1"
    assert "低价仍少卖" in changes(t, "P1")
    t["依据"]["7.9"] = ["价格转折", "两款差距缩小", "先比送装费用。", ["P0", "P1"]]
    assert changes(t, "P1").endswith("先比送装费用。")
    s["weekly_prices"][-1] = None
    assert changes(t, "P1") == ""


def test_partial_peer_only_has_a_last_week_price_target():
    t, _ = case()
    t["成交完整"] = ["P0"]
    p = t["成交"]["P1"]
    p.update(price=None, current=None, previous_price=None)
    assert price_tests(t, [], "") == [["末周 · 乙 B", "100.00元 → 90.00元", "3台 → 4台", "增加1台"]]
    t["成交"]["P1"]["weekly_units"][-1] = None
    assert price_tests(t, [], "") == []


def test_price_scenario_qualifies_supplement_and_excludes_unrelated_offers():
    t, _ = case()
    t["型号"]["X1"] = "丁 M"
    t["成交"]["X1"] = {"price": "75", "current": "100"}
    t["依据"]["7.9"] = ["跟价", "比较同等服务", "可试价", ["P0", "X1"]]
    assert price_tests(t, [], "P1")[-1][-1] == "增加4台"
    t["依据"]["7.9"][2] = "用途不同，不跟价"
    assert len(price_tests(t, [], "P1")) == 1
    from ops.sku_decision_market import outside_rivals
    assert not outside_rivals(t)


def test_fixed_cohort_stays_separate_from_selected_peers():
    t, _ = case()
    t["固定样本"] = [dict(label="其他", count=10, previous="120", current="200",
                       own_share_pct=["10.00", "5.00", None])]
    assert "下降5个百分点" in shares(t)[1][1]
    assert "45.45%" in shares(t)[0][1]
    assert not outside_peak(t, "P1", "25W01")
    t["成交"]["P1"]["weekly_units"][-1] = "5"
    assert "销量差距" in outside_peak(t, "P1", "25W03")
