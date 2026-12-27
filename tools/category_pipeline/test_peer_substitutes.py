from dataclasses import replace
from unittest import TestCase

from peer_substitutes import Product, rank_products
from peer_use import Fit, buying_use


def example(sku):
    return Product(sku, "TV", frozenset({sku}), sku, False, "大屏显示", "电视",
                   65, 3000, frozenset({"UHD"}), "dim/" + sku)


class SubstitutionTest(TestCase):
    def test_missing_fields_and_large_price_gaps_are_not_vetoes(self):
        a = replace(example("a"), price=None, scale=None, uncertain=("声明冲突",))
        rows = [a, example("b"), example("c"), example("d")]
        result = rank_products(rows, {"a", "b"})
        self.assertEqual(len(result["a"]), 3)
        self.assertEqual(result["b"][-1].sku, "a")
        self.assertIsNone(result["a"][0].price_ratio)
        self.assertIn("声明冲突", result["a"][0].conditions)
        rows[0] = replace(a, price=6000)
        picks = rank_products(rows, {"a"})["a"]
        self.assertEqual(picks[0].price_ratio, 2)
        self.assertIn("跨两倍预算", picks[0].conditions)
        self.assertEqual(picks[0].evidence, ("dim/a", "dim/b"))

    def test_identity_group_and_cross_own_exclusions(self):
        a = replace(example("a"), own=True)
        rows = [a, example("b"), replace(example("c"), own=True),
                replace(example("d"), brands=frozenset({"a", "alias"})),
                replace(example("e"), category="AC"), replace(example("f"), use="移动屏"),
                replace(example("g"), model="b", brands=frozenset({"b"}))]
        picks = rank_products(rows, {"a"})["a"]
        self.assertEqual([p.sku for p in picks], ["b"])

    def test_order_stable_and_missing_price_is_not_a_bargain(self):
        rows = [example(key) for key in "abcd"]
        rows.append(replace(example("e"), price=None))
        result = rank_products(rows, {"a"})
        self.assertEqual(result, rank_products(rows[::-1], {"a"}))
        self.assertEqual([p.sku for p in result["a"]], list("bcd"))

    def test_installation_is_preserved_when_available(self):
        rows = [replace(example("a"), form="移动"), example("b"),
                example("c"), example("d"), replace(example("e"), form="移动", scale=50)]
        picks = rank_products(rows, {"a"})["a"]
        self.assertEqual(picks[0].sku, "e")
        self.assertIn("形态或配置不同", picks[1].conditions)

    def test_reject_invalid_inputs(self):
        a = example("a")
        for rows in ([a, a], [], [replace(a, evidence="")], [replace(a, price=-2)],
                     [replace(a, scale=float("nan"))]):
            with self.assertRaises(ValueError):
                rank_products(rows, {"a"})
        with self.assertRaises(ValueError):
            rank_products([a], {"a"}, price_weight=-1)

    def test_washer_conflict_preserves_family(self):
        attrs = {"washing_type": "波轮", "drying": "无"}
        fit = buying_use("WASHER", attrs, 14, "洗烘一体")
        self.assertTrue(fit.flags)
        self.assertEqual(fit.use, buying_use("WASHER", attrs, 12, "").use)
        self.assertNotEqual(fit.use, buying_use("WASHER", attrs, .5, "").use)
        attrs.update(washing_type="滚筒单洗")
        self.assertNotIn("多筒", buying_use("WASHER", attrs, 10, "适合分区洗涤").form)
        self.assertIn("组合", buying_use("WASHER", attrs, 10, "", "ABC12/D23").form)
        self.assertIn("壁挂", buying_use("WASHER", attrs, 3, "壁挂").form)
        self.assertEqual(buying_use("WASHER", {"washing_type": "双缸"}, 8, "").use, "双缸洗衣")

    def test_category_shapes(self):
        self.assertEqual(buying_use("AC", {"if_sus": "挂式"}, 7200, "").use, "壁挂空调")
        self.assertEqual(buying_use("TV", {}, 32, "万向轮").use, "小尺寸移动屏")
        self.assertEqual(buying_use("FREEZER", {"prod_class": "酒柜"}, 120, "").use, "酒柜")
        self.assertEqual(buying_use("FREEZER", {"prod_class": "小冷冻柜"}, 90, "").form, "卧式")
        self.assertEqual(buying_use("FREEZER", {"prod_class": "双温柜"}, 90, "").use, "双温分储")
        self.assertEqual(buying_use("REFRIGERATOR", {"prod_class": "两门"}, 80, ""),
                         Fit("家用冰箱", "两门"))
        self.assertEqual(buying_use("RANGE_HOOD", {"product_style": "中式"}, 16, "").form, "中式")
        self.assertEqual(buying_use("ELECTRIC_WATER_HEATER", {}, 50, "").use, "储水加热")
        with self.assertRaises(ValueError):
            buying_use("x", {}, 30, "")
