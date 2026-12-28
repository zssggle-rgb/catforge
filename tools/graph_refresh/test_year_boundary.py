from datetime import date
import unittest

from tools.metric_graph.measures import windows
from tools.metric_graph.sources import calendar_weeks
from .sources import common


class YearBoundary(unittest.TestCase):
    def test_iso_weeks_and_periods(self):
        self.assertEqual(calendar_weeks("25W52", "26W01"), ["25W52", "26W01"])
        weeks = calendar_weeks("26W01", "27W01")
        self.assertEqual(weeks[-4:], ["26W51", "26W52", "26W53", "27W01"])
        periods = windows(weeks)
        self.assertEqual(periods["ytd"], ["27W01"])
        self.assertEqual(periods["prior_13"] + periods["recent_13"], weeks[-26:])
        self.assertEqual(windows(weeks[:-2]+weeks[-1:]), {"requested": weeks[:-2]+weeks[-1:]})
        for start, end in (("25W53", "26W01"), ("27W01", "26W53")):
            with self.assertRaises(ValueError):
                calendar_weeks(start, end)

    def test_partial_new_year_and_two_channels(self):
        full = {"a": 100, "b": 100}
        rows = {w: full for w in calendar_weeks("26W01", "27W02")}
        def ready(day):
            return common({"A": rows, "B": dict(rows)}, {"A": list(full), "B": list(full)},
                          "26W51", date(2027, 1, day), .7)[0]
        self.assertEqual([ready(d) for d in (2, 9, 16)], ["26W52", "26W53", "27W01"])
        rows["27W01"] = {"a": 100, "b": 5}
        self.assertEqual(ready(16), "26W53")
        del rows["26W53"]
        self.assertEqual(ready(16), "26W52")
