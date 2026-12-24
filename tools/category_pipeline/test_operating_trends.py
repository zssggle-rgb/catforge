"""Independent trend checks use synthetic sales, never an external model."""
import unittest
from decimal import Decimal as D

from catforge_gtm.decision_inputs import Sales
from check_operating_trends import audit_trends, measure, signal, trajectory, validate, verify_recent
from replay_trend_history import blocks, restore


class TrendChecks(unittest.TestCase):
    weeks = list("abcdefgh")

    def test_held_level_and_further_growth_are_different(self):
        left, right = "a", "b"
        pairs = {("shop", left, right)}
        facts = {}
        for w, value in zip(self.weeks, [3, 4, 6, 5, 5, 4, 1, 2]):
            for k, n in [(left, value), (right, 10-value)]:
                facts[k, "shop", w] = Sales(units=n, revenue=n)
        [(_, row, result)] = blocks(pairs, self.weeks, facts)
        self.assertEqual(row["weeks"], self.weeks[:4])
        self.assertEqual(result, (True, False))
        facts.pop((left, "shop", "c"))
        self.assertFalse(list(blocks(pairs, self.weeks, facts)))

    def test_denominator_zero_unknown_and_drop_weeks(self):
        base = [D(100)]*4
        self.assertEqual(verify_recent([D(5), D(1), D(4), D(4)], base, self.weeks[4:])["sensitive"], ["f"])
        self.assertEqual(verify_recent([D(0)]*4, base, self.weeks[4:])["stability"], "level")
        base[0] = D(0)
        self.assertEqual(verify_recent([D(0)]*4, base, self.weeks[4:])["stability"], "unknown")
        with self.assertRaises(ValueError):
            validate(0, None)
        with self.assertRaises(ValueError):
            validate(True, 1)
        with self.assertRaises(ValueError):
            validate([{"gap": 1}], [{"gap": D("1.01")}])

    def test_symmetry_and_market_scope(self):
        a = list(map(D, [50]*4+[13, 14, 20, 19]))
        b = list(map(D, [20]*4+[50, 40, 25, 24]))
        total = [D(100)]*8
        combined = [x+y for x, y in zip(a, b)]
        one, two = [measure(x, total, None, self.weeks) for x in (a, b)]
        mix, inverse = [trajectory(x, combined, self.weeks) for x in (a, b)]
        self.assertEqual(mix["phase"], "recovering")
        self.assertEqual(inverse["phase"], "retreating")
        self.assertEqual(signal(one, two, mix), "relative_gain")
        self.assertEqual(signal(two, one, inverse), "relative_pressure")
        self.assertEqual(signal(None, two, mix), "reference")
        self.assertEqual(signal(one, one, mix), "both_up")
        self.assertEqual(signal(two, two, mix), "both_down")
        noisy = measure(a, total, total[:6]+[D(200)]*2, self.weeks)
        self.assertEqual(signal(noisy, two, mix), "scope_conflict")

    def test_restore_checks_original_source_and_members(self):
        m = {"members": {"a": {"segment": "s"}}, "segments": {"s": {"skus": ["a"], "name": "demo"}}}
        sale = Sales(units=1, revenue=2)
        cells = [sale.model_dump(mode="json")]*8
        p = dict(channel="shop", members=1, comparable=1, totals=cells, series={"a": cells}, included=["a"])
        facts = {("a", "shop", w): sale for w in self.weeks}
        data = dict(weekly_edition=dict(weeks=self.weeks), own=dict(identity=dict(sku="a")),
                    decision_inputs=dict(weeks=self.weeks, market="demo", panels=[p]))
        self.assertEqual(restore(data, m, data["weekly_edition"], facts), set())
        self.assertEqual(p["reported"][0]["observed_skus"], 1)
        with self.assertRaises(ValueError):
            restore(data, m, data["weekly_edition"], {})
        data["decision_inputs"]["products"] = []
        with self.assertRaises(ValueError):
            audit_trends({"scope": {}}, data)
