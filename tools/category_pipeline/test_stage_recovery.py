import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from run import Pipeline, digest, write_state
from stage_review import review_competition


class StageRecoveryTests(unittest.TestCase):
    def test_review_repairs_then_rechecks_before_running_a_dependent_stage(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            reviewer = work / "reviewer.py"
            reviewer.write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "stage = sys.argv[sys.argv.index('--stage') + 1]\n"
                "dest = Path(sys.argv[sys.argv.index('--report') + 1])\n"
                "state = json.loads(Path('pipeline-state.json').read_text())\n"
                "passed = Path('package').read_text() == 'correct'\n"
                "dest.write_text(json.dumps(dict(run_id=state['run_id'], stage=stage, "
                "input_signature=state['stages'][stage]['signature'], status='passed' if passed else 'needs_repair')))\n"
            )
            plan = work / "pipeline.json"
            write_state(plan, dict(workspace=".", run_id="test", stages=[
                dict(name="facts", argv=[sys.executable, "-c", "open('facts', 'w').write('fact')"], outputs=["facts"]),
                dict(name="graph", argv=[sys.executable, "-c",
                    "from pathlib import Path; p=Path('package'); p.write_text('correct' if p.exists() else 'faulty')"],
                    outputs=["package"], depends_on=["facts"]),
                dict(name="acceptance", argv=[sys.executable, "-c",
                    "from pathlib import Path; assert Path('package').read_text()=='correct'; Path('total').touch()"],
                    outputs=["total"], depends_on=["graph"]),
            ], stage_review=dict(stages=["graph"], reviewer=[sys.executable, str(reviewer)],
                                 version_files=[str(reviewer)])))
            state = Pipeline(plan).run()
            review = state["reviews"]["graph"]
            self.assertEqual(json.loads(Path(review["initial"]).read_text())["status"], "needs_repair")
            self.assertEqual(json.loads(Path(review["report"]).read_text())["status"], "passed")
            self.assertTrue((work / "total").exists())
            first = state["stages"]["facts"]["started_at"]
            self.assertEqual(Pipeline(plan).run()["stages"]["facts"]["started_at"], first)

    def test_scoped_shortfall_cannot_pass_and_links_to_its_exact_feedback(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            feedback = work / "review.json"
            write_state(feedback, {"input_signature": "signed"})
            write_state(work / "excel-scope.json", {"anchors": ["A"], "candidates": ["B", "C", "D"]})
            replay = work / "replay.json"
            write_state(replay, dict(feedback_sha256=digest(feedback), rankings=[
                dict(folder=folder, brand="Home", skus=["A"], binding="rank-brand-1-bind.json")]))
            write_state(work / "运行摘要.json", dict(selected_anchor_skus=["A"], below_minimum={"A": 1},
                                                candidates=3, statuses={"认定": 1, "待核": 2}))
            with patch("stage_review.table", return_value=[{"本品SKU": "A", "认定": "1"}]), \
                    patch("stage_review.candidate_coverage", return_value={"all_pairs": 3}), \
                    patch("stage_review.verify_prices", return_value={"channel_checks": 6, "conflicts": []}):
                result = review_competition(work, {"signature": "signed"}, replay)
                self.assertEqual(result["status"], "blocked")
                self.assertEqual(result["checks"]["replay"][0]["counts"], {"A": 1})
                write_state(feedback, {"input_signature": "other"})
                with self.assertRaisesRegex(ValueError, "反馈不一致"):
                    review_competition(work, {"signature": "signed"}, replay)
