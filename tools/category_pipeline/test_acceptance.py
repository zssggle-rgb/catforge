import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from acceptance import checkpoints, run, same_ids
from acceptance_business import assess
from run import Pipeline, write_state


class AcceptanceTests(unittest.TestCase):
    def test_roster_identity_not_only_counts(self):
        for ids in (["a","a"], ["a","c"], ["a"]):
            with self.assertRaisesRegex(ValueError,"缺少"):
                same_ids(["a","b"],ids,"scope")
        same_ids(["a","b"],["b","a"],"scope")

    def test_model_must_account_for_each_pair_and_both_sources(self):
        packet=dict(id="rank/A",checks={"B":dict(source_groups=[["A1"],["B1"]])},
                    sources=dict(A1="本产品分筒洗",B1="竞品独立双筒"))
        invalid=dict(checks={"B":dict(status="pass",reason="同一用途",refs=["A1"])})
        valid=dict(checks={"B":dict(status="pass",reason="双方均可独立洗",refs=["A1","B1"])})
        with tempfile.TemporaryDirectory() as folder:
            cache=Path(folder)
            model=Mock(side_effect=[invalid,dict(checks={}),valid])
            self.assertEqual(assess(packet,{},cache,model),valid["checks"])
            self.assertEqual(model.call_count,3)
            self.assertEqual(assess(packet,{},cache,Mock(side_effect=AssertionError)),valid["checks"])
            model=Mock(return_value=invalid)
            self.assertEqual(assess(packet,dict(model="new"),cache,model)["B"]["status"],"unknown")

    def test_stale_output_and_new_config_invalidate_success(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); path=root/"plan.json"
            stage=dict(name="input",argv=["true"],inputs=["input"],outputs=["result"])
            (root/"input").write_text("one"); (root/"result").write_text("frozen")
            write_state(path,dict(workspace=".",run_id="x",stages=[stage]))
            plan=Pipeline(path);plan.run()
            self.assertEqual(checkpoints(plan),[])
            (root/"input").write_text("two")
            self.assertEqual(checkpoints(plan)[0]["status"],"invalid")
            (root/"result").write_text("other")
            self.assertIn("摘要",checkpoints(plan)[0]["reason"])

    def test_incomplete_run_writes_report_and_never_calls_reviewer(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); path=root/"plan.json"; options=root/"options.json"
            write_state(options,dict(workers=1,model={"model":"mock"}))
            write_state(path,dict(workspace=".",run_id="x",stages=[dict(name="first",argv=["true"],outputs=["output"])]))
            with patch("acceptance.check_scope",return_value={}), patch("acceptance.review_packets") as reviewer:
                report=run(path,options)
                self.assertEqual(report["status"],"incomplete")
                self.assertEqual(report["checkpoints"][0]["stage"],"first")
                reviewer.assert_not_called()
                self.assertEqual(json.loads((root/"acceptance-report.json").read_bytes()),report)

    def test_downstream_failure_emits_diagnostic_and_preserves_exit_status(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder); path=root/"plan.json"
            write_state(path,dict(workspace=".",run_id="x",failure_report=["touch","diagnosed"],
                    stages=[dict(name="first",argv=["false"],outputs=["unwritten"])]))
            with self.assertRaisesRegex(RuntimeError,"first"):
                Pipeline(path).run()
            self.assertTrue((root/"diagnosed").is_file())
