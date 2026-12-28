from copy import deepcopy
from dataclasses import replace
from unittest import TestCase

from peer_board import Review
from peer_budget import apply_budget, evaluate
from test_peer_board import fixture


class BudgetTests(TestCase):
    def setUp(self):
        data = fixture()
        self.review = Review(data)
        self.products = self.review.products
        self.allowed = set("abcdef")
        self.change("b", price=200)
        self.main = {k: [] for k in self.products}
        self.main["a"] = [dict(self.review.extra("a", j, None), selection="补位", rank=i)
                          for i, j in enumerate("bcd", 1)]
        self.board = dict(main=self.main)

    def change(self, sku, **kwargs):
        self.products[sku] = replace(self.products[sku], **kwargs)

    def check(self, j="e"):
        return evaluate(self.review, "a", j, ["c", "d"], "b")

    def test_exact_boundary_deterministic_and_inverse(self):
        original = deepcopy(self.board)
        history = apply_budget(self.review, self.board, self.allowed, {})
        self.assertEqual(history["a"]["after"], list("ecd"))
        self.assertEqual(history["a"]["replacements"][0]["before"], 2)
        self.assertEqual(self.board["tracked_by"]["e"], ["a"])
        self.assertEqual(self.board["tracked_by"]["b"], [])
        self.assertEqual(apply_budget(self.review, original, self.allowed, {}), history)
        self.assertEqual(original, self.board)

    def test_keep_decision_and_original_ballots(self):
        for role, decisions in (("原榜", {}), ("反向验证", {}), ("补位", {"a": {"peer": "b"}})):
            self.main["a"][0]["selection"] = role
            self.assertFalse(apply_budget(self.review, self.board, self.allowed, decisions))
            self.assertEqual(self.main["a"][0]["sku"], "b")

    def test_no_unauthorized_peer_even_if_closer(self):
        apply_budget(self.review, self.board, set("abcd"), {})
        risk = self.main["a"][2]
        self.assertEqual(risk["sku"], "b")
        self.assertIn("跨价位参照", str(risk["limits"]))
        self.assertEqual(risk["review_status"], "needs_review")

    def test_unknown_and_duplicate_identity(self):
        original = self.products["e"]
        for fields in (dict(own=True), dict(brands=self.products["a"].brands),
                       dict(price=None), dict(scale=None), dict(price=210), dict(scale=95),
                       dict(brands=self.products["d"].brands, model=self.products["d"].model),
                       dict(uncertain=("规格冲突",))):
            self.products["e"] = replace(original, **fields)
            self.assertIsNone(self.check()[0], fields)
        self.products["e"] = replace(original, uncertain=("缺画像节点",))
        self.assertTrue(self.check()[0])
        self.change("a", price=None)
        self.assertFalse(apply_budget(self.review, self.board, self.allowed, {}))

    def test_smaller_gap_requires_comparable_weeks_and_no_loss(self):
        self.change("b", price=175)
        self.assertTrue(self.check()[0])
        self.change("e", scale=70)
        self.assertIsNone(self.check()[0])
        self.change("e", scale=65)
        self.review.data["prices"]["e"]["cells"] = {("1", "channel"): 100}
        self.assertIsNone(self.check()[0])

    def test_wall_mount_and_dryer(self):
        self.review.code = "WASHER"
        for key in "ab":
            self.change(key, use="小件洗护", form="滚筒洗烘·壁挂", scale=3)
        for form in ("滚筒洗烘·多筒或组合", "滚筒单洗·壁挂", "波轮洗烘·壁挂"):
            self.change("e", use="小件洗护", form=form, scale=3)
            self.assertIsNone(self.check()[0])
        self.change("e", form="滚筒洗烘·壁挂")
        self.assertTrue(self.check()[0])

    def test_dual_wash_and_explicit_chamber(self):
        self.review.code = "WASHER"
        for key in "abc":
            self.change(key, use="微型专洗", form="波轮洗烘", scale=.3)
        self.change("e", use="微型专洗", form="波轮洗烘·多筒或组合", scale=1)
        intro = self.review.data["passages"]
        intro.update(a={"E1.1": "贴身内衣"}, e={"E2.1": "双筒洗烘"})
        self.assertIsNone(self.check()[0])
        intro["e"]["E2.1"] = "双0.5kg筒"
        self.assertEqual(self.check()[0].link["use"], "小件隔离洗烘")
        self.change("e", scale=2)
        self.assertIsNone(self.check()[0])
        self.change("a", form="滚筒洗烘·多筒或组合", scale=1)
        self.change("e", use="小件洗护", form="滚筒洗烘·多筒或组合")
        for key in "ae":
            intro[key] = {"E2.1": "双筒独立分区洗烘"}
        self.assertEqual(self.check()[0].link["use"], "双筒独立分区洗烘")

    def test_commercial_display_needs_freezing(self):
        self.review.code = "FREEZER"
        self.change("a", use="商用冷冻柜")
        self.change("e", use="家用卧式冷冻")
        intro = self.review.data["passages"]
        intro.update(a={"E1.1": "商用深冷"}, e={"E1.1": "商用展示"})
        self.assertIsNone(self.check()[0])
        intro["e"]["E2.1"] = "深冷速冻"
        self.assertEqual(self.check()[0].link["use"], "商用冻储")

    def test_drinks_must_be_supported_and_not_just_under_double(self):
        self.review.code = "FREEZER"
        for key in "ac":
            self.change(key, use="冰吧")
        self.change("b", scale=120, price=230)
        self.change("e", use="酒柜", scale=120)
        intro = self.review.data["passages"]
        intro.update(a={"E1.1": "饮品酒架"}, e={"E1.1": "红酒"})
        self.assertIsNone(self.check()[0])
        intro["e"]["E2.1"] = "饮料冷藏"
        self.assertEqual(self.check()[0].link["use"], "酒饮分储")
        self.change("e", price=199)
        self.assertIsNone(self.check()[0])

    def test_hood_installation_and_suite(self):
        self.review.code = "RANGE_HOOD"
        self.change("a", use="中式", form="中式", scale=16)
        self.change("e", use="近吸", form="近吸", scale=25)
        self.review.facets["a"]["P.max_pressure"] = 330
        self.review.facets["e"]["P.max_pressure"] = 500
        intro = self.review.data["passages"]
        intro.update(a={"E1.1": "710mm窄身"}, e={"E1.1": "烟灶套装710mm小尺寸"})
        self.assertIsNone(self.check()[0])
        intro["e"]["E1.1"] = "710mm小尺寸"
        self.assertIn("710mm", self.check()[0].link["use"])
        intro["e"]["E1.1"] = "600-710mm小尺寸"
        self.assertIsNone(self.check()[0])
        self.change("c", use="中式")
        self.change("e", scale=17)
        self.review.facets["e"]["P.max_pressure"] = 340
        self.assertIn("静压", self.check()[0].link["use"])
