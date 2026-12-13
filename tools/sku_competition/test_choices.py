from types import SimpleNamespace as Item
import unittest

from tools.sku_competition.choices import shortlist
from tools.sku_competition.matching import product as make_product


def product(sku, form="波轮", title="迷你内衣洗衣机", size=2):
    return Item(sku=sku, declared_set="", offer_conflicts=(), by_code={},
                positioning=dict(title=title, evidence_id="source-" + sku),
                row={"品牌": sku, "型号": sku, "基础市场": form, "原始规格": form, "额定能力原值": size})


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        self.a, self.b = product("a"), product("b", "滚筒")
        self.market = dict(channels=["c"], price_gap=.32, boundary_gap=.22, minimum_peer_price_ratio=.65)
        self.prices = {("a", "c"): 100, ("b", "c"): 110}
        self.args = dict(anchor=self.a, peers=[self.b], groups=[["波轮", "滚筒"]], needs={"专洗": "内衣"},
                         market=self.market, cuts=[], prices=self.prices, refs={k: str(k) for k in self.prices},
                         disputed=set(), excluded=set())

    def check(self, **kw):
        return shortlist(**dict(self.args, **kw))

    def test_scenario_can_span_markets_but_not_use_groups(self):
        self.assertEqual(self.check()[0]["route"], "同场景替代")
        self.assertEqual(self.check(groups=[]), [])
        self.assertEqual(self.check(excluded={"b"}), [])
        self.assertEqual(self.check(prices={})[0]["prices"], {})
        self.b.positioning = {}
        self.assertEqual(self.check(), [])

    def test_budget_and_independent_tasks(self):
        self.b.positioning["title"] = "普通洗衣机"
        self.assertEqual(self.check()[0]["route"], "同预算不同方案")
        self.assertEqual(self.check()[0]["prices"]["c"]["difference"], "+10.00")
        self.assertEqual(self.check(refs={}), [])
        self.prices["b", "c"] = 180
        self.assertEqual(self.check(), [])
        for p in (self.a, self.b):
            p.by_code = {"t": [Item(source=p.sku, quote="原文", text="任务", priority=2, tasks={"t"},
                                    benefit_conflict="", from_claim_review=False)]}
        self.assertEqual(self.check()[0]["route"], "跨预算任务替代")
        self.assertEqual(self.check(prices={})[0]["route"], "缺价任务替代")
        self.a.by_code["t"][0].benefit_conflict = "用途不符"
        self.assertEqual(self.check(), [])

    def test_bundle_and_volume_limits(self):
        item = self.check(disputed={"a"})[0]
        self.assertIn("容量待核", item["route"])
        self.assertIsNone(item["anchor"]["size"])
        self.assertIsNone(item["peer"]["size"])
        self.a.offer_conflicts = ("套装",)
        self.a.declared_set = "甲套装"
        self.assertEqual(self.check(), [])
        self.b.declared_set = "乙套装"
        item = self.check()[0]
        self.assertEqual(item["prices"], {})
        self.assertIsNone(item["peer"]["size"])
        self.assertIn("套装", item["route"])

    def test_primary_bundle_definition_even_when_main_unit_has_drying(self):
        def build(title, pool=True):
            doc = {"产品定义画像": {"产品分组": []}, "购买决策因素画像": {"购买问题": []},
                   "parameters": {"P.drying": {"raw": "有"}},
                   "source_slots": {"E1": dict(slot=1, title=title, evidence_id="unit")}}
            return make_product({"SKU": "kit"}, doc, [], [], [], [], {"category_code": "WASHER"},
                                pool_recheck=pool)
        for title in ("四筒洗烘套装", "洗干套装"):
            kit = build(title)
            self.assertTrue(kit.offer_conflicts)
            self.assertIn("unit", kit.declared_set)
            self.assertFalse(build(title, False).declared_set)
        for title in ("可选配洗烘套装", "非洗烘套装", "洗烘一体机"):
            self.assertFalse(build(title).declared_set)
        self.a.declared_set = "洗烘套装"
        self.assertEqual(self.check(), [])

    def test_product_priority_does_not_require_a_common_task(self):
        self.a.by_code = {"a": [Item(source="src", quote="原文", text="问题", priority=2, tasks=set(),
                                     benefit_conflict="", from_claim_review=False)]}
        edge = self.check()[0]
        self.assertEqual(edge["anchor"]["priorities"][0]["quote"], "原文")
        self.assertEqual(edge["peer"]["priorities"], [])
        self.assertEqual(edge["shared_tasks"], [])

    def test_distinct_routes_before_duplicates(self):
        c = product("c", title="大容量")
        self.prices["c", "c"] = 98
        refs = dict(self.args["refs"])
        refs["c", "c"] = "quote"
        result = self.check(peers=[self.b, product("d"), c], refs=refs, limit=2)
        self.assertEqual({x["route"] for x in result}, {"同预算选购", "同场景替代"})
        self.assertEqual(self.check(peers=[]), [])

    def test_matching_quoted_need_beats_arbitrary_sku_order_without_prices(self):
        third = product("z")
        for p in (self.a, self.b, third):
            p.declared_set = "洗烘套装"
            p.by_code = {"wash": [Item(priority=2, source=p.sku, quote="养宠除毛" if p != self.b else "烘干",
                                       text="同一问题", tasks=set(), benefit_conflict="", from_claim_review=False)]}
        result = self.check(peers=[self.b, third], needs={"宠物": "养宠|除毛"}, limit=1)
        self.assertEqual(result[0]["peer"]["sku"], "z")
        self.assertEqual(result[0]["needs"], ["宠物"])
        self.assertEqual(result[0]["peer"]["priorities"][0]["quote"], "养宠除毛")

    def test_room_must_be_the_same_for_both_products(self):
        self.a.comparison_range, self.b.comparison_range = (53, 88, "A"), ()
        self.a.positioning["title"] = "商用柜机"
        reason = Item(priority=2, source="B", quote="家用39-58m²", text="送风", tasks=set(),
                      benefit_conflict="", from_claim_review=False)
        self.b.by_code = {"air": [reason]}
        self.assertEqual(self.check(room=True), [])
        reason.quote = "商铺39-58m²"
        self.assertIn("53–58", self.check(room=True)[0]["limits"][0])
        for phrase in ("商铺适用", "商铺25~52㎡", "商铺39-58m²或35至46平方米"):
            reason.quote = phrase
            self.assertEqual(self.check(room=True), [])
        self.b.comparison_range = (30, 50, "B")
        self.assertEqual(self.check(room=True), [])

    def test_original_audience_slot_supplies_commercial_area_in_pingmi(self):
        self.a.comparison_range = self.b.comparison_range = ()
        self.a.positioning["title"] = "商用壁挂"
        self.a.cited_slots = {"A": "办公室20-30平米用户"}
        self.b.cited_slots = {"B": "商铺25-35平方米"}
        self.assertIn("25–30", self.check(room=True)[0]["limits"][0])

    def test_retrieve_a_secondary_use_from_the_exact_cited_slot(self):
        p = self.a
        p.positioning["title"] = "分区洗烘机"
        p.cited_slots = {"manufacturer": "内衣袜小筒和独立洗鞋筒", "other": "京东服务"}
        p.by_code = {"wash": [Item(priority=2, source="manufacturer", quote="专筒洗鞋",
                                   text="分洗", tasks=set(), benefit_conflict="", from_claim_review=False)]}
        edge = self.check()[0]
        self.assertIn("专洗", edge["needs"])
        self.assertEqual(edge["anchor"]["priorities"][0]["description"], p.cited_slots["manufacturer"])

    def test_preserve_ranked_peers_without_crowding_out_different_routes(self):
        extra = [product(s) for s in "cdef"]
        result = self.check(peers=[self.b, *extra], ranked={"f": 1, "e": 2, "d": 3, "c": 4}, limit=4)
        self.assertEqual([x["peer"]["sku"] for x in result], ["f", "e", "d", "b"])
        self.assertFalse(self.check(ranked={"b": 1}, excluded={"b"}))

    def test_ranked_same_spec_without_area_is_limited_to_use(self):
        self.a.comparison_range = self.b.comparison_range = ()
        self.b.row.update(self.a.row)
        self.b.row["品牌"] = "乙"
        edge = self.check(ranked={"b": 1}, room=True)[0]
        self.assertIn("推荐面积待核", edge["limits"][0])
        self.a.comparison_range = (50, 60, "A")
        self.b.comparison_range = (70, 80, "B")
        self.assertEqual(self.check(ranked={"b": 1}, room=True), [])
