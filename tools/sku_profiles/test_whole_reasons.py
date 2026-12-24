"""Whole purchase hypotheses on synthetic material. Never contact the model service."""

import io
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import test_profile_links as fixtures
from analysis import packed
from product_material import write_new
from reason_inputs import Case
from whole_reasons import Reading, prepare, read_reasons, run_whole, summarize
from whole_review import review, verify_summary
from whole_view import main, project


class WholeReasonTests(unittest.TestCase):
    def setUp(self):
        link = fixtures.LinkTests()
        link.setUp()
        self.addCleanup(link.doCleanups)
        self.case = Case(link.data, link.out)
        self.view = dict(omit=[], shuffle_seed=None)

    def test_blind_finds_missing_goal_many_to_many_and_verifies_it(self):
        calls = Mock(side_effect=[
            {"main": ["甲乙并用", ["E7"]], "other": []},
            {"main": [], "other": [["单独看甲", "重要", ["E7"]]]},
            {"reasons": [["甲乙并用", "核心", ["E7"]], ["单独看甲", "重要", ["E7"]]]},
            {"W1": ["通过", ["R1", "R2"]], "W2": ["通过", ["R1"]]},
            {"main": ["甲乙并用", ["W1", "W2"]], "other": []}, {"H1": ["通过", ["R1", "R2", "R3"]]}])
        result = run_whole(self.case, self.view, calls)
        packets = [json.loads(c.args[0].split("\n材料\n")[-1]) for c in calls.call_args_list]
        self.assertEqual(set(packets[0]), {"原文"})
        self.assertEqual(set(packets[1]), {"原文", "画像线索"})
        self.assertNotIn("甲乙并用", packed(packets[1]))
        self.assertNotIn("R1", packed(packets[2]))
        self.assertEqual(result["reasons"]["W1"]["text"], result["blind"]["B1"]["text"])
        self.assertEqual(set(result["drivers"]["R1"]["reasons"]), {"W1", "W2"})
        self.assertEqual(result["reasons"]["W1"]["standards"], ["R1", "R2"])
        self.assertEqual(result["whole"]["H1"]["standards"], ["R1", "R2"])
        self.assertEqual(result["whole"]["H1"]["sources"], ["E7"])
        self.assertTrue(result["passed"])
        self.assertTrue(project(result)["complete"])
        result["whole"]["H1"]["role"] = "辅助"
        grouped = project(result)
        self.assertIn("H1", grouped["disagreements"])
        self.assertEqual(grouped["primary"]["H1"]["role"], "核心")
        self.assertEqual(result["whole"]["H1"]["role"], "辅助")
        result["whole"]["H1"]["sources"].append("E999")
        with self.assertRaises(ValueError):
            project(result)
        result["whole"].clear()
        result["summary_checks"].clear()
        self.assertIn("W1", project(result)["uncovered_core"])
        self.assertFalse(project(result)["complete"])
        result["drivers"]["R1"]["anchors"] = []
        with self.assertRaises(ValueError):
            project(result)

    def test_omitted_evidence_cannot_leak_through_a_summary_or_standard(self):
        normal = prepare(self.case, self.view)
        self.assertIn("E7", normal.ids)
        masked = prepare(self.case, dict(omit=["E7"], shuffle_seed=None))
        self.assertNotIn("E7", masked.ids)
        self.assertFalse(masked.profile)
        self.assertFalse(masked.standards)
        self.assertNotEqual(normal.seal, masked.seal)
        with self.assertRaises(ValueError):
            prepare(self.case, dict(omit=["missing"], shuffle_seed=None))

    def test_redact_all_views_without_changing_source(self):
        ident = self.case.inputs.source.source["identity"]
        ident["brand"] = "甲"
        normal = prepare(self.case, self.view)
        changed = prepare(self.case, dict(omit=[], shuffle_seed=5))
        self.assertEqual(changed.ids, normal.ids)
        self.assertNotIn("甲", packed([changed.evidence, changed.profile, changed.standards]))
        self.assertEqual(prepare(self.case, self.view), normal)

    def test_one_uncertain_comparison_does_not_discard_the_goal(self):
        reading = prepare(self.case, self.view)
        reading.standards["R2"]["anchors"] = ["E9.1"]
        draft = {"G1": dict(text="利益", role="核心", sources=["E7"])}
        calls = Mock(side_effect=[{"reasons": [["利益", "核心", ["E7"]]]}, {"W1": ["通过", ["R2", "R99"]]}])
        result = review(reading, draft, {}, calls)
        self.assertEqual(result["excluded"]["W1"], ["R2", "R99"])
        self.assertFalse(result["drivers"])
        self.assertTrue(result["reasons"]["W1"])
        self.assertEqual(result["unassigned"], ["R1", "R2"])

    def test_invalid_citation_unconfirmed_comparison_and_empty_evidence(self):
        reading = prepare(self.case, self.view)
        with self.assertRaises(ValueError):
            read_reasons(reading, Mock(return_value={"main": ["甲", ["E999"]], "other": []}))
        item = dict(text="假设", role="核心", sources=["E7"])
        with self.assertRaises(ValueError):
            review(reading, {"G1": item}, {}, Mock(return_value={"reasons": [["甲", "核心", ["E999"]]]}))
        empty = Reading("s", [], {}, {})
        calls = Mock()
        self.assertFalse(read_reasons(empty, calls))
        self.assertFalse(review(empty, {}, {}, calls)["passed"])
        calls.assert_not_called()

    def test_recheck_can_only_reduce_the_selected_set(self):
        reading = prepare(self.case, self.view)
        item = dict(text="假设", role="核心", sources=["E7"])
        calls = Mock(side_effect=[{"reasons": [["假设", "核心", ["E7"]]]}, {"W1": ["待核", []]}])
        result = review(reading, {"G1": item}, {"B1": item}, calls)
        self.assertFalse(result["reasons"])
        self.assertIn("W1", result["pending"])
        self.assertIn("coverage", result["pending"])
        self.assertFalse(result["passed"])

    def test_unverified_summary_cannot_revive_withdrawn_evidence(self):
        reading = prepare(self.case, self.view)
        details = dict(W1=dict(text="甲", role="核心", sources=["E7"], standards=[]))
        summary = summarize(details, Mock(return_value={"main": ["甲", ["W1"]], "other": []}))
        held = verify_summary(reading, details, summary, Mock(return_value={"H1": ["待核", []]}))
        self.assertFalse(held["whole"])
        self.assertIn("H1", held["summary_pending"])
        with self.assertRaises(ValueError):
            verify_summary(reading, {}, summary, Mock())
        with self.assertRaises(ValueError):
            summarize(details, Mock(return_value={"main": ["乙", ["W2"]], "other": []}))

    def test_view_cli_verifies_receipt_and_preserves_non_primary_roles(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = run_whole(self.case, self.view, Mock(side_effect=[
                {"main": [], "other": []}, {"main": ["甲", ["E7"]], "other": []},
                {"reasons": [["甲", "核心", ["E7"]], ["乙", "重要", ["E7"]], ["丙", "辅助", ["E7"]]]},
                {k: ["通过", []] for k in ("W1", "W2", "W3")},
                {"main": ["甲", ["W1"]], "other": [["乙", "重要", ["W2"]], ["丙", "辅助", ["W3"]]]},
                {k: ["通过", []] for k in ("H1", "H2", "H3")}]))
            src = write_new(root / "task.json", result)
            rec = write_new(root / "receipt", dict(action="whole", run_id="task", sha256=src, program_sha256="v"))
            argv = ["whole_view", "--input", str(root / "task.json"), "--receipt", str(root / "receipt"),
                    "--output", str(root / "business.json"), "--receipt-sha", rec]
            with patch.object(sys, "argv", argv), patch("sys.stdout", new_callable=io.StringIO):
                main()
                view = json.loads((root / "business.json").read_bytes())
                self.assertIn("H2", view["other"])
                self.assertIn("H3", view["supporting"])
                argv[-1] = "changed"
                with self.assertRaises(ValueError):
                    main()
