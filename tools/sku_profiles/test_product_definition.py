"""Synthetic products only. Model answers are deliberately independent of any real SKU."""

import io
import json
import sys
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

import run_product
import sku_evidence
import test_sku_evidence as fixtures
from analysis import digest
from product_alignment import align, bind
from product_definition import generate, project, revise
from product_material import Calls, fingerprint, material, pinned, write_new
from product_review import accept_revision, blind_review, compare_runs, review, structural_check
from source_material import load_material


class ProductTests(unittest.TestCase):
    def setUp(self):
        env = fixtures.SourceTests()
        env.setUp()
        self.addCleanup(env.doCleanups)
        a = self.args = env.args
        a.evidence = a.run / "facts.json"
        a.evidence_sha = write_new(a.evidence, sku_evidence.generate(load_material(a)))
        self.src = material(a)
        self.scan = dict(focus=[], results={"E7": [["甲", ["E7.2"]], ["乙", ["E7.3"]]]})
        self.draft = dict(position=dict(text="甲乙", refs=["E7.1", "E7.3"]), points=[
            dict(name="甲", benefit="获得甲", basis=["E7.2"], technology=["E7.2"]),
            dict(name="乙", benefit="获得乙", basis=["E7.3"], function=["E7.3"])])
        self.fields = dict(attributes={"P.value": ["类型", "E7.2"]}, emphasis={"E7": []})
        self.out = generate(self.src, Mock(side_effect=[self.scan, self.draft, self.fields]))
        self.catalogue = dict(category_code="fixture", project_id="project", categories=[dict(name="通用", boundary="提示")])
        self.targets = dict(needs=[["甲", "配", ["E7.2"], "仅甲"], ["乙", "配", ["E7.3"], "仅乙"]], watch=["待核"])
        self.blind = blind_review(self.src, self.catalogue, Mock(return_value=self.targets))
        self.audit = {"P.value": ["OK", "甲", "核对原文"]}
        self.judge = dict(coverage=dict(R1=["S1"], R2=["S2"]), checks=dict(S1="OK", S2="OK", position="OK"))

    def check(self, judge=None, candidate=None):
        return review(self.src, candidate or self.out, self.blind, Mock(side_effect=[self.audit, judge or self.judge]))

    def test_projection_deterministic_and_anchored(self):
        structural_check(self.src, self.out)
        self.assertTrue(self.check()["passed"])
        self.assertEqual(self.out["relations"][0]["anchor"], "E7.2")
        self.assertNotIn("P.switch", self.out["bindings"])
        again = generate(self.src, Mock(side_effect=[self.scan, self.draft, self.fields]))
        self.assertEqual(again, self.out)
        self.assertEqual(self.src.source, pinned(self.args.evidence, self.args.evidence_sha))

    def test_untrusted_source_and_scope(self):
        with self.assertRaises(ValueError):
            pinned(self.args.evidence, "different")
        with self.assertRaises(FileExistsError):
            write_new(self.args.evidence, {})
        with self.assertRaises(ValueError):
            blind_review(self.src, dict(self.catalogue, project_id="other"), Mock())
        with self.assertRaises(ValueError):
            review(self.src, self.out, dict(self.blind, evidence="other"), Mock())
        self.src.source["source_slots"]["E7"]["description"] = "他款"
        with self.assertRaises(ValueError):
            self.src.passages()

    def test_bad_results_never_default_to_pass(self):
        for key, value in [("name", "达到99"), ("basis", ["E9.1"]), ("lead", ["E7.2"]), ("basis", [])]:
            bad = deepcopy(self.draft)
            bad["points"][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                generate(self.src, Mock(side_effect=[self.scan, bad, bad, bad]))
        with self.assertRaises(ValueError):
            align(self.src, Mock(return_value=dict(self.fields, attributes={"P.switch": []})))
        with self.assertRaises(ValueError):
            review(self.src, self.out, self.blind, Mock(side_effect=[self.audit] + [dict(self.judge, coverage={})]*3))
        with self.assertRaises(ValueError):
            review(self.src, self.out, self.blind, Mock(return_value={"P.value": ["OK", "乙", "错引"]}))

    def test_positive_scope_needs_own_proof(self):
        self.audit = {"P.value": ["HOLD", "", "相邻属性不能支撑"]}
        decision = self.check()
        self.assertFalse(decision["passed"])
        self.assertIn("P.value", decision["pending"])
        self.assertIn("待核", decision["watch"])
        changed = deepcopy(self.out)
        changed["points"]["S1"]["links"].clear()
        changed["bindings"].clear()
        changed["relations"].clear()
        with self.assertRaisesRegex(ValueError, "唯一归属"):
            structural_check(self.src, changed)

    def test_optional_held_edge_quarantined_without_changing_benefits(self):
        self.audit = {"P.value": ["HOLD", "", "相邻属性"]}
        decision = self.check()
        ask = Mock()
        after = revise(self.src, self.out, decision, ask)
        ask.assert_not_called()
        self.assertFalse(after["bindings"])
        self.assertIn("P.value", self.out["bindings"])
        self.assertEqual(after["points"]["S1"], dict(self.out["points"]["S1"], links={}))
        second = review(self.src, after, self.blind, Mock(return_value=self.judge))
        self.assertIs(accept_revision(self.out, after, decision, second), after)
        after["withheld"].clear()
        with self.assertRaises(ValueError):
            accept_revision(self.out, after, decision, dict(second, candidate=fingerprint(after)))

    def test_optional_form_wrapper_still_requires_complete_alignment(self):
        self.assertEqual(align(self.src, Mock(return_value={"form": self.fields})), self.fields)
        with self.assertRaises(ValueError):
            align(self.src, Mock(return_value={"form": dict(self.fields, attributes={})}))

    def test_projection_and_location_tamper(self):
        for path, value in [
            (("items", 0, "evidence", 0, "excerpt"), "其他"),
            (("items", 0, "statement"), "扩写"),
            (("items", 0, "prominence"), "主推"),
            (("identity", "sku"), "other"),
            (("position", "refs"), []),
            (("relations", 0, "scope"), "同属性"),
            (("bindings", "P.value", "point"), "S2"),
            (("points", "S1", "links"), {"P.switch": "同属性"}),
            (("产品定义画像", "产品分组", 0, "卖点明细"), ["S2"]),
        ]:
            bad = deepcopy(self.out)
            target = bad
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.subTest(path=path), self.assertRaises(ValueError):
                structural_check(self.src, bad)

    def test_ambiguity_keeps_field_without_edge(self):
        points = deepcopy(self.out["points"])
        points["S2"]["basis"].append("E7.2")
        self.assertEqual(bind(self.src, points, self.fields), {})
        self.assertFalse(any(p["links"] for p in points.values()))
        self.assertIn("P.value", self.src.packet()["parameters"])

    def test_attribute_audit_is_independent_of_generated_copy(self):
        self.fields["attributes"]["P.value"][0] = "同属性"
        variants = []
        for benefit in ("得到甲", "可以获得甲"):
            self.draft["points"][0]["benefit"] = benefit
            profile = generate(self.src, Mock(side_effect=[self.scan, self.draft, self.fields]))
            ask = Mock(side_effect=[self.audit, self.judge])
            self.assertTrue(review(self.src, profile, self.blind, ask)["passed"])
            variants.append(ask.call_args_list[0])
            self.assertNotIn(benefit, ask.call_args_list[0].args[0])
        self.assertEqual(*variants)

    def test_only_exact_source_label_can_be_normalized(self):
        self.src.fields["value"]["label"] = "字段甲"
        echoed = dict(self.fields, attributes={"P.value": ["字段甲", "E7.2"]})
        result = align(self.src, Mock(return_value=echoed))
        self.assertEqual(result["attributes"]["P.value"], ["同属性", "E7.2"])
        other = dict(self.fields, attributes={"P.value": ["字段乙", "E7.2"]})
        with self.assertRaises(ValueError):
            align(self.src, Mock(return_value=other))

    def test_reviewer_tolerates_splitting_without_losing_core_role(self):
        self.blind["needs"]["R1"]["refs"].append("E7.3")
        both = dict(self.judge, coverage=dict(R1=["S1", "S2"], R2=["S2"]))
        self.assertTrue(self.check(both)["passed"])
        self.blind["needs"]["R1"]["rank"] = "主"
        self.assertIn("R1", self.check(both)["pending"])
        self.assertIn("S1", self.check()["changes"])
        miss = self.check(dict(self.judge, coverage=dict(R1=[], R2=["S2"])))
        self.assertIn("new-R1", miss["changes"])

    def test_accessory_dispute_requires_new_approval_and_cannot_remove_core(self):
        from sku_chain import _product_subset
        judge = deepcopy(self.judge)
        judge["checks"]["S2"] = "FIX 独立利益应分别表达"
        decision = self.check(judge)
        remaining = dict(coverage=dict(R1=["S1"]), checks=dict(S1="OK", position="OK"))
        calls = Mock(side_effect=[self.audit, remaining])

        def step(name, func):
            return func(calls)

        product, approved = _product_subset(self.src, self.blind, self.out, decision, step, "p")
        self.assertTrue(approved["passed"])
        self.assertEqual(approved["candidate"], fingerprint(product))
        self.assertNotIn("S2", product["points"])
        self.assertIn("S2", self.out["points"])
        self.assertEqual(product["isolated"]["references"], ["R2"])
        self.blind["needs"]["R2"]["rank"] = "主"
        decision = self.check(judge)
        self.assertIsNone(_product_subset(self.src, self.blind, self.out, decision, step, "p"))

    def test_position_only_promise_cannot_force_a_detail_link(self):
        src = deepcopy(self.src)
        src.source["source_slots"]["E8"] = dict(src.source["source_slots"]["E7"], kind="positioning")
        src.source["origins"]["E8"] = src.source["origins"]["E7"]
        self.targets["needs"].append(["整机体验", "主", ["E8.1"], "仅限定位"])
        reference = blind_review(src, self.catalogue, Mock(return_value=self.targets))
        self.assertNotIn("R3", reference["needs"])
        decision = review(src, self.out, reference, Mock(side_effect=[self.audit, self.judge]))
        self.assertEqual(decision["positioning"]["R3"]["cited"], [])
        self.assertNotIn("R3", decision["coverage"])
        self.assertFalse(decision["recover_leads"])

    def test_joint_position_needs_both_full_reading_and_specific_product_evidence(self):
        src = deepcopy(self.src)
        src.source["source_slots"]["E8"] = dict(src.source["source_slots"]["E7"], kind="positioning")
        src.source["origins"]["E8"] = src.source["origins"]["E7"]
        obj = deepcopy(self.out)
        obj["position"]["refs"].append("E8.1")
        obj.update(project(src, obj["position"], obj["points"], obj["bindings"]))
        self.blind["needs"]["R1"].update(rank="主", refs=["E8.1", "E7.2", "E7.3"])
        judge = dict(self.judge, coverage=dict(R1=["S1", "S2"], R2=["S2"]))

        def check(candidate):
            return review(src, candidate, self.blind, Mock(side_effect=[self.audit, judge]))

        self.assertIn("R1", check(obj)["pending"])
        obj["first_reading"]["focus"] = [["甲乙", ["E8.1"]]]
        decision = check(obj)
        self.assertEqual(set(decision["recover_leads"]), {"S1", "S2"})
        ask = Mock()
        after = revise(src, obj, decision, ask)
        ask.assert_not_called()
        self.assertIs(accept_revision(obj, after, decision, check(after)), after)
        self.assertEqual(after["points"]["S2"]["lead"], ["E8.1"])
        self.assertEqual(obj["points"]["S2"]["lead"], [])

    def test_local_split_keeps_other_ids_and_rejects_duplicate_benefits(self):
        decision = self.check(dict(self.judge, checks=dict(self.judge["checks"], S1="FIX 分列两个独立利益")))
        first = self.draft["points"][0]
        second = dict(first, name="甲的另一作用", benefit="甲的另一作用")
        after = revise(self.src, self.out, decision, Mock(return_value={"patch": {"S1": [first, second]}}))
        self.assertEqual(after["points"]["S3"]["name"], second["name"])
        self.assertEqual(after["points"]["S2"], self.out["points"]["S2"])
        for value in ([first, first], [], [first, "bad"]):
            with self.assertRaises(ValueError):
                revise(self.src, self.out, decision, Mock(return_value={"patch": {"S1": value}}))

    def test_cross_run_compare_matches_evidence_not_position_or_wording(self):
        other = deepcopy(self.draft)
        other["points"].reverse()
        other["points"][1]["benefit"] = "甲的另一种说法"
        changed = generate(self.src, Mock(side_effect=[self.scan, other, self.fields]))
        judge = dict(self.judge, coverage=dict(R1=["S1", "S2"], R2=["S1"]))
        a = (self.out, self.check())
        b = (changed, self.check(judge, candidate=changed))
        diff = compare_runs(self.src, self.blind, [a, b])
        self.assertTrue(diff["same_bindings"])
        self.assertEqual(diff["role_changes"], [])
        self.assertEqual(diff["coverage"]["R1"][1]["points"], ["S2"])
        with self.assertRaises(ValueError):
            compare_runs(self.src, self.blind, [a, (changed, a[1])])

    def test_repair_bounded_rechecked_and_original_immutable(self):
        first = fingerprint(self.out)
        judgment = deepcopy(self.judge)
        judgment["checks"]["S2"] = "FIX 乙的适用范围不对"
        decision = self.check(judgment)
        response = dict(patch={"S2": dict(self.draft["points"][1], benefit="限定乙")})
        updated = revise(self.src, self.out, decision, Mock(return_value=response))
        second = self.check(candidate=updated)
        self.assertIs(accept_revision(self.out, updated, decision, second), updated)
        self.assertEqual(first, fingerprint(self.out))
        self.assertEqual(updated["points"]["S1"], self.out["points"]["S1"])
        with self.assertRaises(ValueError):
            accept_revision(self.out, updated, decision, dict(second, passed=False))
        with self.assertRaises(ValueError):
            revise(self.src, updated, decision, Mock())
        with self.assertRaises(ValueError):
            revise(self.src, self.out, decision, Mock(return_value={"patch": {"S1": None}}))
        with self.assertRaises(ValueError):
            revise(self.src, self.out, decision, Mock(return_value={"patch": {"S2": None}}))
        updated["points"]["S1"]["name"] = "无关改写"
        with self.assertRaisesRegex(ValueError, "受保护"):
            accept_revision(self.out, updated, decision, dict(second, candidate=fingerprint(updated)))

    def test_hold_blocks_partial_correction(self):
        self.judge["checks"].update(S1="HOLD 证据相互冲突", S2="FIX 错误")
        result = self.check()
        self.assertFalse(result["passed"])
        ask = Mock()
        with self.assertRaises(ValueError):
            revise(self.src, self.out, result, ask)
        ask.assert_not_called()

    def test_disjoint_benefits_get_local_changes(self):
        src = deepcopy(self.src)
        src.source["source_slots"]["E8"] = src.source["source_slots"]["E7"]
        src.source["origins"]["E8"] = src.source["origins"]["E7"]
        item = deepcopy(self.out)
        item["alignment"]["emphasis"]["E8"] = []
        item["points"]["S1"]["basis"].append("E8.3")
        item.update(project(src, item["position"], item["points"], item["bindings"]))
        self.blind["needs"]["R2"]["refs"] = ["E8.3"]
        self.judge["coverage"]["R2"] = ["S1"]
        decision = review(src, item, self.blind, Mock(side_effect=[self.audit, self.judge]))
        self.assertEqual(set(decision["changes"]), {"S1", "new-R2"})

    def test_model_receipt(self):
        fake = Calls("mock")
        with patch("model_api.deepseek", return_value=self.scan):
            self.assertEqual(fake("example"), self.scan)
        self.assertEqual(fake.log[0]["prompt_sha256"], digest(b"example"))
        self.assertEqual(fake.log[0]["reply_sha256"], fingerprint(self.scan))

    def test_cli_isolates_generation_blind_and_recheck(self):
        a = self.args
        root = a.run
        common = [str(root)]
        for key in ("sku", "model", "brand", "category", "brain", "source", "dictionary", "manifest",
                    "evidence", "evidence_sha"):
            common.extend(["--" + key.replace("_", "-"), str(getattr(a, key))])
        common.extend(["--engine", "mock"])

        def execute(action, output, argv, replies):
            path = root / (output + ".json")
            args = ["run_product.py", action, *common, "--output", str(path), *argv]
            fake = Mock(side_effect=replies, log=[])
            with patch.object(sys, "argv", args), patch("sys.stdout", new_callable=io.StringIO), \
                    patch("run_product.Calls", return_value=fake):
                run_product.main()
            return json.loads(path.read_bytes())

        def sealed(field, basename):
            path = root / (basename + ".json")
            return ["--" + field, str(path), "--" + field + "-sha", digest(path.read_bytes())]

        request = dict(run_id="output", action="generate_product_definition", program_sha256=run_product.program_hash(),
                       engine="mock", evidence=a.evidence_sha, sku=a.sku, model=a.model, category_code=a.category)
        order = root / "order"
        write_new(order, request)
        result = execute("generate", "output", ["--request", str(order)], [self.scan, self.draft, self.fields])
        self.assertEqual(result, self.out)
        with self.assertRaises(ValueError):
            execute("generate", "other", ["--request", str(order)], [])
        write_new(root / "catalogue.json", self.catalogue)
        ref = execute("blind", "ref", sealed("catalogue", "catalogue"), [self.targets])
        self.assertEqual(ref, self.blind)
        pair = sealed("candidate", "output") + sealed("blind", "ref")
        bad = deepcopy(self.judge)
        bad["checks"]["position"] = "FIX 定位应体现主张"
        with self.assertRaises(SystemExit):
            execute("review", "decision", pair, [self.audit, bad])
        patch_position = dict(patch=dict(position=dict(text="保留甲和乙", refs=["E7.1", "E7.3"])))
        fixed = execute("repair", "repaired", pair + sealed("decision", "decision"),
                        [patch_position, self.audit, self.judge])
        self.assertEqual(fixed["position"]["text"], "保留甲和乙")
        self.assertTrue(json.loads((root / "repaired.recheck").read_bytes())["passed"])
