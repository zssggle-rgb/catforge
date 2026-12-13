from types import SimpleNamespace as Item
import unittest

from tools.sku_competition.choices import shortlist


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

    def test_distinct_routes_before_duplicates(self):
        c = product("c", title="大容量")
        self.prices["c", "c"] = 98
        refs = dict(self.args["refs"])
        refs["c", "c"] = "quote"
        result = self.check(peers=[self.b, product("d"), c], refs=refs, limit=2)
        self.assertEqual({x["route"] for x in result}, {"同预算选购", "同场景替代"})
        self.assertEqual(self.check(peers=[]), [])
