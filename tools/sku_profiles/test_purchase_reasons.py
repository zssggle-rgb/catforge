"""Synthetic evidence only. No network, SKU-specific answers or category fixtures."""

import io
import json
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import run_reasons
import reason_view
import test_profile_links as fixtures
from analysis import digest
from link_review import review as link_review
from product_material import fingerprint, write_new
from profile_links import build
from purchase_reasons import correct, generate
from reason_inputs import Case
from reason_review import accept, inspect, reference, review


class ReasonTests(unittest.TestCase):
    def setUp(self):
        link = self.link = fixtures.LinkTests()
        link.setUp()
        self.addCleanup(link.doCleanups)
        self.case = Case(link.data, link.out)
        self.labels = dict(R1=["保留", ""], R2=["保留", ""])
        self.limits = dict(R1=[], R2=[])
        self.writer = dict(R1=["有限投入下获得更多甲", "受限"], R2=["更易用乙", "一般"])
        self.ok = dict(R1="OK", R2="OK")

    def read(self):
        return reference(self.case, Mock(side_effect=[self.labels, self.limits]))

    def test_two_sided_tradeoff_without_named_audience(self):
        self.link.data.points["S2"]["lead"] = ["E7.3"]
        self.labels["R2"] = ["主推", "E7.3"]
        self.limits["R1"] = ["有限投入", "更多甲"]
        original = self.case.inputs.source.passages()
        original["E7.2"][1] = "有限投入也能获得更多甲"
        with patch.object(type(self.case.inputs.source), "passages", return_value=original):
            ref = self.read()
            out = generate(self.case, Mock(return_value=self.writer))
            self.assertFalse(out["购买理由"]["R1"]["目标客群"])
            v = review(self.case, out, ref, Mock(return_value=self.ok))
            self.assertTrue(v["passed"])
            self.assertEqual(set(v["proof"]), {"R1", "R2"})
            self.assertEqual(set(out["候选价值驱动因素"]), {"R1", "R2"})
            bad = deepcopy(ref)
            bad["limits"]["R1"][0][0] = "假限制"
            with self.assertRaises(ValueError):
                inspect(self.case, out, bad, self.ok)
            self.limits["R1"] = ["未核实", "更多甲"]
            self.assertIn("R1", inspect(self.case, out, self.read(), self.ok)["edits"])
            self.writer["R1"][1] = "一般"
            other = generate(self.case, Mock(return_value=self.writer))
            self.assertEqual(inspect(self.case, other, ref, self.ok)["edits"]["R1"]["reason"]["状态"], "待核")

    def test_direct_evidence_withdrawal_and_unlinked_benefit(self):
        for role in ("?S1", "S2"):
            c = Case(self.link.data, build(self.link.data, dict(R1=[role], R2=["S2"])))
            obj = generate(c, Mock(return_value={"R2": self.writer["R2"]}))
            self.assertEqual(obj["购买理由"]["R1"]["状态"], "缺证")
            self.assertEqual(obj["候选价值驱动因素"], {})
            ref = reference(c, Mock(side_effect=[dict(R2=["保留", ""]), dict(R2=[])]))
            v = inspect(c, obj, ref, dict(R2="OK"))
            self.assertTrue(v["passed"])
            if role == "S2":
                self.assertEqual(v["unlinked"], ["S1"])

    def test_split_merge_and_same_evidence_do_not_multiply_votes(self):
        self.link.data.points["S1"]["lead"] = ["E7.2"]
        self.labels["R1"] = ["主推", "E7.2"]
        baseline = generate(self.case, Mock(return_value=self.writer))
        for fragment in ["获得甲", "甲的另一种实现"]:
            replica = deepcopy(self.case)
            replica.inputs.points["S3"] = dict(replica.inputs.points["S1"], benefit=fragment)
            extra = dict(replica.rows["R1"]["edges"]["S1"], scope=fragment)
            replica.rows["R1"]["edges"]["S3"] = extra
            replica.links["reverse"]["S3"] = {"R1": "直接回应"}
            replica.inputs.view["directions"] = dict(reversed(replica.inputs.directions.items()))
            blind = reference(replica, Mock(side_effect=[self.labels, self.limits]))
            after = generate(replica, Mock(return_value=dict(reversed(self.writer.items()))))
            self.assertTrue(inspect(replica, after, blind, self.ok)["passed"])
            self.assertEqual(list(after["候选价值驱动因素"]), list(baseline["候选价值驱动因素"]))
            self.assertEqual(after["购买理由"]["R1"]["原文依据"], ["E7.2"])
            self.assertEqual(after["购买理由"]["R1"]["直接回应卖点"], ["S1", "S3"])
            with self.assertRaises(ValueError):
                inspect(replica, baseline, blind, self.ok)

    def test_disagreement_stays_visible_and_prior_version_cannot_be_reused(self):
        self.link.data.points["S1"]["lead"] = ["E7.2"]
        raw = generate(self.case, Mock(return_value=self.writer))
        decision = inspect(self.case, raw, self.read(), self.ok)
        fixed = correct(self.case, raw, decision)
        self.assertEqual(fixed["购买理由"]["R1"]["状态"], "待核")
        self.assertFalse(fixed["候选价值驱动因素"])
        self.link.data.points["S1"]["lead"] = []
        with self.assertRaises(ValueError):
            correct(self.case, raw, decision)

    def test_repair_unsupported_upgrade_without_mutating_input(self):
        ref = self.read()
        obj = generate(self.case, Mock(return_value=self.writer))
        original = deepcopy(obj)
        v = inspect(self.case, obj, ref, self.ok)
        fixed = correct(self.case, obj, v)
        self.assertEqual(obj, original)
        self.assertEqual(fixed["购买理由"]["R2"], original["购买理由"]["R2"])
        self.assertFalse(fixed["候选价值驱动因素"])
        second = inspect(self.case, fixed, ref, self.ok)
        self.assertEqual(accept(obj, fixed, v, second), fixed)
        damaged = deepcopy(fixed)
        damaged["购买理由"]["R2"]["购买理由"] = "被替换"
        with self.assertRaises(ValueError):
            accept(obj, damaged, v, dict(second, candidate=fingerprint(damaged)))
        with self.assertRaises(ValueError):
            correct(self.case, obj, dict(v, candidate="other"))
        with self.assertRaises(ValueError):
            inspect(self.case, obj, dict(ref, seal="other"), self.ok)
        with self.assertRaises(ValueError):
            inspect(self.case, dict(obj, 事实口径="顾客已验证"), ref, self.ok)

    def test_semantic_repair_reuses_only_signed_question(self):
        obj = generate(self.case, Mock(return_value=self.writer))
        ref = self.read()
        held = inspect(self.case, obj, ref, dict(self.ok, R1="HOLD"))
        with self.assertRaises(ValueError):
            correct(self.case, obj, held)
        v = inspect(self.case, obj, ref, dict(self.ok, R2="FIX"))
        after = correct(self.case, obj, v)
        self.assertEqual(after["购买理由"]["R2"]["购买理由"], self.case.context("R2")["购买问题"])
        checker = Mock(return_value=dict(R1="OK"))
        self.assertTrue(review(self.case, after, ref, checker)["passed"])
        packet = json.loads(checker.call_args.args[0].split("\n材料\n")[-1])
        self.assertEqual(set(packet["items"]), {"R1"})
        after["购买理由"]["R2"]["购买理由"] += "额外断言"
        with self.assertRaises(ValueError):
            inspect(self.case, after, ref, {"R1": "OK"})

    def test_invalid_forms_and_missing_reason(self):
        for bad in [{}, dict(self.writer, R1=["甲", "其他"]), dict(self.writer, R2=[])]:
            with self.assertRaises(ValueError):
                generate(self.case, Mock(return_value=bad))
        with self.assertRaises(ValueError):
            reference(self.case, Mock(return_value=dict(self.labels, R1=["主推", "E2.8"])))
        raw = generate(self.case, Mock(return_value={"form": self.writer}))
        del raw["购买理由"]["R2"]
        v = inspect(self.case, raw, self.read(), self.ok)
        self.assertIn("R2", v["edits"])
        self.assertEqual(v["edits"]["R2"]["reason"]["购买理由"], self.case.context("R2")["购买问题"])

    def test_stable_comparison_names_and_unresolved_roles(self):
        self.link.data.points["S2"]["lead"] = ["E7.3"]
        self.labels["R2"] = ["主推", "E7.3"]
        self.writer["R1"][1] = "一般"
        first = generate(self.case, Mock(return_value=self.writer))
        self.writer["R2"][0] = "让乙的使用更轻松"
        second = generate(self.case, Mock(return_value=self.writer))
        ref = self.read()
        pairs = [(obj, inspect(self.case, obj, ref, self.ok)) for obj in (first, second)]
        view = reason_view.compare(self.case, ref, pairs)
        self.assertEqual(view["候选价值驱动因素"]["R2"]["名称"], "乙")
        self.assertEqual(len(set(view["购买理由"]["R2"]["各次表述"])), 2)
        self.assertFalse(view["待核"])
        with self.assertRaises(ValueError):
            reason_view.compare(self.case, ref, pairs[:1])
        pairs[0][1]["passed"] = False
        with self.assertRaises(ValueError):
            reason_view.compare(self.case, ref, pairs)

    def test_cli_frozen_inputs_order_repair_and_recheck(self):
        l, f, a = self.link, self.link.f, self.link.f.args

        def seal(name, obj):
            return [name, write_new(a.run / name, obj)]

        def flag(field, name):
            p = a.run / name
            return ["--" + field, str(p), "--" + field + "-sha", digest(p.read_bytes())]

        bundle = dict(product=seal("p", f.product), approval=seal("a", f.approval),
                      view=seal("v", l.data.view), reference=seal("b", f.blind),
                      pairs=[[seal(f"x{i}", x), seal(f"y{i}", y)] for i, (x, y) in enumerate(l.pairs)])
        common = [str(a.run), "--engine", "mock"]
        for key in ("sku", "model", "brand", "category", "brain", "source", "dictionary", "manifest",
                    "evidence", "evidence_sha"):
            common.extend(["--" + key.replace("_", "-"), str(getattr(a, key))])
        order = dict(action="generate_purchase_reasons", run_id="c", sku=a.sku, category_code=a.category,
                     model=a.model, engine="mock", evidence=a.evidence_sha, program_sha256=run_reasons.program_hash())
        for key, obj in [("bundle", bundle), ("links", l.out), ("link_reference", l.ref),
                         ("link_verdict", link_review(l.data, l.out, l.ref))]:
            _, order[key] = seal(key, obj)
            common += flag(key.replace("_", "-"), key)
        seal("order", order)

        def execute(action, name, extra, responses):
            output = a.run / name
            argv = ["run_reasons.py", action, *common, "--output", str(output), *extra]
            with patch.object(sys, "argv", argv), patch("sys.stdout", new_callable=io.StringIO), \
                    patch("run_reasons.Calls", return_value=Mock(log=[], side_effect=responses)):
                run_reasons.main()
            return json.loads(output.read_bytes())

        view = dict(omit=[], shuffle_seed=17)
        _, view_sha = seal("plan", view)
        whole_order = dict(order, action="generate_whole_reasons", run_id="whole", view=view_sha)
        seal("whole-order", whole_order)
        params = ["--request", str(a.run / "whole-order"), *flag("view", "plan")]
        whole = execute("whole", "whole", params, [{"main": [], "other": []}] * 2)
        self.assertFalse(whole["passed"])
        self.assertEqual(whole["test_view"], view)
        with self.assertRaises(ValueError):
            execute("whole", "wrong-target", params, [])
        execute("blind", "r", [], [self.labels, self.limits])
        execute("generate", "c", ["--request", str(a.run / "order")], [self.writer])
        args = flag("reference", "r") + flag("candidate", "c")
        with self.assertRaises(SystemExit):
            execute("review", "decision", args, [self.ok])
        args += flag("decision", "decision")
        fixed = execute("repair", "fixed.json", args, [self.ok])
        self.assertFalse(fixed["候选价值驱动因素"])
        self.assertTrue(json.loads((a.run / "fixed.recheck").read_bytes())["passed"])
        with self.assertRaises(ValueError):
            execute("repair", "fixed.json", args, [])
        seal("other", fixed)
        argv = ["reason_view.py", common[0], *common[3:], *flag("reference", "r"),
                "--output", str(a.run / "view")]
        for name in ("fixed.json", "other"):
            argv.extend(["--pair", str(a.run / name), digest((a.run / name).read_bytes()),
                         str(a.run / "fixed.recheck"), digest((a.run / "fixed.recheck").read_bytes())])
        with patch.object(sys, "argv", argv), patch("sys.stdout", new_callable=io.StringIO):
            reason_view.main()
        self.assertFalse(json.loads((a.run / "view").read_bytes())["候选价值驱动因素"])
