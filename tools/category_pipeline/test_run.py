import json
import sys
import tempfile
import unittest
from pathlib import Path

from continue_plan import configure, rule_options
from project_market import check_snapshot
from run import Pipeline, digest


class PipelineTests(unittest.TestCase):
    def test_resume_reuses_verified_outputs_and_repairs_a_changed_artifact(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / "pipeline.json"
            trigger = root / "ready"
            report = root / "report.json"
            config.write_text(json.dumps({"workspace": ".", "run_id": "trial", "stages": [
                {"name": "extract", "argv": [sys.executable, "-c", "open('source', 'w').write('original')"],
                 "outputs": ["source"]},
                {"name": "publish", "depends_on": ["extract"],
                 "argv": [sys.executable, "-c", "from pathlib import Path; Path('ready').read_text(); "
                                                    "Path('report.json').write_text('{\"status\":\"verified\"}')"],
                 "outputs": ["report.json"], "checks": {"report.json":{"status":"verified"}}},
            ]}))
            plan = Pipeline(config)
            with self.assertRaisesRegex(RuntimeError, "publish"):
                plan.run()
            first = plan.status()["stages"]["extract"]["started_at"]
            trigger.touch()
            self.assertEqual(plan.run()["stages"]["extract"]["started_at"], first)
            report.write_text('{"status":"stale"}')
            self.assertEqual(plan.run()["stages"]["publish"]["status"], "verified")
            self.assertEqual(json.loads(report.read_text()), {"status": "verified"})

    def test_forward_dependency_fails_before_running_commands(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "pipeline.json"
            path.write_text(json.dumps({"workspace":".","run_id":"test","stages":[
                {"name":"first","argv":["true"],"outputs":["out"],"depends_on":["second"]}]}))
            with self.assertRaisesRegex(ValueError, "dependency"):
                Pipeline(path)

    def test_market_changes_do_not_change_claim_or_semantic_stage_inputs(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def save(name, value):
                path = root / name
                path.write_text(json.dumps(value))
                return path

            plan = save("pipeline.json", {"workspace": ".", "stages": []})
            profile = save("profile.json", {"scheduling": {"max_workers": 2}})
            options = save("options.json", {"model": {}, "market": {"limit": 5}, "competition": {}})
            seed = save("seed.json", [])
            target = save("target.json", {"expected_brain_id": "trial"})
            deploy = save("deployment.json", {"coarse": {}})
            parsed = save("parsed.json", dict(facts="facts", packages="packages", edition="first",
                                              target=str(target), expected_target_name="test"))

            def inputs():
                configure(plan, profile, options, seed, deploy, parsed)
                stages = json.loads(plan.read_bytes())["stages"]
                return {s["name"]: {p: Path(p).read_bytes() for p in s["inputs"] if Path(p).is_file()} for s in stages}

            initial = inputs()
            self.assertIn("purchase_fit.py", {Path(p).name for p in initial["competitors"]})
            self.assertFalse(any(Path(p).name == "purchase_fit.py" for p in initial["battle"]))
            save(options.name, {"model": {}, "market": {"limit": 8}, "competition": {}})
            revised = inputs()
            self.assertEqual([name for name in initial if initial[name] != revised[name]], ["battle"])

    def test_inline_market_dict_is_still_consumed_directly(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def save(name, value):
                path = root / name
                path.write_text(json.dumps(value))
                return path

            plan = save("pipeline.json", {"workspace": ".", "stages": []})
            profile = save("profile.json", {"scheduling": {"max_workers": 2}})
            market = {"limit": 5, "base_markets": [{"name": "inline"}]}
            options = save("options.json", {"model": {}, "market": market, "competition": {}})
            seed = save("seed.json", [])
            target = save("target.json", {"expected_brain_id": "trial"})
            deploy = save("deployment.json", {"coarse": {}})
            parsed = save("parsed.json", dict(facts="facts", packages="packages", edition="first",
                                              target=str(target), expected_target_name="test"))
            configure(plan, profile, options, seed, deploy, parsed)
            stages = {s["name"]: s for s in json.loads(plan.read_bytes())["stages"]}
            battle = json.loads((root / "battle-options.json").read_bytes())
        self.assertEqual(battle["market"], market)
        self.assertNotIn("market_source", battle)
        self.assertNotIn("market_sha256", battle)
        self.assertEqual([Path(p).name for p in stages["battle"]["inputs"]],
                         ["project_market.py", "profile.json", "battle-options.json", "demand_review.py"])

    def test_market_reference_path_is_bound_to_a_snapshot_and_reprepared_into_battle_options(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)

            def save(name, value, base=root):
                path = base / name
                path.write_text(json.dumps(value), encoding="utf-8")
                return path

            v2 = save("market-v2.json", {"limit": 5, "base_markets": [{"name": "v2"}]})
            profiles = root / "profiles"
            profiles.mkdir()
            options = save("options.json", {"model": {}, "market": "market-v2.json", "competition": {}})
            bind = profiles / "profile-config.json"
            save("profile-config.json", {"scheduling": {"max_workers": 2}}, profiles)
            seed = save("seed.json", [])
            target = save("target.json", {"expected_brain_id": "trial"})
            deploy = save("deployment.json", {"coarse": {}})
            parsed = save("parsed.json", dict(facts="facts", packages="packages", edition="first",
                                              target=str(target), expected_target_name="test"))

            def prepare():
                plan = save("pipeline.json", {"workspace": ".", "stages": []})
                configure(plan, bind, options, seed, deploy, parsed)
                stages = {s["name"]: s for s in json.loads(plan.read_bytes())["stages"]}
                return stages, json.loads((root / "battle-options.json").read_bytes())

            stages, first = prepare()
            self.assertEqual(first["market"], {"limit": 5, "base_markets": [{"name": "v2"}]})
            self.assertEqual(first["market_source"], str(v2))
            self.assertEqual(first["market_sha256"], digest(v2))
            self.assertIn(str(v2), stages["battle"]["inputs"])
            save("market-v2.json", {"limit": 8, "base_markets": [{"name": "v2"}]})
            _, revised = prepare()
        self.assertEqual(revised["market"]["limit"], 8)
        self.assertNotEqual(revised["market_sha256"], first["market_sha256"])
        self.assertNotEqual(revised["market"], first["market"])

    def test_referenced_competition_keeps_evidence_source_and_requires_reprepare_when_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "rules.json"
            path.write_text(json.dumps({"policy": "generic", "reviewed_evidence_dir": "evidence"}))
            snap = rule_options("competition", path.name, root / "options.json")
            self.assertEqual(snap["competition"]["reviewed_evidence_dir"], str(root / "evidence"))
            check_snapshot(snap, "competition")
            path.write_text("{}")
            with self.assertRaisesRegex(ValueError, "prepare"):
                check_snapshot(snap, "competition")
            with self.assertRaisesRegex(ValueError, "expects"):
                rule_options("market", None, path)
            path.write_text("[]")
            with self.assertRaisesRegex(ValueError, "object"):
                rule_options("market", path.name, path)
