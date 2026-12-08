import json
import sys
import tempfile
import unittest
from pathlib import Path

from continue_plan import configure
from run import Pipeline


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
            save(options.name, {"model": {}, "market": {"limit": 8}, "competition": {}})
            revised = inputs()
            self.assertEqual([name for name in initial if initial[name] != revised[name]], ["battle"])
