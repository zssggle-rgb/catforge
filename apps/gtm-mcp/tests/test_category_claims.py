from types import SimpleNamespace
from unittest import TestCase

from catforge_gtm.category_claims import attach_claims
from catforge_gtm.semantic import Index, Profile


class AuthenticatedClaimsTest(TestCase):
    def setUp(self):
        self.index = Index(versions={"parsed": "v"}, profiles={"a": Profile(), "empty": Profile()})
        self.catalog = SimpleNamespace(products={"a": SimpleNamespace(node="sku-a")})
        self.source = {"slot": "col", "text": "detaches easily", "evidence_id": "doc1"}
        self.basis = {"profiles": {"a": {"passages": {"col.1": self.source}}}}
        self.claims = {
            "catalogue": {"item": {"members": {"a/col": [0, 0], "hidden/col": [0]}}},
            "comparisons": {"common": {"name": "Convenience", "skus": ["a", "hidden"], "children": ["item"]}},
            "confidence": "manufacturer",
            "slots": {"a/col": {"evidence_id": "doc1", "decision": {"claims": [{"ref": "1"}]}}},
        }

    def bind(self):
        attach_claims(self.index, self.catalog, self.basis, self.claims)

    def test_material_preserved_and_filtered(self):
        self.bind()
        self.assertEqual(self.index.versions["claim"], "v")
        profile = self.index.profiles["a"]
        self.assertEqual(len(profile.relations), 2)
        self.assertEqual(profile.relations[0].evidence["source_ids"], ["doc1"])
        self.assertEqual(profile.relations[1].evidence["quote"], self.source["text"])
        self.assertNotIn("hidden", self.index.profiles)
        self.assertNotIn("claim", self.index.profiles["empty"].covered)

    def test_wrong_evidence(self):
        self.source["evidence_id"] = "other"
        with self.assertRaises(ValueError):
            self.bind()

    def test_missing_group_or_bad_position(self):
        self.claims["catalogue"]["item"]["members"]["a/col"] = [-1]
        with self.assertRaises(ValueError):
            self.bind()
        self.claims["comparisons"].clear()
        with self.assertRaises(ValueError):
            self.bind()
