import json
from pathlib import Path
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
from unittest.mock import patch

from claim_catalogue import bound_draft
from repair_stage import replay as repair
from run import Pipeline, digest, write_state
from stage_review import review_competition, run as review_stage
from graph_stage import run_graph_json
from quality_recovery import battlefield_profile_feedback


class StageRecoveryTests(unittest.TestCase):
    def test_battle_failure_returns_only_uncovered_profiles_without_direct_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            write_state(work / "pipeline-state.json", {"run_id": "run", "stages": {"battle": {"status": "failed"}}})
            write_state(work / "battle-coverage-feedback.json", {"skus": ["A", "B"]})
            write_state(work / "excel-scope.json", {"anchors": ["A"], "candidates": ["B"]})
            write_state(work / "profile-config.json", {"output": "profiles"})
            for sku, support in (("A", []), ("B", ["S1"])):
                profile = work / "profiles" / sku
                profile.mkdir(parents=True)
                write_state(profile / "五维分析.json", {"购买决策因素画像": {
                    "购买问题": [{"选择标准": [{"直接回应": support}]}],
                }})
            result = battlefield_profile_feedback(work, "run")
            self.assertEqual(result["origin"], "battlefield_coverage")
            self.assertEqual(result["evidence_sha256"], digest(work / "battle-coverage-feedback.json"))
            self.assertEqual([row["object"] for row in result["business"]["flagged"]], ["sku/A"])
            self.assertIsNone(battlefield_profile_feedback(work, "another-run"))

    def test_graph_readback_retries_the_same_package_after_rate_limit(self):
        busy = CompletedProcess([], 1, b"", b"Team endpoint request failed (HTTPError, status 429); retry after 45s")
        success = CompletedProcess([], 0, b'{"status":"verified"}', b"")
        with patch("graph_stage.subprocess.run", side_effect=[busy, success]) as run, patch("graph_stage.time.sleep") as wait:
            self.assertEqual(run_graph_json("verify.py", "verify", "--package", "existing"), {"status": "verified"})
        self.assertEqual(run.call_args_list[0], run.call_args_list[1])
        wait.assert_called_once_with(45)

    def test_claim_feedback_binds_repair_to_the_rejected_draft(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder)
            detail = work / "details"
            detail.mkdir()
            options = work / "options.json"
            write_state(options, dict(catalogue_policy={"max_detail": 1}, model={}))
            plan = work / "pipeline.json"
            write_state(plan, dict(workspace=".", run_id="test", stages=[
                dict(name="claim-details", argv=[sys.executable, "-V"], outputs=["result"],
                     claim_detail=dict(folder=str(detail), options=str(options)))]))
            log = work / "generation.json"
            checkpoint = dict(signature="pinned", status="failed", generation_feedback=str(log))
            write_state(work / "pipeline-state.json", dict(run_id="test", stages={"claim-details": checkpoint}))
            write_state(log, dict(run_id="test", stage="claim-details", input_signature="pinned"))
            draft = [dict(name=s, definition="更快洗净", boundary="同等负载", phrases=[s])
                     for s in ("速洗", "快洗")]
            with patch.dict("os.environ", {"CATFORGE_GENERATION_FEEDBACK": str(log)}):
                with self.assertRaisesRegex(ValueError, "超过上限"):
                    bound_draft(detail, "initial", draft, 1, None)
                report = work / "review.json"
                write_state(report, review_stage(plan, "claim-details"))
                result = dict(groups=[dict(ids=["1", "2"], name="快洗", definition="缩短洗程", boundary="同等负载")],
                              pending=[])
                receipt = work / "replay.json"
                with patch("claim_catalogue.claim_answer", return_value=lambda *_: result):
                    write_state(receipt, repair(plan, report))
                self.assertEqual(review_stage(plan, "claim-details", receipt)["checks"]["after"], 1)
                self.assertEqual(bound_draft(detail, "initial", draft, 1, None)[0]["phrases"], ["速洗", "快洗"])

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
