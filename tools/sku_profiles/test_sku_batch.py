"""Offline integration with synthetic evidence. Never call a provider or a live agent."""

import json
from unittest import TestCase
from unittest.mock import Mock, patch

import test_demand
import test_product_definition
from analysis import digest
from product_material import write_new
from sku_acceptance import audit
from sku_batch import ACTION, Batch
from sku_checkpoint import CheckpointError, atomic, program_hash, read
from sku_openclaw import acknowledgement, execute
from replay_evidence import compare_batch


class BatchTests(TestCase):
    def setUp(self):
        p = test_product_definition.ProductTests()
        d = test_demand.DemandTests()
        for f in (p, d):
            f.setUp()
            self.addCleanup(f.doCleanups)
        a = p.args
        self.base = a.run
        self.task = self.base / "request.json"
        self.config = dict(action=ACTION, run_id="sample", engine="mock", program_sha256=program_hash(),
                           input=dict(run=".", **{k: getattr(a, k) for k in
                                      ("brain", "source", "manifest", "dictionary", "category")}),
                           scope=[dict(sku=a.sku, model=a.model, brand=a.brand, evidence_sha256=a.evidence_sha)],
                           scheduling=dict(sku_retries=1), catalogue_sha256=None, reuse_from=None)
        self.demand = d
        self.answers = [p.targets, p.scan, p.draft, p.fields, p.audit, p.judge, d.read,
                        *([d.response, d.keys, d.ok, d.ok] * 2),
                        dict(R1=["能否获得更多甲", "获取甲", "负担受限", "甲", "相同负担下的甲"],
                             R2=["使用乙方便吗", "使用乙", "", "乙", "乙的便利性"]),
                        dict(R1="OK", R2="OK"), dict(S1=["R1"], S2=["R2"]),
                        dict(R1=["S1"], R2=["S2"]), dict(R1=["S1"], R2=["S2"]),
                        dict(main=["甲乙", ["E7"]], other=[]), dict(main=["甲乙", ["E7"]], other=[]),
                        dict(reasons=[["甲乙", "核心", ["E7"]]]), dict(W1=["通过", ["R1", "R2"]]),
                        dict(main=["甲乙", ["W1"]], other=[]), dict(H1=["通过", ["R1", "R2"]])]
        self.create()

    def create(self):
        self.path = self.base / (self.config["run_id"] + ".json")
        self.sha = write_new(self.path, self.config)
        self.batch = Batch(self.path, self.sha)
        atomic(self.task, self.batch.order)

    def run_batch(self, answers):
        with patch("model_api.deepseek", side_effect=answers) as model:
            report = self.batch.execute(self.task)
        self.assertEqual(model.call_count, len(answers))
        return report["results"]

    def inspect(self):
        path = self.batch.out / "report.json"
        with patch("model_api.deepseek", side_effect=AssertionError):
            return audit(self.batch, digest(path.read_bytes()))

    def test_resume_replay_and_tamper(self):
        self.assertEqual(self.run_batch(self.answers)["S"]["state"], "complete")
        self.run_batch([])
        self.assertTrue(self.inspect()["S"]["complete"])
        path = next((self.batch.out / "S/calls").glob("*.json"))
        atomic(path, dict(read(path), reply={}))
        with self.assertRaises(CheckpointError):
            self.inspect()

    def test_read_only_comparison_checks_every_recorded_prompt(self):
        self.run_batch(self.answers)
        report = self.batch.out / "report.json"
        sha = digest(report.read_bytes())
        with patch("model_api.deepseek", side_effect=AssertionError):
            checked = compare_batch(self.path, self.sha, sha)["results"]["S"]
            self.assertEqual(checked["before"], checked["after"])
            self.assertEqual(checked["prior"], checked["current"])
            self.assertEqual(checked["replies"], 5)
            with patch("demand_view.SYNTHESIZE", "changed"), self.assertRaises(CheckpointError):
                compare_batch(self.path, self.sha, sha)
            with self.assertRaises(ValueError):
                compare_batch(self.path, self.sha, "stale")
        self.assertEqual(sha, digest(report.read_bytes()))

    def test_restart_at_interrupted_question_and_reuse_by_fingerprint(self):
        answers = self.answers[:10] + [RuntimeError("simulated interruption")] + self.answers[10:]
        self.run_batch(answers)
        self.assertEqual(self.batch.load("S")[0]["reused"], 10)
        self.config.update(run_id="next", reuse_from="sample")
        self.create()
        self.run_batch([])
        self.inspect()
        self.config.update(run_id="changed", engine="new")
        self.create()
        self.run_batch(self.answers)
        self.inspect()

    def test_local_correction_and_recheck(self):
        d = self.demand
        answers = self.answers[:9] + [d.fault, d.ok, d.local, d.keys] + self.answers[9:]
        self.run_batch(answers)
        self.inspect()
        self.assertIn("d0.recheck0", self.batch.load("S")[0]["steps"]["demand"])

    def test_recover_uncovered_core_only(self):
        self.run_batch(self.answers[:-2] + [dict(main=[], other=[]), {"restore-W1": ["通过", ["R1"]]}])
        self.assertTrue(self.inspect()["S"]["complete"])

    def test_exhausted_approval_does_not_continue(self):
        d = self.demand
        hold = dict(d.ok, Q1="HOLD 无共同证据", Q2="HOLD 仍有分歧")
        result = self.run_batch(self.answers[:7] + [d.response, d.keys, hold, d.ok] * 2)
        self.assertEqual(result["S"]["blocked"], "demand")
        with self.assertRaises(ValueError):
            self.inspect()

    def test_held_question_never_reaches_link_or_driver(self):
        d = self.demand
        hold = dict(d.ok, Q2="HOLD 仍有分歧")
        answers = self.answers[:7] + [d.response, d.keys, hold, d.ok] * 2
        answers += [dict(R1=self.answers[15]["R1"]), dict(R1="OK"), dict(S1=["R1"], S2=[]),
                    dict(R1=["S1"]), dict(R1=["S1"])] + self.answers[20:]
        self.assertEqual(self.run_batch(answers)["S"]["state"], "partial")
        self.assertEqual(self.inspect()["S"]["directions"], 1)
        groups = self.batch.load("S")[1]["groups"]
        self.assertIn("R2", groups["demand"]["pending"])
        self.assertNotIn("R2", groups["links"]["value"]["rows"])
        self.assertNotIn("R2", groups["reasons"]["value"]["drivers"])

    def test_interest_does_not_imply_manufacturer_emphasis(self):
        self.answers[0]["needs"][0][1] = "主"
        self.assertEqual(self.run_batch(self.answers)["S"]["state"], "partial")
        self.inspect()
        product = self.batch.load("S")[1]["groups"]["product"]
        self.assertEqual(product["unconfirmed_rank"], ["R1"])
        self.assertEqual(product["value"]["points"]["S1"]["lead"], [])

    def test_pinned_scope_and_technical_isolation(self):
        atomic(self.task, dict(self.batch.order, count=2))
        with self.assertRaises(ValueError):
            self.run_batch([])
        self.config.update(run_id="isolated")
        self.config["scope"].append(dict(self.config["scope"][0], sku="missing"))
        self.create()
        results = self.run_batch(self.answers)
        self.assertEqual(results["S"]["state"], "complete")
        self.assertEqual(results["missing"]["state"], "failed")
        self.config.update(run_id="duplicate")
        self.config["scope"].append(self.config["scope"][0])
        with self.assertRaises(ValueError):
            self.create()

    def test_receipt_uses_exact_scope_and_file_digest(self):
        report = dict(order=self.batch.order, finished=True, results={"S": dict(state="review")})
        ack = acknowledgement(self.batch, report, "digest")
        self.assertEqual(ack["counts"], {"review": 1})
        self.assertEqual(ack["report_sha256"], "digest")
        self.assertNotIn("outcomes", ack)
        report["results"] = {"other": dict(state="review")}
        with self.assertRaises(ValueError):
            acknowledgement(self.batch, report, "digest")

    def test_order_worker_and_ack(self):
        def agent(args, **kwargs):
            data = json.loads(args[-1].split("\n")[-1])
            name = "order" if "action" in data else "ack"
            atomic(self.base / ("sample-" + name + ".json"), data)
            meta = dict(toolSummary=dict(calls=1, failures=0, tools=["write"]))
            return Mock(stdout=json.dumps(dict(status="ok", result=dict(meta=meta))))

        def worker(args):
            with patch("model_api.deepseek", side_effect=self.answers):
                self.batch.execute(self.base / "sample-order.json")
            return 0

        with patch("subprocess.run", side_effect=agent) as submit, patch("subprocess.call", side_effect=worker) as run:
            for _ in range(2):
                self.assertTrue(execute(self.path, self.sha, self.base / "fake", self.base))
            self.assertEqual((submit.call_count, run.call_count), (2, 1))
        self.inspect()
