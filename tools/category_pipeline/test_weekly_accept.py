import unittest
from tools.graph_refresh.expert_weekly import window_action
from weekly_accept import compare, project_outcomes, FILES
from run import fingerprint


class Acceptance(unittest.TestCase):
    def test_weekly_action(self):
        a = dict(model_code="A", period_label="26W50", channel="online", units=2)
        b = dict(a, period_label="26W51")
        self.assertFalse(window_action("same_window", [a], [a]))
        self.assertTrue(window_action("check_append", [a], [a, b]))
        for state, rows in (("same_window", [a, b]), ("review_window", [a]), ("check_append", [b]),
                            ("check_append", [dict(a, units=3), b])):
            with self.assertRaises(ValueError):
                window_action(state, [a], rows)

    def test_outcome_direction_and_references(self):
        old = dict(A=dict(B=["signed"], C=["other"]))
        snapshot = dict(outcomes=old, assets=dict(outcomes=dict(files=dict(projection=fingerprint(old)))))
        tracking = dict(main=dict(A=[dict(sku="C"), dict(sku="D")]))
        self.assertEqual(project_outcomes(snapshot, tracking), dict(A=dict(C=["other"])))
        old["A"]["B"].append("changed")
        with self.assertRaises(ValueError):
            project_outcomes(snapshot, tracking)

    def test_comparison_requires_both_checks_and_identical_new_rows(self):
        a = dict(stats=dict(groups=1), checks=dict(ok=True), files={k: k for k in FILES})
        b = dict(a, stats=dict(groups=2))
        ledger = [dict(week="26W51")]
        control = [dict(week="26W50")] + ledger
        compare(a, b, "26W51", ledger, control)
        for change in [dict(checks={}), dict(files=dict(b["files"], roles="x"))]:
            with self.assertRaises(ValueError):
                compare(a, dict(b, **change), "26W51", ledger, control)
        with self.assertRaises(ValueError):
            compare(a, b, "26W51", [dict(week="26W50")], control)
