import json
import sys
import tempfile
import unittest
from pathlib import Path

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
