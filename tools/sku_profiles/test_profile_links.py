"""Exercise the bridge with synthetic, interchangeable sources and mocked model calls."""

import io
import json
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import demand_view
import run_links
import test_demand as fixtures
from analysis import digest
from link_inputs import Inputs, load_inputs
from link_review import accept, confirmed_subset, reference, review
from product_material import fingerprint, write_new
from profile_links import build, correct, generate


class LinkTests(unittest.TestCase):
    def setUp(self):
        f = self.f = fixtures.DemandTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        other = deepcopy(f.out)
        other["questions"]["Q2"]["question"] += "？"
        self.pairs = [(f.out, f.check()), (other, f.check(other))]
        rows = dict(R1=["能否获得更多甲", "获取甲", "负担受限", "甲", "相同负担下的甲"],
                    R2=["使用乙方便吗", "使用乙", "", "乙", "乙的便利性"])
        view = demand_view.build(f.src, f.blind, self.pairs, Mock(side_effect=[rows, dict(R1="OK", R2="OK")]))
        self.data = Inputs(f.src, f.product, view, [p for p, _ in self.pairs])
        self.forward = dict(R1=["S1"], R2=["S2"])
        self.reverse = dict(S1=["R1"], S2=["R2"])
        self.ref = reference(self.data, Mock(return_value=self.reverse))
        self.out = build(self.data, self.forward)

    def test_readers_separate_and_order_irrelevant(self):
        blind, writer = Mock(return_value=self.reverse), Mock(return_value=dict(form=dict(R2=["S2"], R1=["S1"])))
        reference(self.data, blind)
        self.assertEqual(generate(self.data, writer), self.out)
        for fn, fields in [(blind, {"passages", "goals", "form"}), (writer, {"benefits", "goals", "form"})]:
            self.assertEqual(set(json.loads(fn.call_args.args[0].split("\n材料\n")[-1])), fields)
        for bad in [dict(), ["S1"], dict(R1=["S1", "?S1"], R2=[]), dict(R1=["S44"], R2=[])]:
            with self.assertRaises(ValueError):
                generate(self.data, Mock(return_value=bad))
        self.assertTrue(review(self.data, self.out, self.ref)["passed"])

    def test_shared_question_distinct_standards_and_many_to_many(self):
        d = self.data
        for p in d.runs:
            first, second = p["questions"]["Q1"], p["questions"].pop("Q2")
            first["standards"]["Q1.K2"] = second["standards"]["Q2.K1"]
        d.directions["R2"]["links"] = [["Q1.K2"], ["Q1.K2"]]
        d.points["S1"]["basis"].append("E7.3")
        new = build(d, dict(R2=["S1", "S2"], R1=["S1"]))
        ref = reference(d, Mock(return_value=dict(S1=["R1", "R2"], S2=["R2"])))
        v = review(d, new, ref)
        self.assertEqual(v["coverage"][0]["direct"], {"Q1.K1": [["R1", "S1"]],
                                                     "Q1.K2": [["R2", "S1"], ["R2", "S2"]]})
        v = review(d, build(d, self.forward), ref)
        self.assertIn("R2/S1", v["pending"])

    def test_ambiguous_sentence_even_when_both_nominate(self):
        for p in self.data.points.values():
            p["basis"].append("E7.1")
        for d in self.data.directions.values():
            d["refs"].append("E7.1")
        candidate = build(self.data, dict(self.forward, R2=["S1", "S2"]))
        ref = reference(self.data, Mock(return_value=dict(S1=["R1", "R2"], S2=["R2"])))
        self.assertIn("R2/S1", review(self.data, candidate, ref)["pending"])

    def test_condition_and_supplement_do_not_prove_outcome(self):
        for prefix in ("?", ""):
            ref = reference(self.data, Mock(return_value=dict(S1=[prefix+"R2"], S2=[])))
            obj = build(self.data, dict(R1=[], R2=[prefix+"S1"]))
            result = review(self.data, obj, ref)
            self.assertEqual(result["unanswered"], ["R1", "R2"])
            self.assertEqual(result["unlinked"], ["S2"])
            self.assertIn("review", result["pending"])
            self.assertEqual(obj["rows"]["R1"]["context"], "负担受限")
            missing = build(self.data, dict(R1=[], R2=[]))
            self.assertIn("R2/S1", review(self.data, missing, ref)["notes"])
        decision = review(self.data, build(self.data, dict(self.forward, R1=["?S1"])), self.ref)
        self.assertTrue(decision["pending"])
        with self.assertRaises(ValueError):
            correct(self.data, self.out, decision)

    def test_edit_scope_and_seals(self):
        bad = build(self.data, dict(self.forward, R1=["S2"]))
        v = review(self.data, bad, self.ref)
        self.assertEqual(set(v["edits"]), {"R1"})
        fixed = correct(self.data, bad, v)
        second = review(self.data, fixed, self.ref)
        self.assertEqual(accept(bad, fixed, v, second), self.out)
        with self.assertRaises(ValueError):
            accept(bad, fixed, v, dict(second, passed=False))
        tampered = deepcopy(fixed)
        tampered["rows"]["R2"]["edges"]["S2"]["anchors"] = []
        with self.assertRaises(ValueError):
            accept(bad, tampered, v, dict(second, candidate=fingerprint(tampered)))
        for altered in [dict(fixed, seal="other"), dict(fixed, source_type="体验"), dict(fixed, rows={}),
                        dict(fixed, reverse={"S1": {}, "S2": {}})]:
            with self.assertRaises(ValueError):
                review(self.data, altered, self.ref)
        for field in ("state", "context", "standard"):
            altered = deepcopy(fixed)
            altered["rows"]["R1"][field] = None
            with self.assertRaises(ValueError):
                review(self.data, altered, self.ref)

    def test_cli_replay_and_patch(self):
        f, a = self.f, self.f.args

        def seal(name, obj):
            return [name, write_new(a.run / name, obj)]

        bundle = dict(product=seal("p", f.product), approval=seal("a", f.approval),
                      view=seal("v", self.data.view), reference=seal("b", f.blind),
                      pairs=[[seal(f"x{i}", x), seal(f"y{i}", y)] for i, (x, y) in enumerate(self.pairs)])
        _, sha = seal("bundle", bundle)
        common = [str(a.run), "--engine", "mock", "--bundle", str(a.run / "bundle"), "--bundle-sha", sha]
        for key in ("sku", "model", "brand", "category", "brain", "source", "dictionary", "manifest",
                    "evidence", "evidence_sha"):
            common.extend(["--" + key.replace("_", "-"), str(getattr(a, key))])

        def flag(field, name):
            p = a.run / name
            return ["--" + field, str(p), "--" + field + "-sha", digest(p.read_bytes())]

        def execute(action, name, extra, responses):
            output = a.run / name
            argv = ["run_links.py", action, *common, "--output", str(output), *extra]
            with patch.object(sys, "argv", argv), patch("sys.stdout", new_callable=io.StringIO), \
                    patch("run_links.Calls", return_value=Mock(log=[], side_effect=responses)):
                run_links.main()
            return json.loads(output.read_bytes())

        req = dict(action="generate_profile_links", run_id="c", sku=a.sku, category_code=a.category,
                   model=a.model, evidence=a.evidence_sha, bundle=sha,
                   program_sha256=run_links.program_hash(), engine="mock")
        seal("order", req)
        self.assertEqual(execute("blind", "r", [], [self.reverse]), self.ref)
        execute("generate", "c", ["--request", str(a.run / "order")], [dict(self.forward, R2=[])])
        args = flag("reference", "r") + flag("candidate", "c")
        with self.assertRaises(SystemExit):
            execute("review", "decision", args, [])
        args += flag("decision", "decision")
        self.assertEqual(execute("repair", "fixed.json", args, []), self.out)
        with self.assertRaises(ValueError):
            execute("repair", "fixed.json", args, [])
        bundle["view"] = seal("altered", dict(self.data.view, feedback="证实"))
        _, sha = seal("changed", bundle)
        with self.assertRaises(ValueError):
            load_inputs(f.src, a.run / "changed", sha)

    def test_partial_use_never_promotes_disagreements_or_unexecuted_edits(self):
        different = build(self.data, dict(R1=["S1", "S2"], R2=[]))
        reduced = confirmed_subset(self.data, [self.out, different], self.ref)
        self.assertEqual(reduced["rows"]["R1"], self.out["rows"]["R1"])
        self.assertEqual(reduced["rows"]["R2"]["state"], "未核实")
        self.assertEqual(reduced["reverse"]["S2"], {})
        self.assertEqual(set(reduced["held"]), {"R1/S2", "R2/S2"})
        with self.assertRaises(ValueError):
            confirmed_subset(self.data, [self.out], self.ref)
        with self.assertRaises(ValueError):
            confirmed_subset(self.data, [self.out, dict(different, seal="other")], self.ref)

    def test_identical_paths_are_not_votes_but_different_conditions_survive(self):
        self.data.directions["R10"] = dict(self.data.directions["R1"], question="甲的说法改变")
        for scene, expected in [("负担受限", {"R10": "R1"}), ("别的条件", {})]:
            self.data.directions["R10"]["scene"] = scene
            ref = reference(self.data, Mock(return_value=dict(self.reverse, S1=["R1", "R10"])))
            obj = build(self.data, dict(self.forward, R10=["S1"]))
            other = build(self.data, dict(self.forward, R10=[]))
            self.assertEqual(confirmed_subset(self.data, [other, obj], ref)["aliases"], expected)
