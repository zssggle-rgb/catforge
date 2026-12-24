"""The export must be portable, pinned, complete and independent from publication."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import expert_pack as pack
from run import digest, fingerprint, write_state


class ExportTest(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.src, self.out = root / "factory", root / "export"
        self.src.mkdir()
        self.proof = self.src / "independent.json"
        self.batch = self.src / "manifest.json"
        self.report = dict(order=dict(stage="full"), commit="a" * 40)
        self.review = dict(manifest=str(self.batch), decision="pass", reviewer="QA",
                           checks=dict.fromkeys(pack.snapshot_order.CHECKS, True))
        assets = {}
        for name, (layer, part) in pack.PARTS.items():
            parent = self.src / layer
            parent.mkdir(exist_ok=True)
            file = parent / "manifest.json"
            write_state(file, {"layer": layer})
            data = parent / (part + ".json")
            write_state(data, {"value": name})
            assets.setdefault(layer, dict(sha256=digest(file), files={}))["files"][part] = digest(data)
        scope = dict(project_id="demo", category_code="W", version="v")
        self.graph = dict(scope=scope, edition=fingerprint([scope, assets]), schema="category-snapshot-v1",
                          confidence="evidence_only", review_status="candidate", products={"unit": {}},
                          coverage=dict(profiles=1, roster=2, market_only=["unknown"]),
                          assets={k: dict(v, manifest=str(self.src / k / "manifest.json")) for k, v in assets.items()})

    def export(self):
        write_state(self.batch, self.report)
        write_state(self.proof, dict(self.review, sha256=digest(self.batch)))
        with patch.object(pack.snapshot_order, "readback", return_value=self.graph):
            return pack.build(self.proof, digest(self.proof), self.src, self.out)

    def test_portable_and_immutable(self):
        pin = self.export()
        self.assertNotIn(str(self.src), (self.out / "snapshot.json").read_text())
        with self.assertRaises(ValueError):
            self.export()
        self.src.rename(self.src.with_name("removed"))
        self.assertEqual(pack.verify(self.out, pin)["edition"], self.graph["edition"])
        with self.assertRaises(ValueError):
            pack.verify(self.out, "0" * 64)
        (self.out / "extra").touch()
        with self.assertRaises(ValueError):
            pack.verify(self.out, pin)
        (self.out / "extra").unlink()
        (self.out / "basis.json").unlink()
        (self.out / "basis.json").symlink_to("peers.json")
        with self.assertRaises(ValueError):
            pack.verify(self.out, pin)

    def test_gate(self):
        self.report["order"]["stage"] = "pilot"
        with self.assertRaises(ValueError):
            self.export()
        self.report["order"]["stage"] = "full"
        self.review["checks"]["replay"] = False
        with self.assertRaises(ValueError):
            self.export()
        self.review["checks"]["replay"] = True
        self.graph["coverage"]["profiles"] = 2
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.out.exists())

    def test_mixed_source(self):
        self.graph["scope"]["version"] = "different"
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.out.exists())

    def test_scoped_support(self):
        doc = dict(provenance=dict(source_conflicts=[], unresolved={}, pending={"S3": "review"},
                                   removed_support={"H1": ["S2"]}),
                   groups=dict(reasons=dict(view=dict(disagreements={"H2": ["role"]}),
                                            value=dict(whole={"H1": dict(points=["S1", "S2", "S3"]),
                                                              "H2": dict(points=["S2"])}))),
                   identity=dict(self.graph["scope"], sku="unit"), source_sha256="x")
        sku = self.src / "sku-unit.json"
        write_state(sku, doc)
        manifest = self.src / "intake.json"
        write_state(manifest, dict(order=dict(run_id="r"), scope=self.graph["scope"],
                                   accepted=dict(unit=dict(sha256=digest(sku)))))
        self.graph["assets"]["intake"] = dict(run="r", sha256=digest(manifest))
        self.graph["products"]["unit"]["source"] = "x"
        rows = pack.scope_products(self.graph, manifest)
        self.assertEqual(rows["unit"]["decision_support"], {"H1": ["S1"]})
        self.graph["products"]["unit"]["source"] = "y"
        with self.assertRaises(ValueError):
            pack.scope_products(self.graph, manifest)
        doc["provenance"]["unresolved"] = {"unknown": True}
        self.assertEqual(pack.decision_support(doc), {})
