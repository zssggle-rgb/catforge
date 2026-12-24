from copy import deepcopy
from unittest import TestCase

from check_evidence_scope import expected
from evidence_scope import comparison_view, local_conflicts, project, resolve, support
from test_check_evidence_scope import example


class TestScope(TestCase):
    def test_separate_path_and_reversible_projection(self):
        doc = example()
        g = doc["groups"]
        g["links"]["value"]["rows"]["R2"] = g["links"]["value"]["rows"]["R1"]
        g["demand"]["value"]["directions"]["R2"] = dict(question="二", refs=["E1.1"])
        g["reasons"]["value"]["whole"]["H1"]["standards"].append("R2")
        g["links"]["value"]["held"]["R1/S1"] = []
        original = deepcopy(doc)
        scope = resolve(doc)
        self.assertEqual(scope["priority"], ["H1"])
        self.assertEqual(scope["paths"], {"R2": {"S1": {"E1.1": ["H1"]}}})
        self.assertEqual(support(scope), {"H1": ["S1"]})
        result = project(doc, scope)["groups"]["reasons"]["value"]["whole"]["H1"]
        self.assertEqual(result["standards"], ["R2"])
        self.assertEqual(original, doc)
        with self.assertRaises(ValueError):
            project(dict(doc, source_sha256="other"), scope)

    def test_local_hold_and_background(self):
        doc = example()
        facts = doc["groups"]["facts"]["value"]
        facts["parameters"] = {"P.a": {}, "P.b": {}}
        facts["source_slots"]["E2"] = dict(kind="positioning", evidence_id="pos", title="背景")
        doc["passages"]["E2.1"] = ["E2", "背景"]
        doc["provenance"]["source_conflicts"] = [["E2.1", "P.a"]]
        doc["provenance"]["unresolved"]["reverse/S2"] = {"point": "S2"}
        points = doc["groups"]["product"]["value"]["points"]
        points["S2"] = deepcopy(points["S1"])
        scope = resolve(doc)
        self.assertEqual(scope["priority"], ["H1"])
        self.assertEqual(comparison_view(facts, scope)["parameters"], {"P.b": {}})
        self.assertEqual(local_conflicts(doc), [dict(slot="E2", field="P.a", evidence_id="pos", status="review")])
        points["S1"]["lead"] = ["E2.1"]
        scope = resolve(doc)
        self.assertEqual(scope["compare_only"], ["H1"])
        self.assertEqual(scope["background"], ["S1"])
        self.assertFalse(scope["priority"])
        self.assertTrue(scope["paths"])
        points["S1"]["parameters"] = ["P.a"]
        self.assertFalse(resolve(doc)["paths"])

    def test_source_disagreement_withdrawal_and_unknown(self):
        doc = example()
        doc["groups"]["reasons"]["view"]["disagreements"]["H1"] = True
        scope = resolve(doc)
        self.assertEqual(scope["priority"], [])
        self.assertTrue(scope["paths"])
        self.assertEqual(project(doc, scope)["groups"]["reasons"]["value"]["whole"]["H1"]["role"], "重要")
        doc["provenance"]["removed_support"]["H1"] = ["S1"]
        self.assertFalse(resolve(doc)["paths"])
        for key, value in (("pending", {"ambiguous": {}}), ("unresolved", {"unknown": {}}),
                           ("source_conflicts", [["missing", "P.f"]])):
            new = example()
            new["provenance"][key] = value
            self.assertTrue(expected(new).quarantine and resolve(new)["closed"])
            self.assertFalse(resolve(new)["paths"])
        self.assertTrue(resolve(doc, [{"slot": "E1", "evidence_id": "other"}])["closed"])
