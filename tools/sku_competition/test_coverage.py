from types import SimpleNamespace as Item
import unittest

from tools.sku_competition.coverage import (CHANGE_FORM, category_alternative, declared_volume,
                                            form_candidate, recheck_size, reconsider, washer_discrepancy)


class TestCoverage(unittest.TestCase):
    def test_washer_quantity_is_only_a_signal_for_review(self):
        slot = dict(slot=1, title="8KG波轮机", evidence_id="a")
        doc = dict(parameters={"P.mass": dict(raw="3.00", evidence_id="p")}, source_slots={"a": slot})
        self.assertEqual(washer_discrepancy(doc, "mass")["raw"], "3.00")
        slot["title"] = "迷你3.5公斤洗衣机"
        self.assertEqual(washer_discrepancy(doc, "mass")["manufacturer_kg"], "3.5")
        for title in ("3千克洗衣机", "10+8kg洗烘套装", "双筒8kg", "烘干机10kg", "10KG洗6KG烘", "不明"):
            slot["title"] = title
            self.assertIsNone(washer_discrepancy(doc, "mass"))
        slot.update(title="10kg", slot=2)
        self.assertIsNone(washer_discrepancy(doc, "mass"))

    def test_recheck_uses_remaining_distinct_peers(self):
        peers = {"b", "c", "d"}
        self.assertIsNone(recheck_size("a", peers, {"e"}, 3))
        self.assertEqual(recheck_size("a", peers, {"d"}, 3), 2)
        self.assertEqual(recheck_size("a", peers | {"e"}, {"b", "c"}, 3), 2)
        self.assertEqual(recheck_size("a", peers, peers, 3), 0)
        self.assertEqual(recheck_size("a", peers, set(), 4), 3)
        self.assertIsNone(recheck_size("a", peers, {"a"}, 3))
        self.assertEqual(recheck_size("a", {"b"}, {"a"}, 3), 0)

    def setUp(self):
        self.a = Item(sku="a", row={"额定能力原值": "90"}, core=["core"], offer_conflicts=())
        self.b = Item(sku="b", row={"额定能力原值": "100"}, offer_conflicts=())
        self.match = Item(left=Item(question="core", priority=2), right=Item(priority=1))
        self.args = dict(anchor=self.a, peer=self.b, scope="同基础市场", matches=[self.match],
                         budgets={"c": (True, 0, "")}, prices={}, category="TEST",
                         market=dict(minimum_peer_price_ratio=.65, price_gap=.25))

    def check(self, **kw):
        return reconsider(**dict(self.args, **kw))

    def test_pool_alternative_separates_price_directions_and_needs_real_quotes(self):
        self.a.row["原始规格"] = self.b.row["原始规格"] = "单门"
        self.match.left.tasks = self.match.right.tasks = {"收纳"}
        proofs = [self.match, Item(left=Item(question="q2", priority=1), right=Item(priority=1))]
        rule = dict(near=.9, saving=.5)

        def check(price=50, config=rule, scope="同基础市场", allowed=False):
            return category_alternative(self.a, self.b, scope, proofs, {"c": (allowed, 0, "")},
                                        {("a", "c"): 100, ("b", "c"): price}, config)

        self.assertIn("低价", check().basis)
        self.assertIsNone(check(49.99))
        self.assertIsNone(check(None))
        self.assertIsNone(check(150))
        self.assertIsNone(check(50, dict(near=1, saving=.5)))
        self.assertIn("升级", check(150, dict(near=.9, upgrade_inverse=.65)).basis)
        self.assertIsNone(check(155, dict(near=.9, upgrade_inverse=.65)))
        self.assertIsNone(check(50, allowed=True))
        self.assertIsNone(check(100, dict(capacity_ratio=1.32), "同市场，覆盖能力待核"))
        self.assertIn("规格", check(100, dict(capacity_ratio=1.32), "同市场，覆盖能力待核", True).basis)
        self.assertIsNone(check(100, dict(capacity_ratio=1.1), "同市场，覆盖能力待核", True))
        self.b.row["原始规格"] = "两门"
        self.assertIsNone(check())
        self.assertIn("规格", check(100, dict(adjacent_screen_ratio=1.15), "相邻规格，适用范围待核", True).basis)
        self.b.row["原始规格"] = "单门"
        self.b.offer_conflicts = ("套装",)
        self.assertIsNone(check())
        self.b.offer_conflicts = ()
        proofs.pop()
        self.assertIsNone(check())

    def test_evidence_and_scope(self):
        self.assertEqual(self.check().channels, ("c",))
        self.assertEqual(self.check(budgets={"c": (None, None, "")}).channels, ())
        self.assertIsNone(self.check(matches=[]))
        self.assertIsNone(self.check(scope="相邻规格，适用范围待核"))
        self.assertIn("屏幕", self.check(scope="相邻规格，适用范围待核", category="TV").basis)
        self.assertIsNone(self.check(scope="同市场，覆盖能力待核"))
        self.b.offer_conflicts = ("套装",)
        self.assertIsNone(self.check())
        self.b.offer_conflicts = ()
        self.match.right.priority = 0
        self.assertIsNone(self.check())
        self.match.right.priority = 1
        for v in ("89.99", 0, None, "未知"):
            self.a.row["额定能力原值"] = v
            self.assertIsNone(self.check())

    def test_upgrade_requires_two_reasons_and_same_channel_and_bounded_price(self):
        self.args.update(prices={("a", "c"): 100, ("b", "c"): 125}, budgets={"c": (False, 1, "高于可比预算")})
        self.assertIsNone(self.check())
        self.args["matches"].append(Item(left=Item(question="other", priority=0), right=Item(priority=2)))
        self.assertIn("加价", self.check().price_note)
        self.assertIsNone(self.check(market={}))
        self.assertIsNone(self.check(prices={("a", "c"): 100, ("b", "d"): 110}))
        self.assertIsNone(self.check(prices={("a", "c"): 100, ("b", "c"): 154}))
        self.assertIsNone(self.check(prices={("a", "c"): 100, ("b", "c"): 55}))
        self.assertIn("低价", self.check(prices={("a", "c"): 100, ("b", "c"): 55}, discount_floor=.5).basis)
        self.assertIsNone(self.check(scope="相邻规格，适用范围待核", category="TV"))

    def test_set_needs_both_definitions_and_comparable_prices(self):
        self.args.update(scope="销售组合与单机事实待核", category="WASHER")
        for p in (self.a, self.b):
            p.offer_conflicts = ("单机",)
            p.row["原始规格"] = "无 · 滚筒"
            p.declared_set = "洗烘套装〔原文〕"
        self.assertIsNone(self.check())
        self.args["matches"].append(Item(left=Item(question="other", priority=0), right=Item(priority=2)))
        self.assertIn("洗烘套装", self.check().condition)
        self.assertIsNone(self.check(budgets={"c": (None, None, "")}))
        self.b.declared_set = ""
        self.assertIsNone(self.check())

    def test_measurement_warning_keeps_each_source_and_raw_value(self):
        doc = dict(parameters={"P.volume":dict(raw="900", evidence_id="p")},
                   source_slots={"s":dict(slot=1, title="156升风冷冰柜", evidence_id="s1"),
                                 "t":dict(slot=8, title="156L分区", evidence_id="s8")})
        conflict = declared_volume(doc, "volume")
        self.assertEqual((conflict["manufacturer_litres"], conflict["raw"]), (156, "900"))
        self.assertEqual(set(conflict["titles"]), {"s1", "s8"})
        doc["source_slots"]["s"]["title"] = "156升冷藏室"
        self.assertIsNone(declared_volume(doc, "volume"))
        self.assertIsNone(declared_volume(doc, "missing"))

    def test_secondary_volume_cannot_mask_a_conflicting_primary_title(self):
        doc = dict(parameters={"P.volume": dict(raw="807", evidence_id="attr")},
                   source_slots={"other": dict(slot=5, title="807L大容量内胆", evidence_id="s5"),
                                 "main": dict(slot=1, title="829升商用冰柜", evidence_id="s1")})
        issue = declared_volume(doc, "volume")
        self.assertEqual((issue["raw"], issue["manufacturer_litres"]), ("807", 829))
        self.assertEqual(issue["primary_sources"], ["s1"])
        self.assertEqual(set(issue["titles"]), {"s1", "s5"})
        doc["parameters"]["P.volume"]["raw"] = "829"
        self.assertIsNone(declared_volume(doc, "volume"))
        del doc["source_slots"]["main"]
        self.assertIsNone(declared_volume(doc, "volume"))

    def test_alternative_forms_still_need_the_same_task(self):
        self.a.row["原始规格"] = "立式冷冻柜"
        self.b.row["原始规格"] = "大冷冻柜"
        self.assertTrue(form_candidate(self.a, self.b, "FREEZER"))
        self.b.row["原始规格"] = "商用冷冻柜"
        self.assertFalse(form_candidate(self.a, self.b, "FREEZER"))
        self.args.update(scope=CHANGE_FORM, category="FREEZER")
        self.assertIsNone(self.check())
        self.match.left.tasks = {"a"}
        self.match.right.tasks = {"b"}
        self.args["matches"].append(Item(left=Item(question="other", priority=0), right=Item(priority=1)))
        self.assertIsNone(self.check())
        self.match.right.tasks = {"a"}
        self.assertIn("共同任务", self.check().basis)
