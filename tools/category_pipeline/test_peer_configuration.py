from dataclasses import replace
from unittest import TestCase

from peer_board import Review
from peer_configuration import changes, comparable, difference, explain, measure
from test_peer_board import fixture


class ConfigurationTest(TestCase):
    def setUp(self):
        self.rv = Review(fixture())
        self.rows = list("bcd")

    def test_signed_and_distinct_assignment(self):
        rv = self.rv
        cases = changes(rv, "a", self.rows, "b")
        self.assertEqual(set(cases), {1, 2})
        self.assertEqual({c["selected"] for c in cases.values()}, {"e", "f"})
        self.assertTrue(all(c["near_weeks"] == 4 for c in cases.values()))
        self.assertEqual(difference(rv, "a", "c"), "miniled")
        self.assertIn("Mini LED", explain(rv, "a", "c", None, set()))
        self.assertIn("4周", explain(rv, "a", cases[1]["selected"], cases[1], set()))

    def test_market_challenger_and_missing(self):
        rv = self.rv
        rv.nodes.pop("f")
        rv.data["attributes"]["f"].update(miniled="是")
        rv.products["a"] = replace(rv.products["a"], features={"x", "y"})
        rv.products["f"] = replace(rv.products["f"], features={"x", "y"})
        cases = changes(rv, "a", self.rows, "b", {"f"})
        self.assertEqual({c["basis"] for c in cases.values()}, {"同配置近价", "市场同配置"})
        self.assertIn("缺商详", explain(rv, "a", "f", None, {"f"}))
        rv.data["prices"]["f"]["cells"].clear()
        self.assertEqual(measure(rv, "a", "f").weeks, 0)
        cases = changes(rv, "a", self.rows, "b", {"f"})
        self.assertIn("候选已占用", {c["basis"] for c in cases.values()})
        rv.nodes["e"]["parameters"].pop("P.miniled")
        self.assertFalse(changes(rv, "a", self.rows, None, {"f"}))
        self.assertFalse(comparable(rv, "a", "a", "miniled"))

    def test_cooling_only_explanation_and_unknown_mode(self):
        rv = self.rv
        rv.code = "AC"
        rv.data["attributes"]["a"]["temperature"] = "冷暖"
        self.assertIsNone(difference(rv, "a", "b"))
        rv.data["attributes"]["b"]["temperature"] = "单冷"
        self.assertIn("仅比较夏季制冷", explain(rv, "a", "b", None, set()))
        self.assertFalse(comparable(rv, "a", "b", "temperature"))
