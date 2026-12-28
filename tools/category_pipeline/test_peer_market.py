from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

from peer_board import Review, verify
from peer_market import _better_budget, _extended, _issue, _match, _qualify, _shape, review_market
from test_peer_board import fixture


def record(key, price=None, size=65):
    return (key, dict(own=False, in_pool=False, evidence="proof"),
            dict(brand_name=key, model_name=key, size=size),
            {"E1.1": "智能电视"}, dict(mean=price, cells={}), 17)


class ProductAlternativesTest(TestCase):
    def test_improve_budget_without_changing_purchase(self):
        a = Review(fixture()).products["a"]
        expensive = replace(a, price=a.price * 1.85)
        self.assertTrue(_better_budget(a, expensive, a))
        self.assertFalse(_better_budget(a, expensive, replace(a, scale=a.scale / 2)))
        self.assertFalse(_better_budget(a, expensive, replace(a, price=None)))
        self.assertFalse(_better_budget(a, expensive, replace(a, form="移动")))

    def test_heater_budget_comparison_recognizes_same_storage_task(self):
        a = replace(Review(fixture()).products["a"], category="ELECTRIC_WATER_HEATER",
                    use="储水加热", form="三管加热", scale=80)
        old = replace(a, form="双管加热", price=a.price / 1.83)
        challenger = replace(a, form="双管加热")
        self.assertTrue(_better_budget(a, old, challenger))
        self.assertIn("加热管数不同", _qualify(a, challenger, 1, {}, {})[0])
        self.assertIsNone(_qualify(a, replace(challenger, scale=60), 4/3, {}, {}))
        self.assertFalse(_better_budget(a, old, replace(challenger, use="即热")))

    def test_reselect_without_price_monitoring_and_replay_signed_votes(self):
        data = fixture()
        allowed = set(data["scope"])
        board, _ = Review(data).publish(allowed)
        for j in "bcdef":
            data["graph"]["nodes"][j]["price"] = 300
        old = deepcopy(data)
        records = [record(k, 100) for k in ("x", "y", "z")]
        signed = {"a": dict(peer="e", rank=1)}
        review, evidence, audit = review_market(data, board, allowed, signed, records, {})
        self.assertEqual(old, data)
        self.assertEqual(audit["a"]["after"], ["e", "x", "y"])
        self.assertFalse(evidence["x"]["identity"]["in_pool"])
        self.assertIn("a", board["tracked_by"]["x"])
        self.assertEqual(len(board["main"]["x"]), 3)
        self.assertEqual(set(review.audit(board["main"])), allowed | set(evidence))
        verify(board, data["graph"], allowed | set(evidence))

    def test_unpriced_is_unknown_and_identity_guards(self):
        data = fixture()
        review, _ = _extended(data, [record("x")], {})
        match = _match(review, "a", "x", {"x"})
        self.assertIn("近四周成交均价待核", match.conditions)
        self.assertIsNone(_match(review, "a", "a", set()))
        with self.assertRaises(ValueError):
            _extended(data, [record("a")], {})

    def test_form_and_model_evidence_only_apply_to_compatible_options(self):
        data = fixture()
        proof = dict(model="x", registered=65, brand="x", source="catalog", installation="可选移动支架")
        review, _ = _extended(data, [record("x", 100), record("y", 100)],
                              {"x": proof, "y": proof})
        review.products["a"] = replace(review.products["a"], form="移动")
        self.assertIsNone(_match(review, "a", "y", set()))
        self.assertIn("套装价", _match(review, "a", "x", set()).conditions[0])
        self.assertEqual(review.products["x"].form, "电视")

    def test_same_capacity_does_not_override_installation(self):
        p = replace(Review(fixture()).products["a"], category="WASHER", scale=3, form="滚筒洗烘·壁挂")
        q = _shape(p, "免安装，区别于传统壁挂")
        self.assertIn("安装", _issue(p, q))
        self.assertIsNone(_qualify(p, q, 1, {}, {}))
        self.assertIsNone(_qualify(p, replace(q, form="滚筒洗烘·多筒或组合"), 1, {}, {}))
        self.assertTrue(_qualify(p, replace(p, form="滚筒单洗·壁挂"), 1, {}, {}))
        hood = replace(p, category="RANGE_HOOD", form="超薄低吸")
        self.assertIsNone(_qualify(hood, hood, 1, {"max_pressure": 1000}, {"max_pressure": 300}))
        self.assertTrue(_qualify(hood, hood, 2, {"max_pressure": 1000}, {"max_pressure": 950}))
