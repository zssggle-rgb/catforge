"""No network or real product. Exercise the demand contract using synthetic source data."""

import io
import json
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import run_demand
import demand_view
import test_product_definition as fixtures
from analysis import digest
from demand_profile import generate, revise
from demand_review import accept, compare, inspect, reference, review
from product_material import fingerprint, write_new


class DemandTests(unittest.TestCase):
    def setUp(self):
        env = fixtures.ProductTests()
        env.setUp()
        self.addCleanup(env.doCleanups)
        self.src, self.args = env.src, env.args
        self.product, self.approval = env.out, env.check()
        self.response = dict(questions=[
            dict(question="相同负担下能否获得更多甲", audience=[], task="获取更多甲", scene="负担受限时",
                 standards=[dict(concern="甲", compare="同等负担下的甲", ids=["B1"])]),
            dict(question="乙是否方便", task="使用乙", standards=[dict(concern="乙", compare="使用乙的难度", ids=["B2"])])])
        self.out = self.create(self.response)
        self.read = {"E7": ["甲的多少", "乙的便利性"]}
        self.blind = reference(self.src, Mock(return_value=self.read))
        self.keys = dict(R1="Q1.K1", R2="Q2.K1")
        self.ok = dict(Q1="OK", Q2="OK")
        self.fault = dict(self.ok, Q2="FIX 乙的描述使用了特定方式")
        self.local = dict(patch=dict(Q2=dict(question="乙好用吗", task="使用乙",
                          standards=[dict(concern="乙", compare="使用是否方便", refs=["E7.3"])])))

    def create(self, response):
        return generate(self.src, self.product, self.approval, Mock(return_value=response))

    def check(self, obj=None, status=None):
        return review(self.src, obj or self.out, self.blind, Mock(side_effect=[self.keys, status or self.ok, self.ok]))

    def test_product_gate_and_anonymous_context(self):
        ask = Mock(return_value=self.response)
        with self.assertRaises(ValueError):
            generate(self.src, self.product, dict(self.approval, passed=False), ask)
        ask.assert_not_called()
        generate(self.src, self.product, self.approval, ask)
        packet = json.loads(ask.call_args.args[0].split("\n材料\n")[-1])
        self.assertEqual(set(packet), {"outcomes", "audience"})
        self.assertNotIn("product", packet)
        self.assertEqual(self.out["feedback"], "未验证")
        self.assertIsNone(self.out["questions"]["Q2"]["scene"])

    def test_brand_and_technology_are_not_grouping_inputs(self):
        ask = Mock(return_value=self.response)
        generate(self.src, self.product, self.approval, ask)
        self.src.source["identity"]["brand"] = "虚构替代品牌"
        self.product["identity"]["brand"] = "虚构替代品牌"
        self.product["points"]["S1"]["name"] = "另一实现"
        self.product["items"][0]["name"] = "另一实现"
        self.approval["candidate"] = fingerprint(self.product)
        generate(self.src, self.product, self.approval, ask)
        self.assertEqual(*ask.call_args_list)

    def test_different_packing_preserves_comparisons(self):
        first, second = deepcopy(self.response["questions"])
        first["standards"].extend(second["standards"])
        joint = self.create(dict(questions=[first]))
        self.assertEqual(len(inspect(self.src, joint)), 2)
        one = self.check()
        other = review(self.src, joint, self.blind, Mock(side_effect=[
            {"form": dict(R1="Q1.K1", R2="Q1.K2")}, dict(Q1="OK"), dict(Q1="OK")]))
        pairs = [(self.out, one), (joint, other)]
        self.assertEqual(compare(self.src, self.blind, pairs)["R2"], [["Q2.K1"], ["Q1.K2"]])
        with self.assertRaises(ValueError):
            compare(self.src, self.blind, pairs[:1])
        other["candidate"] = "wrong"
        with self.assertRaises(ValueError):
            compare(self.src, self.blind, pairs)

    def test_no_fabrication_no_silent_deletion(self):
        for wrong in (dict(audience=["某个行业的客户"]), dict(standards=[])):
            item = deepcopy(self.response)
            item["questions"][0].update(wrong)
            with self.assertRaises(ValueError):
                self.create(item)
        with self.assertRaises(ValueError):
            self.create(dict(questions=self.response["questions"][:1]))
        with self.assertRaises(ValueError):
            reference(self.src, Mock(return_value={}))

    def test_changed_condition_unverified_feedback_and_misquotation(self):
        for path, value in [
            (["quotes", "E7.2"], ["E7", "异款"]),
            (["feedback"], "购买者证实"),
            (["evidence"], "other"),
            (["questions", "Q1", "strength"], "已证实"),
            (["questions", "Q1", "scene", "refs"], ["E7.3"]),
            (["questions", "Q1", "standards", "Q1.K1", "refs"], ["E8.1"]),
        ]:
            bad = deepcopy(self.out)
            node = bad
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                inspect(self.src, bad)
        with self.assertRaises(ValueError):
            review(self.src, self.out, dict(self.blind, evidence="other"), Mock())

    def test_omission_incomplete_decision_and_hold(self):
        self.keys["R2"] = "MISS"
        self.assertIn("new-R2", self.check()["changes"])
        with self.assertRaises(ValueError):
            review(self.src, self.out, self.blind, Mock(return_value={"R1": "Q1.K1"}))
        blocked = self.check(status=dict(self.fault, Q1="HOLD 条件未确定"))
        with self.assertRaises(ValueError):
            revise(self.src, self.out, blocked, Mock())

    def test_only_authorized_local_repair(self):
        old = fingerprint(self.out)
        dec = self.check(status=self.fault)
        fixed = revise(self.src, self.out, dec, Mock(return_value=self.local))
        verdict = self.check(fixed)
        self.assertIs(accept(self.out, fixed, dec, verdict), fixed)
        self.assertEqual(fingerprint(self.out), old)
        self.assertEqual(fixed["questions"]["Q1"], self.out["questions"]["Q1"])
        with self.assertRaises(ValueError):
            accept(self.out, fixed, dec, dict(verdict, passed=False))
        for response in ({"patch": {"Q1": None}}, {"patch": {"Q2": None}}):
            with self.assertRaises(ValueError):
                revise(self.src, self.out, dec, Mock(return_value=response))
        self.local["patch"]["Q2"]["standards"][0]["refs"] = ["E7.2"]
        with self.assertRaises(ValueError):
            revise(self.src, self.out, dec, Mock(return_value=self.local))

    def test_missing_match_does_not_block_disjoint_repair(self):
        dec = self.check(status=self.fault)
        dec["coverage"]["R1"] = []
        dec["pending"]["R1"] = "原文待对齐"
        fixed = revise(self.src, self.out, dec, Mock(return_value=self.local))
        self.assertEqual(fixed["questions"]["Q1"], self.out["questions"]["Q1"])
        self.assertNotEqual(fixed["questions"]["Q2"], self.out["questions"]["Q2"])
        self.assertIn("R1", dec["pending"])
        dec["changes"]["new-R1"] = self.blind["tests"]["R1"]
        with self.assertRaises(ValueError):
            revise(self.src, self.out, dec, Mock())

    def test_partial_patch_preserves_unanswered_target_and_requires_recheck(self):
        dec = self.check(status=self.fault)
        dec["changes"]["new-R1"] = self.blind["tests"]["R1"]
        dec["coverage"]["R1"] = []
        patch = dict(patch=dict(self.local["patch"], **{"new-R1": None}))
        fixed = revise(self.src, self.out, dec, Mock(return_value=patch), independent=True)
        self.assertEqual(fixed["questions"].keys(), self.out["questions"].keys())
        self.assertNotEqual(fixed["questions"]["Q2"], self.out["questions"]["Q2"])
        with self.assertRaises(ValueError):
            accept(self.out, fixed, dec, dec)

    def test_summary_withholds_uncertain_directions_and_surfaces_extra(self):
        one = (self.out, self.check())
        other = deepcopy(self.out)
        other["questions"]["Q2"]["question"] = "乙是否好用"
        other["questions"]["Q2"]["standards"]["Q2.K2"] = deepcopy(
            other["questions"]["Q2"]["standards"]["Q2.K1"])
        two = (other, self.check(other))
        rows = dict(R1=["能否获得甲", "获得甲", "有限条件", "甲多少", "条件相同时比较甲"],
                    R2=["乙是否好用", "使用乙", "", "乙", "便利程度"])
        ask = Mock(side_effect=[dict(form=rows), dict(form=dict(R1="OK", R2="HOLD 条件缺失"))])
        view = demand_view.build(self.src, self.blind, [one, two], ask)
        self.assertEqual(list(view["directions"]), ["R1"])
        self.assertEqual(view["directions"]["R1"]["refs"], ["E7.2"])
        self.assertIn("R2", view["pending"])
        self.assertEqual(view["supplemental"][1], ["Q2.K2"])
        ask = Mock(side_effect=[rows, dict(R1="OK", R2="HOLD")])
        result = demand_view.build(self.src, self.blind, [one, two], ask)
        self.assertEqual(list(result["directions"]), ["R1"])
        self.assertIn("R2", result["pending"])
        with self.assertRaises(ValueError):
            demand_view.build(self.src, self.blind, [one, two], Mock(return_value={"R1": []}))

    def test_view_cli_binds_both_candidates_and_checks(self):
        a = self.args
        output = a.run / "view.json"
        argv = ["demand_view.py", str(a.run), "--engine", "mock", "--output", str(output)]
        for key in ("sku", "model", "brand", "category", "brain", "source", "dictionary", "manifest",
                    "evidence", "evidence_sha"):
            argv.extend(["--" + key.replace("_", "-"), str(getattr(a, key))])
        ref = a.run / "ref.json"
        argv.extend(["--blind", str(ref), "--blind-sha", write_new(ref, self.blind)])
        for n in range(2):
            d = deepcopy(self.out)
            d["questions"]["Q1"]["question"] += "？" * n
            p, v = a.run / f"d{n}", a.run / f"v{n}"
            argv.extend(["--pair", str(p), write_new(p, d), str(v), write_new(v, self.check(d))])
        rows = dict(R1=["如何获得甲", "获得甲", "", "甲", "甲多少"], R2=["乙是否方便", "使用乙", "", "乙", "乙便利性"])
        fake = Mock(side_effect=[rows, dict(R1="OK", R2="OK")], log=[])
        with patch.object(sys, "argv", argv), patch("sys.stdout", new_callable=io.StringIO), \
                patch("demand_view.Calls", return_value=fake):
            demand_view.main()
            with self.assertRaises(ValueError):
                demand_view.main()
        self.assertEqual(len(json.loads(output.read_bytes())["directions"]), 2)

    def test_review_rejects_unreferenced_approval(self):
        changed = deepcopy(self.out)
        changed["questions"]["Q1"]["audience"] = [["未出现的用户", "E7.2"]]
        with self.assertRaises(ValueError):
            inspect(self.src, changed)
        with self.assertRaises(ValueError):
            review(self.src, self.out, self.blind, Mock(return_value=dict(R1="unknown", R2="Q2.K1")))

    def test_cli_order_review_and_bounded_retry(self):
        a = self.args
        common = [str(a.run), "--engine", "mock"]
        for key in ("sku", "model", "brand", "category", "brain", "source", "dictionary", "manifest",
                    "evidence", "evidence_sha"):
            common.extend(["--" + key.replace("_", "-"), str(getattr(a, key))])

        def sealed(field, name):
            p = a.run / name
            return ["--" + field, str(p), "--" + field + "-sha", digest(p.read_bytes())]

        def execute(action, name, args, answers):
            file = a.run / name
            argv = ["run_demand.py", action, *common, "--output", str(file), *args]
            with patch.object(sys, "argv", argv), patch("sys.stdout", new_callable=io.StringIO), \
                    patch("run_demand.Calls", return_value=Mock(log=[], side_effect=answers)):
                run_demand.main()
            return json.loads(file.read_bytes())

        req = dict(run_id="c", action="generate_consumer_demand", program_sha256=run_demand.program_hash(),
                   engine="mock", evidence=a.evidence_sha, sku=a.sku, model=a.model, category_code=a.category,
                   product=write_new(a.run / "prod", self.product), approval=write_new(a.run / "ok", self.approval))
        write_new(a.run / "order", req)
        flags = ["--request", str(a.run / "order")] + sealed("product", "prod") + sealed("approval", "ok")
        self.assertEqual(execute("generate", "c", flags, [self.response]), self.out)
        with self.assertRaises(ValueError):
            execute("generate", "wrong", flags, [])
        self.assertEqual(execute("blind", "b", [], [self.read]), self.blind)
        args = sealed("candidate", "c") + sealed("blind", "b")
        with self.assertRaises(SystemExit):
            execute("review", "check", args, [self.keys, self.fault, self.ok])
        args.extend(sealed("decision", "check"))
        fixed = execute("repair", "fixed.json", args, [self.local, self.keys, self.fault, self.ok,
                                                       self.local, self.keys, self.ok, self.ok])
        self.assertEqual(fixed["questions"]["Q2"]["question"], "乙好用吗")
        self.assertEqual(len(json.loads((a.run / "fixed.recheck").read_text())["prior"]), 1)
