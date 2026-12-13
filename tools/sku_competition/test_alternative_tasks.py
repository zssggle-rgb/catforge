import unittest

from tools.sku_competition.alternative_tasks import alternatives
from tools.sku_competition.test_choices import product


class AlternativeTests(unittest.TestCase):
    def pair(self, code, a, b, *, conflict=False):
        prices = {("a", "c"): 100, ("b", "c"): 110}
        market = dict(channels=["c"], price_gap=.32, boundary_gap=.22, minimum_peer_price_ratio=.65)
        return alternatives(code, a, [b], market, [], prices, {k: str(k) for k in prices},
                            {"a"} if conflict else set())

    def item(self, key, text, form="规格", area=()):
        p = product(key, form, text)
        p.cited_slots = {key + ":1": text, key + ":3": "独立的厂家人群说明"}
        p.comparison_range = area
        return p

    def test_cross_market_needs_refrigeration_evidence(self):
        a = self.item("a", "客厅饮品冷藏冰吧", "饮品柜")
        b = self.item("b", "家庭饮料冷藏冷冻转换", "小冷柜")
        row = self.pair("FREEZER", a, b)[0]
        self.assertEqual(row["route"], "冷藏用途方案")
        self.assertIn("饮料冷藏", row["needs"])
        self.assertIn("c", row["prices"])
        self.assertFalse(self.pair("FREEZER", a, self.item("b", "冷冻深冻")))
        self.assertFalse(self.pair("FREEZER", a, self.item("b", "饮料储存")))
        self.assertFalse(self.pair("FREEZER", a, self.item("b", "商用饮品冷藏")))
        self.assertFalse(self.pair("FREEZER", a, a))
        self.assertFalse(self.pair("OTHER", a, b))

    def test_commercial_split_is_explicit_not_a_unit_quote(self):
        a = self.item("a", "商用商铺远距送风", area=(53, 88, "甲"))
        b = self.item("b", "商铺远距送风", area=(32, 48, "乙"))
        row = self.pair("AC", a, b)[0]
        self.assertEqual(row["route"], "商铺双机分区方案")
        self.assertFalse(row["prices"])
        self.assertIn("32–44", row["limits"][0])
        self.assertIn("220.00", row["limits"][1])
        b.comparison_range = (14, 20, "乙")
        self.assertFalse(self.pair("AC", a, b))
        b.comparison_range = ()
        self.assertIn("推荐面积待核", self.pair("AC", a, b)[0]["limits"][0])
        b.row["原始规格"] = "其他机型"
        self.assertFalse(self.pair("AC", a, b))
        self.assertFalse(self.pair("AC", a, self.item("b", "家庭远距送风", area=(50, 55, "乙"))))
        b.comparison_range = (50, 55, "乙")
        self.assertIn("53–55", self.pair("AC", a, b)[0]["limits"][0])

    def test_power_class_in_multi_model_area_reference(self):
        a = self.item("a", "5匹商用立柜空调")
        a.cited_slots["a:5"] = "5匹机型建议适用面积53-88㎡，4匹机型建议适用面积40-64㎡，适合商铺"
        b = self.item("b", "商铺冷暖", area=(32, 48, "乙"))
        self.assertIn("53–88", self.pair("AC", a, b)[0]["limits"][0])
        a.positioning["title"] = "4匹商用空调"
        self.assertIn("40–48", self.pair("AC", a, b)[0]["limits"][0])
        a.positioning["title"] = "商用空调"
        b.row["原始规格"] = "不同机型"
        self.assertFalse(self.pair("AC", a, b))

    def test_missing_area_and_screen_boundary(self):
        a, b = self.item("a", "睡眠静音"), self.item("b", "静音")
        self.assertIn("待核", self.pair("AC", a, b)[0]["limits"][0])
        a = self.item("a", "手机投屏", "27")
        for size, ok in (("32", True), ("43", False), ("27", True), ("未知", False)):
            self.assertEqual(bool(self.pair("TV", a, self.item("b", "无线投屏", size))), ok)

    def test_specialist_kit_and_disputed_size_limits(self):
        a = self.item("a", "壁挂迷你母婴")
        b = self.item("b", "迷你母婴")
        self.assertIn("专洗", self.pair("WASHER", a, b)[0]["route"])
        self.assertFalse(self.pair("WASHER", a, self.item("b", "母婴全家机")))
        self.assertIsNone(self.pair("WASHER", a, b, conflict=True)[0]["peer"]["size"])
        a.declared_set = "套装"
        self.assertFalse(self.pair("WASHER", a, b))
        b.declared_set = "套装"
        row = self.pair("WASHER", a, b)[0]
        self.assertFalse(row["prices"])
        self.assertEqual(row["route"], "洗烘套装方案")

    def test_partitioned_combo_requires_two_explicit_drums_and_drying_on_each_side(self):
        a = self.item("a", "三筒洗烘套装内衣分区")
        a.declared_set = "洗烘套装"
        b = self.item("b", "内衣四筒分区洗护中心独立清洗与烘干", "洗护中心")
        row = self.pair("WASHER", a, b)[0]
        self.assertEqual(row["route"], "分区洗烘方案")
        self.assertFalse(row["prices"])
        self.assertIsNone(row["anchor"]["size"])
        for text in ("内衣三筒分区洗护", "双筒分区烘干机另购", "洗烘一体"):
            self.assertFalse(self.pair("WASHER", a, self.item("b", text)))
