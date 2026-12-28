"""No service, credential or network access."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from . import __main__ as jobs, expert_probe, expert_switch as switch, expert_weekly as weekly
from .engine import digest, write
from .sources import read


class MemberIdentity(unittest.IsolatedAsyncioTestCase):
    async def test_brand_display_case_only(self):
        expected = dict(version="v", weeks=["26W51"], edition="E")
        identity = dict(brand_name="VIDDA", model_name="A1", own=True, in_pool=True)
        product = dict(sku="A", brand="Vidda", model="A1", in_pool=True, own=True, role="own")
        for public in (True, False):
            rows = dict(matches=1, products=[product])
            listed = (dict(data=rows, version="v", scope=dict(last_week="26W51")) if public
                      else dict(rows, categories=[dict(version="v")]))
            result = (dict(version="v", status="ok", subjects=[dict(sku="A")],
                           provenance=dict(evidence=[dict(id="CG", label="E")])) if public
                      else dict(version="v", record=dict(category=dict(expected, sku="A"))))
            await expert_probe.member(AsyncMock(side_effect=[listed, result]), "TV", expected, "A", identity, public)
            for change in [dict(brand_name="VIDDA PRO"), dict(model_name="A2"), dict(own=False), dict(in_pool=False)]:
                with self.assertRaises(ValueError):
                    await expert_probe.member(AsyncMock(return_value=listed), "TV", expected, "A",
                                              dict(identity, **change), public)


class WeeklyExperts(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.site = dict(state=tmp.name, app=tmp.name)

    def test_public_and_feishu_validate_versions_weeks_order_and_evidence(self):
        row = dict(sku="B", own_rank=1)
        ranks = dict(rankings=[row, dict(sku="C", own_rank=None)])
        exp = dict(edition="edition", weeks=["26W51"], ranks=["B"], version="v")
        public = dict(version="v", scope=dict(weeks=["26W51"]), schema_version="1.3", status="partial",
                      data=dict(relations=ranks), provenance=dict(evidence=[dict(id="CG", label="edition")]))
        private = dict(version="v", manager_report="26W51", record=dict(category=dict(
            edition="edition", weeks=["26W51"], relations=ranks)))
        facts = dict(version="v", scope=dict(last_week="26W51"), categories=[dict(weeks=["26W51"])])
        for api, reply in ((True, public), (False, private)):
            expert_probe.verify(exp, api, reply, facts)
            for change in (dict(weeks=["26W50"]), dict(version="old"), dict(ranks=["A"]), dict(edition="missing")):
                with self.assertRaises(ValueError):
                    expert_probe.verify(dict(exp, **change), api, reply, facts)

    def test_unchanged_facts_still_start_weekly_handoff(self):
        info = dict(status="unchanged")
        with patch.object(jobs, "profile_batch", return_value="child"), patch.object(weekly, "launch") as start:
            jobs.finish_week(self.site, "cfg", self.root, info, "policy", {})
            start.assert_called_once_with("cfg", "policy", "child")
        self.assertEqual(info["experts"], "verified")

    def test_failure_restores_only_matching_fact_transaction(self):
        for matches in (True, False):
            info = dict(status="published")
            write(self.root / "last.json", dict(path=str(self.root) if matches else "other"))
            with patch.object(jobs, "profile_batch", side_effect=ValueError), patch.object(
                    switch, "registry", return_value={}), patch(
                    "tools.graph_refresh.release.recover", return_value="reverted") as recover:
                with self.assertRaises(ValueError):
                    jobs.finish_week(self.site, "cfg", self.root, info, "policy", {})
                self.assertEqual(recover.called, matches)

    def test_cutover_and_compensation(self):
        files = [self.root / "a", self.root / "b"]
        files[0].write_text("old")
        for outcome in (False, True):
            d = self.root / str(outcome)
            d.mkdir()
            write(self.root / "checkpoint.json", {})
            guard = dict(bundle=str(self.root / "active"), checkpoint=digest(self.root / "checkpoint.json"))
            new = switch.pin(self.root / "checkpoint.json")
            with patch.object(switch, "units", return_value=files), patch.object(switch, "restart") as restart, \
                    patch.object(switch, "ready"), patch.object(switch, "registry", side_effect=[{}, new]), \
                    patch.object(switch, "both", AsyncMock(return_value=[], side_effect=None if outcome else ValueError)):
                args = self.site, dict(endpoints={}), {}, new, {}, d, guard
                if outcome:
                    switch.activate(*args)
                    self.assertTrue((d / "switched.json").is_file())
                    self.assertIn(new["sha256"], files[1].read_text())
                else:
                    with self.assertRaises(ValueError):
                        switch.activate(*args)
                    self.assertTrue((d / "restored.json").is_file())
                    self.assertFalse(files[1].exists())
                    self.assertEqual(files[0].read_text(), "old")
                    self.assertEqual(restart.call_count, 2)
                self.assertFalse((self.root / "expert-transaction.json").exists())

    def test_stale_or_mixed_readers_block(self):
        with patch.object(switch, "registry", return_value={"path": "newer"}), patch.object(
                switch, "restart") as restart, self.assertRaises(ValueError):
            switch.activate(self.site, {}, {}, {}, {}, self.root, {})
        restart.assert_not_called()

    def test_policy_must_authorize_program(self):
        with patch.object(weekly, "ROOT", self.root), patch.dict("sys.modules", {"weekly_inputs": unittest.mock.Mock()}):
            (self.root / "SOURCE_COMMIT").write_text("v")
            with self.assertRaises(ValueError):
                weekly.execute(self.site, dict(scope="routine_facts", categories={}), self.root, "update")
