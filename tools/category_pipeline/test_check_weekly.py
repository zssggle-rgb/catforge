import unittest
from decimal import Decimal

from check_weekly import audit_channel, pair, price, rate


class WeeklyChecks(unittest.TestCase):
    def test_recompute_instead_of_averaging_prices(self):
        rows = [dict(units="1", revenue="1"), dict(units="3", revenue="15")]
        self.assertEqual(price(rows), Decimal(4))
        self.assertEqual(rate(rows, rows, 0, 2), 100)
        self.assertIsNone(price([dict(units=0)]))
        self.assertTrue(pair("本款未知→+4.00元", None, Decimal(4)))
        self.assertFalse(pair("价差+3.00元→-4.00元", Decimal(3), Decimal(4)))

    def test_missing_cannot_borrow_another_channel(self):
        panel = dict(series={}, totals=[], included=[])
        sections = ["缺可比基线", "", "", "", "暂缓"]
        self.assertFalse(audit_channel(sections, panel, {}, "a"))
        sections[2] = "100元"
        with self.assertRaises(ValueError):
            audit_channel(sections, panel, {}, "a")
