from unittest import TestCase
from .comparison_source import candidates, observations


class MarketSourceTest(TestCase):
    def test_snapshot_keeps_unpriced_and_rejects_mismatch(self):
        data = dict(graph=dict(scope=dict(category_code="TV"), tracking=dict(weeks=["26W01"])),
                    capacity="size", attributes={}, scope={})
        attrs = dict(model_code="TV00000001", brand_name="A", model_name="F6", size="50")
        source = dict(id=3, model_name="F6", brand="A", slot1_title="高清屏")
        rows = [(attrs, source, [])]
        sku, identity, _, text, price, ref = next(candidates(data, rows, {"A"}))
        self.assertEqual((sku, text, ref), ("TV00000001", {"E1.1": "高清屏"}, 3))
        self.assertTrue(identity["own"])
        self.assertFalse(identity["in_pool"])
        self.assertIsNone(price["mean"])
        self.assertFalse(list(candidates(data, rows * 2, set())))
        self.assertFalse(list(candidates(data, [(attrs, dict(source, brand="B"), [])], set())))
        matched = next(candidates(data, [(dict(attrs, sub_brand_name="B"), dict(source, brand="B"), [])], {"B"}))
        self.assertEqual((matched[1]["brand"], matched[1]["own"]), ("B", True))
        self.assertFalse(list(candidates(data, [(attrs, None, [])], set())))
        self.assertTrue(list(candidates(data, [(attrs, None, [(2026, 1, "x", "1", "4")])], set())))

    def test_weighted_weekly_price_does_not_impute_missing_observations(self):
        weeks = ["26W0"+str(i) for i in range(1, 6)]
        rows = [(2026, 1, "x", "3", "50"), (2026, 2, "x", "1", "100"),
                (2026, 3, "y", "4", "900"), (2026, 4, "z", None, "20")]
        weekly, prices = observations("TV", "key", rows, weeks)
        self.assertEqual((len(weekly), len(prices["cells"]), prices["mean"]), (3, 2, 200))
        with self.assertRaises(ValueError):
            observations("TV", "key", rows, weeks[1:])
