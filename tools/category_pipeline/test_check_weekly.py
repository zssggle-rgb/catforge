import unittest
from decimal import Decimal

from check_weekly import audit_channel, audit_comparison, pair, price, rate, reference_inputs


class WeeklyChecks(unittest.TestCase):
    def test_frozen_comparison_catches_a_missing_handoff(self):
        frozen = {"b": [("体验", "部分重合。对方资料写明「乙」。我品资料写明「甲」。"),
                        ("其他", "暂不认定共同利益。我品资料写明「1」。对方资料写明「2」。")]}
        inputs = reference_inputs({"comparisons": {}}, frozen)
        self.assertEqual(inputs["comparisons"]["b"], [dict(left="甲", right="乙", topic="体验", basis="P")])
        with self.assertRaisesRegex(ValueError, "误报"):
            audit_comparison("优劣待核", dict(sku="a", sources=[]), dict(sku="b", sources=[]), inputs)

    def test_check_the_question_not_the_spelling(self):
        def side(sku, *axes):
            return dict(sku=sku, sources=[dict(kind="claim", evidence_id=x, value=sku+x,
                                               links=[dict(axes=[x])]) for x in axes])
        a, b = side("a", "1"), side("b", "1", "2")
        facts = {"axes": {"1": "选购用途"}}
        audit_comparison("对照线索【选购用途】「a1」「b1」", a, b, facts)
        audit_comparison("分别看「a1」「b1」", a, b, facts)
        for detail in ("分别看「a1」「b2」", "优劣待核", "「a1」「b3」", "双方都讲【选购用途】「a1」「b1」"):
            with self.assertRaises(ValueError):
                audit_comparison(detail, a, b, facts)
        audit_comparison("分别看「a1」「b2」", a, side("b", "2"), facts)
        audit_comparison("优劣待核", a, side("b"), facts)

    def test_review_cannot_be_upgraded_or_reversed(self):
        a = {"sku": "a", "sources": []}
        b = {"sku": "b", "sources": []}
        facts = {"comparisons": {"b": [dict(topic="使用", basis="P", left="甲", right="乙")]}}
        audit_comparison("部分重合【使用】「甲」「乙」", a, b, facts)
        for detail in ("双方都讲【使用】「甲」「乙」", "优劣待核", "部分重合【使用】「乙」「甲」"):
            with self.assertRaises(ValueError):
                audit_comparison(detail, a, b, facts)

    def test_review_veto_and_cross_axis_pair(self):
        def product(sku):
            return dict(sku=sku, sources=[dict(kind="claim", evidence_id=sku,
                                               value=sku, links=[dict(axes=["x"])])])
        row = dict(left=["a"], right=["b"], questions=["用途"], axis=None, match="U")
        facts = {"outcomes": {"b": [row]}, "axes": {"x": "同名"}}
        a, b = product("a"), product("b")
        audit_comparison("优劣待核", a, b, facts)
        with self.assertRaises(ValueError):
            audit_comparison("对照线索【同名】「a」「b」", a, b, facts)
        row["match"] = "D"
        audit_comparison("双方都讲【用途】「a」「b」", a, b, facts)
        audit_comparison("双方都讲同名，本款「a」，对方「b」", a, b, facts)
        with self.assertRaises(ValueError):
            audit_comparison("双方都讲【同名】「a」「b」", a, b, facts)

    def test_recompute_instead_of_averaging_prices(self):
        rows = [dict(units="1", revenue="1"), dict(units="3", revenue="15")]
        self.assertEqual(price(rows), Decimal(4))
        self.assertEqual(rate(rows, rows, 0, 2), 100)
        self.assertIsNone(price([dict(units=0)]))
        self.assertTrue(pair("本款未知→+4.00元", None, Decimal(4)))
        self.assertFalse(pair("价差+3.00元→-4.00元", Decimal(3), Decimal(4)))

    def test_missing_cannot_borrow_another_channel(self):
        panel = dict(series={}, totals=[], included=[])
        sections = ["缺可比基线", "", "", "", "暂缓"]
        self.assertFalse(audit_channel(sections, panel, {}, "a"))
        sections[2] = "100元"
        with self.assertRaises(ValueError):
            audit_channel(sections, panel, {}, "a")
