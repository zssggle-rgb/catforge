"""Synthetic scope changes, disjoint quotations and independent rejection checks."""

from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

import demand_profile
import demand_review
import demand_view
import link_review
import product_definition
import product_review
import profile_links
import test_product_definition
from link_inputs import validate_inputs
from product_material import fingerprint
from sku_acceptance import inspect_recoveries
from sku_chain import links


class EvidenceTests(TestCase):
    def setUp(self):
        f = test_product_definition.ProductTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.src = f.src
        draft = dict(f.draft, points=[dict(name="甲", benefit="获得甲", basis=["E7.2", "E7.4"])])
        self.product = product_definition.generate(self.src, Mock(side_effect=[f.scan, draft, f.fields]))
        targets = dict(needs=[["获得甲", "配", ["E7.2", "E7.4"], "仅甲"]], watch=[])
        self.reference = product_review.blind_review(self.src, f.catalogue, Mock(return_value=targets))
        judge = dict(coverage=dict(R1=["S1"]), checks=dict(S1="OK", position="OK"))
        self.approved = product_review.review(self.src, self.product, self.reference, Mock(side_effect=[f.audit, judge]))
        self.blind = demand_review.reference(self.src, Mock(return_value={"E7": ["甲是否便利"]}))
        self.pairs = [self.pair(["E7.2", "E7.4"]), self.pair(["E7.2"])]
        self.result = ["整体更有优势吗", "判断", "", "整体", "整体优劣"]

    def pair(self, refs, scene=None):
        row = dict(question="甲如何", standards=[dict(compare="甲的便利程度", concern="甲", refs=refs)],
                   scene=scene)
        question = demand_profile._question(self.src, "Q1", row)
        item = dict(demand_profile._assemble(self.src, dict(Q1=question)), product_reading=fingerprint(self.product))
        status = dict(Q1="OK")
        check = demand_review.review(self.src, item, self.blind, Mock(side_effect=[dict(R1="Q1.K1"), status, status]))
        return item, check

    def view(self, check="HOLD 范围扩大"):
        ask = Mock(side_effect=[dict(R1=self.result), dict(R1=check)])
        return demand_view.build(self.src, self.blind, self.pairs, ask,
                                 product_review=(self.product, self.approved, self.reference))

    def validate(self, view):
        return validate_inputs(self.src, self.product, self.approved, view, self.blind, self.pairs)

    def test_narrowed_question_only_keeps_direct_support(self):
        view = self.view()
        data = self.validate(view)
        self.assertEqual(data.directions["R1"]["compare"], "甲是否便利")
        self.assertEqual(data.narrowed["R1"]["original"]["tentative"], self.result)
        ask = Mock(side_effect=AssertionError)
        case, proposals = links(data, lambda name, fn: fn(ask))
        ask.assert_not_called()
        edge = case.responses("R1")["S1"]
        self.assertEqual(edge["context_only"], ["E7.4"])
        self.assertEqual(edge["anchors"], ["E7.2"])
        self.assertNotIn("E7.4", case.sources("R1"))
        self.assertEqual(edge["scope"], "甲是否便利")
        inspect_recoveries(data, case.links)
        altered = deepcopy(case.links)
        altered["rows"]["R1"]["edges"]["S1"]["anchors"].append("E7.4")
        with self.assertRaises(ValueError):
            inspect_recoveries(data, altered)
        changed = deepcopy(proposals[0])
        changed["rows"]["R1"]["edges"]["S1"]["anchors"].append("E7.4")
        with self.assertRaises(ValueError):
            link_review.review(data, changed, link_review.reference(data, ask))

    def test_disjoint_citations_need_separate_paths_to_same_benefit(self):
        self.pairs = [self.pair(["E7.2"]), self.pair(["E7.4"])]
        data = self.validate(self.view())
        self.assertEqual(data.view["evidence_review"]["R1"]["shared"], [])
        case, _ = links(data, lambda name, fn: fn(Mock(side_effect=AssertionError)))
        self.assertEqual(case.sources("R1"), ["E7.2", "E7.4"])
        self.pairs[1] = self.pair(["E7.3"])
        self.assertIn("R1", self.view()["pending"])

    def test_context_mismatch_unknown_hold_and_ambiguous_owners_stay_held(self):
        self.assertIn("R1", self.view("HOLD")["pending"])
        self.pairs[1] = self.pair(["E7.2"], "有限空间")
        self.assertIn("R1", self.view()["pending"])
        self.pairs[1] = self.pair(["E7.2"])
        self.reference["needs"]["other"] = deepcopy(self.reference["needs"]["R1"])
        self.approved["blind"] = fingerprint(self.reference)
        self.assertIn("R1", self.view()["pending"])

    def test_reviewer_rejects_cross_sku_unchecked_context_or_expanded_scope(self):
        for field in ("sku", "context", "scope", "added", "proof"):
            view = self.view()
            if field == "sku":
                view["identity"] = dict(view["identity"], sku="other")
            if field == "context":
                view["evidence_review"]["R1"]["source"]["E7.4"] = "更换引文"
            if field == "scope":
                view["directions"]["R1"]["compare"] = "整体更好"
            if field == "added":
                view["directions"]["R1"]["refs"].append("E7.4")
            if field == "proof":
                view["narrowed"]["R1"]["support"]["context_only"] = []
            with self.assertRaises(ValueError):
                self.validate(view)
        self.reference["needs"]["R1"]["refs"] = ["E7.3"]
        with self.assertRaises(ValueError):
            self.view()

    def test_approved_synthesis_is_not_rewritten(self):
        view = self.view("OK")
        data = self.validate(view)
        self.assertFalse(data.narrowed)
        self.assertEqual(data.directions["R1"]["refs"], ["E7.2"])
        self.assertEqual(data.directions["R1"]["compare"], self.result[-1])
        self.assertEqual(view["evidence_review"]["R1"]["additional"], ["E7.4"])
        self.assertEqual(profile_links.generate(data, Mock(return_value=dict(R1=["S1"])))["rows"]["R1"]["state"],
                         "有厂家依据")

    def test_withdrawn_evidence_or_shared_point_cannot_reopen_a_hold(self):
        self.product["points"]["S2"] = deepcopy(self.product["points"]["S1"])
        self.approved["candidate"] = fingerprint(self.product)
        self.pairs = [self.pair(["E7.2"]), self.pair(["E7.4"])]
        self.assertIn("R1", self.view()["pending"])
        self.src.source["origins"]["E7"]["anchors"].pop()
        with self.assertRaises(ValueError):
            self.view()
