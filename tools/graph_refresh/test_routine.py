"""Contract of the single scheduled entry point. No live sources or publication."""
from datetime import date, timedelta
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

from tools.metric_graph.sources import configuration
from . import __main__ as jobs
from . import engine, routine_plan, sources
from .test_refresh import baseline


class Routine(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.site = dict(graph=tmp.name, state=tmp.name, markets={"TV": {}}, channels=["C"], floor=.7)
        engine.write(self.path / "checkpoint.json", {"TV": {"event": "e"}})

    def test_seven_starts_one_weekly_scan(self):
        _, before, _, report = baseline()
        report.update(eligible=4, pending_profiles={}, weekly=0, daily=[], rows=12)
        with patch.object(jobs, "current", return_value=before), \
                patch.object(jobs, "coverage", return_value={}) as coverage, \
                patch.object(jobs, "common", return_value=("26W02", {"TV": "26W02"})), \
                patch.object(jobs, "hold_weeks", return_value={}), \
                patch.object(jobs, "mysql", return_value=["sample"]) as mysql, \
                patch.object(jobs, "prepare_quotes", return_value=dict(report, profiles_checked=False)) as prices, \
                patch.object(jobs, "prepare", return_value=dict(report, weekly=3)) as weekly:
            for day in range(7):
                today = date(2026, 1, 5) + timedelta(days=day)
                path = self.path / str(day)
                path.mkdir()
                jobs.scan(self.site, "routine", path, today)
                self.assertEqual((path / "coverage.json").exists(), day == 5)
                self.assertEqual(mysql.call_args.args[1][-1], (today - timedelta(days=1)).isoformat())
                work = sources.read(path / "actions.json")
                self.assertFalse(work["publishable"])
                self.assertEqual(work["categories"]["TV"]["profile_checks"], {} if day == 5 else None)
            self.assertEqual(mysql.call_count, 7)
            self.assertEqual(prices.call_count, 6)
            coverage.assert_called_once()
            weekly.assert_called_once()
            self.assertEqual(weekly.call_args.args[1], "weekly")
            self.assertEqual(weekly.call_args.args[5:7], ("26W02", ["sample"]))
            self.assertEqual(weekly.call_args.args[7][-1], "2026-01-09")

    def test_missing_checkpoint_blocks_routine(self):
        _, before, _, _ = baseline()
        (self.path / "checkpoint.json").unlink()
        with patch.object(jobs, "current", return_value=before), patch.object(jobs, "mysql") as mysql:
            with self.assertRaises(ValueError):
                jobs.scan(self.site, "routine", self.path, date(2026, 1, 10))
            mysql.assert_not_called()

    def test_profile_batch_binds_post_publication_and_frozen_inputs(self):
        path = self.path / "routine"
        path.mkdir()
        _, _, _, report = baseline()
        report.update(pending_profiles={"A": ["attributes"]}, previous="old", update=True)
        engine.write(path / "reports.json", {"TV": report})
        prior = dict(event="new", input=str(path / "TV"))
        engine.write(self.path / "checkpoint.json", {"TV": prior})
        info = dict(policy="pin", revision="sha", status="published")
        reviewed = dict(report, update=False, previous="new")
        with patch.object(jobs, "prepare", return_value=reviewed) as prepare:
            batch = Path(jobs.profile_batch(self.site, path, info))
            prepare.assert_called_once_with(self.site, "profiles", batch / "TV", prior, "TV",
                                            "26W01", [], [], captured=path / "TV")
            self.assertEqual(sources.read(batch / "result.json")["parent"], str(path))
            self.assertEqual(sources.read(batch / "reports.json")["TV"], reviewed)

    def test_never_sign_a_review_on_failed_or_stale_facts(self):
        path = self.path / "routine"
        path.mkdir()
        with self.assertRaises(ValueError):
            jobs.profile_batch(self.site, path, dict(status="staged"))
        _, _, _, report = baseline()
        engine.write(path / "reports.json", {"TV": dict(report, update=False, previous="old")})
        with self.assertRaises(ValueError):
            jobs.profile_batch(self.site, path, dict(status="unchanged"))
        self.assertFalse((self.path / "routine-profiles" / "result.json").exists())

    def test_daily_scope_reads_only_identity_and_flags(self):
        cfg = configuration("TV")
        row = dict(model_code="A", model_name="m", brand_name="b", own=True, in_pool=None)
        raw = (json.dumps(row) + "\n").encode()
        with patch.object(sources, "pg", return_value=raw) as pg:
            scope = sources.price_scope({}, cfg)
            self.assertEqual(scope["A"], dict(scope=sources.fingerprints([row], [])["A"]["scope"]))
            sql = pg.call_args.args[1]
            self.assertIn("READ ONLY", sql)
            self.assertIn("sku_pool", sql)
            self.assertNotIn("weekly_fact", sql)
            self.assertNotIn("model_point", sql)
            for data in (raw + raw, b""):
                pg.return_value = data
                with self.assertRaises(ValueError):
                    sources.price_scope({}, cfg)

    def test_suggested_work_never_grants_or_publishes(self):
        _, _, _, report = baseline()
        report.update(pending_profiles=dict(A=["manufacturer", "eligibility"], B=["attributes"],
                                            C=["positioning"], D=["new_type"]),
                      daily=[["checker", "2026-01-01"]], weekly=1, changed_weeks=["26W01"])
        result = routine_plan.plan({"TV": report})
        self.assertFalse(result["publishable"])
        self.assertFalse(result["blocked"])
        item = result["categories"]["TV"]
        self.assertEqual(item["facts"], ["checker", "weekly"])
        self.assertEqual(item["weeks"], ["26W01"])
        self.assertIn("reverse", item["expert_check"])
        self.assertEqual(item["profile_checks"]["A"][0], "check_grant_and_existing_profile")
        self.assertEqual(item["profile_checks"]["B"], ["parameters_and_market"])
        self.assertEqual(item["profile_checks"]["C"], ["positioning_and_audience"])
        self.assertEqual(item["profile_checks"]["D"], ["review"])
        report.update(lost=1, weekly=0, changed_weeks=[])
        held = routine_plan.plan({"TV": report})
        self.assertTrue(held["blocked"])
        self.assertEqual(held["categories"]["TV"]["expert_check"], [])
