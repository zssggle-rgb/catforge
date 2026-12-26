import unittest
import tempfile
from pathlib import Path
from tools.graph_refresh.expert_weekly import window_action
from weekly_accept import compare, project_outcomes, FILES
from weekly_scope import match_identity, prior_rows, scoped, support_path, visible
from run import digest, fingerprint, write_state


class Acceptance(unittest.TestCase):
    def test_control_checks_all_appended_weeks(self):
        rows = [dict(week=k) for k in ("26W52", "26W53", "27W01")]
        def receipt(n):
            return dict(stats=dict(groups=n), checks={}, files=dict.fromkeys(FILES, "same"))
        compare(receipt(2), receipt(3), ["26W53", "27W01"], rows[1:], rows)
        with self.assertRaises(ValueError):
            compare(receipt(1), receipt(3), ["26W53", "27W01"], rows[2:], rows)

    def test_only_explicit_factory_members_can_be_ungranted(self):
        self.assertEqual(visible({"A", "B"}, {"A"}, ["B"]), {"A"})
        for given, excluded in [({"A"}, []), ({"A", "B"}, ["B"]), ({"C"}, ["B"])]:
            with self.assertRaises(ValueError):
                visible({"A", "B"}, given, excluded)

    def test_only_attribute_reference_may_differ(self):
        a = dict(status="matched", model_name="X", own=False, attribute_evidence=["ref"])
        match_identity({"A": a}, {"A": dict(a, attribute_evidence=["signed"])})
        for field in [dict(own=True), dict(status="unknown"), dict(model_name="Y")]:
            with self.assertRaises(ValueError):
                match_identity({"A": a}, {"A": dict(a, **field)})

    def test_service_scope_and_factory_history_are_separately_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            plan = dict(category_code="TV", checkpoint=dict(path=str(root / "checkpoint.json")),
                        anchor=dict(factory_only=["B"]), categories={"TV": {}})
            roster = {"A": dict(own=True), "B": dict(own=False)}
            metric = root / "metric-weekly.json"
            write_state(metric, dict(roster=[dict(model_code="A")], nodes=[]))
            release = root / "release.json"
            write_state(release, dict(grant=dict(own=["A"], competitors=[]), metric_weekly_sha256=digest(metric)))
            plan["categories"]["TV"]["release"] = dict(path=str(release), sha256=digest(release))
            self.assertEqual(scoped(plan, roster), ({"A"}, []))
            with self.assertRaises(ValueError):
                scoped(plan, dict(roster, A=dict(own=False)))
            rows = [dict(model_code="B")]
            stage = root / "private.json"
            write_state(stage, dict(category_code="TV", scope={}, weeks=["26W51"], weekly=rows))
            pin = digest(stage)
            path = support_path(plan, pin)
            stage.rename(path)
            active = dict(assets=dict(raw_metrics=dict(files=dict(factory_weekly=pin))), scope={},
                          periods=dict(weeks=["26W51"]), coverage=dict(weekly_rows=1))
            self.assertEqual(prior_rows(plan, active, [], roster), rows)
            write_state(path, {})
            with self.assertRaises(ValueError):
                prior_rows(plan, active, [], roster)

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
