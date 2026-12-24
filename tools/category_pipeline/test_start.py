import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from run import write_state
from start import start


class StartTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "deployment.json"
        self.target = self.root / "target.json"
        self.order = self.root / "request.json"
        write_state(self.target, dict(name="test",source="default"))
        write_state(self.config, dict(workspace="work",target="target.json",fact_config="facts.json",
                                      run_id="run",research_scope=dict(category_code="W",project_id="P")))
        write_state(self.order,dict(action="build_category_graph",run_id="run",target="test",category_code="W"))

    def test_wrong_order_prevents_provision(self):
        write_state(self.order,dict(action="build_category_graph",target="other"))
        with patch("start.run_json") as ensure, self.assertRaisesRegex(ValueError,"任务"):
            start(self.config,request=self.order)
        ensure.assert_not_called()

    def test_binds_identity_before_pipeline_and_retains_proof(self):
        with patch("start.run_json",side_effect=[
                dict(action="create",brain_id="id"),dict(action="reuse",brain_id="id"),
                dict(brain_id="id",source="default",marker="proof")]) as native, \
                patch("start.load_config",return_value=({"publish":{"target_config_env":"CATFORGE_TEST_ONLY"}},None)), \
                patch.dict("os.environ"), patch("start.prepare") as planner, patch("start.Pipeline") as pipeline:
            start(self.config,until="core",request=self.order)
        bound=self.root/"work/graph-target.json"
        self.assertEqual(json.loads(bound.read_bytes())["expected_brain_id"],"id")
        self.assertEqual(json.loads((self.root/"work/brain-verify.json").read_bytes())["proof"]["marker"],"proof")
        self.assertEqual([c.args[1] for c in native.call_args_list],["ensure","ensure","verify"])
        planner.assert_called_once_with(self.config,pinned_target=bound)
        pipeline.return_value.run.assert_called_once_with("core")

    def test_identity_disagreement_stops_before_business_writes(self):
        with patch("start.run_json",side_effect=[dict(action="create",brain_id="id"),dict(action="reuse",brain_id="other")]), \
                patch("start.prepare") as planner,self.assertRaisesRegex(ValueError,"同一个"):
            start(self.config)
        planner.assert_not_called()
