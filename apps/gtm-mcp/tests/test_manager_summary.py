"""Summary rules use the same immutable facts as the structured answers."""

from pathlib import Path
from typing import get_args

import pytest
from pydantic import ValidationError

from catforge_gtm.manager_summary import Rule
from catforge_gtm.products import PairRequest, PerformanceRequest, ProductReport, compare, performance
from test_layer_one import edition
from test_retail import period
from test_suggestions import weekly


def report(snap, **kwargs):
    return performance(snap, PerformanceRequest(own="A", **kwargs))


def pair(snap, **kwargs):
    return compare(snap, PairRequest(own="A", competitor="X", **kwargs))


def selected(result):
    items = result.summary_items
    assert 1 <= len(items) <= 4
    assert result.summary == "\n".join(item.detail for item in items)
    assert len({i.rule for i in items}) == len(items)
    evidence = {e.evidence_id: e.field_path for e in result.provenance.evidence}
    for i in items:
        for ref in i.evidence_refs:
            value = result.model_dump()
            for k in evidence[ref][1:].split("/"):
                value = value[int(k)] if k.isdigit() else value[k]
            assert value is not None
    return {i.rule: i.detail for i in items}


def test_catalog_covers_all_first_layer_questions_once():
    text = (Path(__file__).parents[1] / "summary-rules.md").read_text()
    rows = [line.strip("| ").split(" | ") for line in text.splitlines() if line.startswith("| ")][2:]
    counts = {"": (12, 5, 7, 8, 9, 3), "8": (10, 6, 8, 6, 8, 7)}
    expected = {
        f"{prefix}{group}{index:02}"
        for prefix, sizes in counts.items()
        for group, size in zip("AMCFXU", sizes)
        for index in range(1, size + 1)
    }
    ids = [code for row in rows for code in row[1].split()]
    assert len(ids) == len(set(ids)) == 89 and set(ids) == expected
    assert {row[0] for row in rows if row[3] == "接入"} == set(get_args(Rule))


def test_summary_evidence_and_host_isolation():
    s = weekly()
    first = report(s)
    items = selected(first)
    assert "80.00%" in items["channel"]
    assert "销量构成" in items["unit_price"]
    assert any("一样吗" in x.question for x in first.follow_ups)
    assert not any("几成" in x.question for x in first.follow_ups)
    other = report(s, displayed_summary="本周增长99999台，已夺冠")
    assert first.summary_items == other.summary_items and first.layer1 == other.layer1
    assert "99999" not in other.model_dump_json()
    invalid = first.model_dump(mode="json")
    invalid["summary_items"][0]["evidence_refs"] = ["not-visible"]
    with pytest.raises(ValidationError):
        ProductReport.model_validate(invalid)


def test_fixed_sample_opposite_requires_members_and_nonzero_base():
    s = weekly()
    s.catalog.retail["A"] = (period("A", "26W01", 1, 120), period("A", "26W02", 3, 300))
    s.catalog.retail["X"] = (period("X", "26W01", 12, 900), period("X", "26W02", 1, 90))
    a = selected(report(s))["sample"]
    assert "2 款合计减少 9 台" in a and "我品增加 2 台" in a
    assert "竞品" not in a and "市场份额" not in a
    s.catalog.retail["X"] = s.catalog.retail["X"][:1]
    assert "sample" not in selected(report(s))
    s.catalog.retail["A"] = (period("A", "26W01", 0, 0), period("A", "26W02", 3, 300))
    a = selected(report(s))
    assert "不计算增长率" in a["performance"] and "sample" not in a


def test_equal_contributions_offsets_and_missing_channel():
    s = weekly()
    old = s.catalog.retail["A"][:2]
    s.catalog.retail["A"] = (*old, period("A", "26W02", 12, 1200), period("A", "26W02", 12, 720, "平台"))
    assert "并列" in selected(report(s))["channel"]
    s.catalog.retail["A"] = (*old, period("A", "26W02", 15, 1500), period("A", "26W02", 5, 300, "平台"))
    text = selected(report(s))["channel"]
    assert "相抵" in text and "%" not in text
    assert "channel" not in selected(report(s, channel="平台"))
    s.catalog.retail["A"] = s.catalog.retail["A"][:-1]
    assert not ({"performance", "channel"} & {x.rule for x in report(s).summary_items})
    stale = edition(s, ("26W01", "26W02", "26W03"))
    assert not ({"performance", "sample", "pair_units"} & {x.rule for x in pair(stale).summary_items})


def test_direction_change_and_channel_price_divergence():
    s = weekly()
    report = pair(s)
    items = selected(report)
    assert all("哪个渠道对销量差" not in q.question for q in report.follow_ups)
    assert any("各自多卖或少卖" in q.question for q in report.follow_ups)
    assert any("渠道构成" in q.question for q in report.follow_ups)
    assert "价差收窄 5.00 元" in items["pair_price"]
    assert "价差扩大 10.00 元" in items["pair_price"]
    assert "专业增加 22 台" in items["pair_channel"]
    s.catalog.retail["A"] = (period("A", "26W01", 2, 240), period("A", "26W02", 10, 900))
    s.catalog.retail["X"] = (period("X", "26W01", 3, 300), period("X", "26W02", 7, 700))
    values = selected(pair(s))
    assert "我品反超竞品" in values["pair_units"] and "pair_channel" not in values
    assert "从竞品便宜 20.00 元变为我品便宜 10.00 元" in values["pair_price"]
    s.catalog.retail["X"] = (period("X", "26W01", 3, 300), period("X", "26W02", 10, 1000))
    assert "追平" in selected(pair(s))["pair_units"]
    s.catalog.retail["X"] = (period("X", "26W01", 3, 300), period("X", "26W02", 10, None))
    assert "pair_price" not in selected(pair(s))


def test_user_condition_precedes_sales():
    s = weekly()
    req = [{"name": "宽度", "conditions": [{"metric": "body_width", "unit": "cm", "maximum": 60}]}]
    result = pair(s, scenarios=req)
    assert result.summary_items[0].rule == "conditions"
    assert "机身宽度" in selected(result)["conditions"]


def test_different_reporting_populations_change_the_sample_question():
    s = weekly()
    s.catalog.retail["A"] = (period("A", "26W01", 1, 120), period("A", "26W02", 3, 300))
    s.catalog.retail["X"] = (period("X", "26W01", 12, 900), period("X", "26W02", 1, 90))
    s.catalog.retail["B"] = (period("B", "26W02", 8, 420),)
    result = report(s)
    assert "合计减少 9 台" in selected(result)["sample"]
    assert any("全部实报" in q.question and "相差 8 台" in q.answer for q in result.follow_ups)
    assert all("换成两周都有记录" not in q.question for q in result.follow_ups)


def test_one_common_week_keeps_evidence_and_no_change_or_crossing():
    s = weekly()
    s.catalog.retail["X"] = s.catalog.retail["X"][2:]
    notes = selected(pair(s))
    assert "26W02" in notes["pair_units"] and "变为" not in notes["pair_units"]
    assert not ({"pair_channel", "pair_price"} & notes.keys())


def test_two_week_equal_sales_gap_and_unchanged_prices():
    s = weekly()
    s.catalog.retail["A"] = (period("A", "26W01", 4, 400), period("A", "26W02", 5, 500))
    s.catalog.retail["X"] = (period("X", "26W01", 3, 300), period("X", "26W02", 4, 400))
    notes = selected(pair(s))
    assert "两周均为我品领先 1 台" in notes["pair_units"] and "两款同价" in notes["pair_price"]
    assert "pair_channel" not in notes
