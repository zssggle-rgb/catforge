import copy
import unittest
from check_operating_judgment import audit_choices, review_window


class TestChoices(unittest.TestCase):
    def setUp(self):
        self.panel = dict(channel="门店", comparable=2, included=["x", "y"],
                          series={k: [dict(units=n)]*8 for k, n in [("x", 1), ("y", 2)]},
                          totals=[dict(units=3)]*8)
        self.inputs = dict(weeks=list(range(8)), panels=[self.panel],
                           products=[dict(sku="x", role="subject"), dict(sku="y", role="sibling")])
        self.choice = dict(channel="门店", market="x", internal=["y"], external=[], references=[],
                           portfolio=dict(roster=["x","y"], members=["x","y"],
                                          recent=dict(early=100, late=100, direction=0, stability="level",
                                                      weekly=[100]*4, sensitive=[], lastStep=0, equivalent=0)))
        self.board = dict(scope=dict(sku="x"), choices=[self.choice],
                          issues=dict(groups=[dict(sku=k, observations=[dict(channel="门店", id=k)]) for k in "xy"]))

    def test_totals_members_and_scope(self):
        audit_choices(self.board, self.inputs, "units")
        for field, bad in (("external", ["y"]), ("channel","异地"), ("internal", [])):
            unsafe = copy.deepcopy(self.board)
            unsafe["choices"][0][field] = bad
            with self.assertRaises(ValueError):
                audit_choices(unsafe, self.inputs, "units")
        self.panel["totals"][0] = dict(units=1)
        with self.assertRaises(ValueError):
            audit_choices(self.board, self.inputs, "units")

    def test_no_fixed_coverage(self):
        self.panel["comparable"] = 1
        self.choice.update(internal=[], references=["y"])
        self.choice["portfolio"].update(members=[], recent=None)
        audit_choices(self.board, self.inputs, "units")

    def test_trigger_requires_two_observed_steps_in_the_same_scope(self):
        own = {"recent": {"weekly": [4, 1, 2, 3]}}
        pair = dict(sku="y", joint={"market": own}, mix={"recent": {"weekly": [4, 3, 2, 1]}})
        panel = dict(channel="门店", products={"x":{"result":{"market":own}}}, pairs=[pair])
        self.board.update(trends={"channels":[panel]}, products={"x":"甲","y":"乙"},
                          evidence={"x":{"sku":"x"}, "y":{"sku":"y"}})
        self.board["scope"]["weeks"] = self.inputs["weeks"]
        def check(ref, metric, move="up"):
            return review_window(self.board, dict(id=ref, metric=metric, direction=move))["state"]
        self.assertIsNone(review_window(self.board, None))
        self.assertEqual(check("x","share"), "met")
        self.assertEqual(check("y","joint"), "met")
        self.assertEqual(check("y","mix","down"), "met")
        self.assertEqual(check("x","portfolio"), "unmet")
        own["recent"]["weekly"][-1] = None
        self.assertEqual(check("x","share"), "unknown")
        for ref, metric in (("x","mix"),("y","portfolio"),("z","share"),("x","untrusted")):
            with self.assertRaises(ValueError):
                check(ref, metric)
