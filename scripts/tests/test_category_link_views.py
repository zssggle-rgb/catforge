import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "category_graph"))
from category_link_views import build
from graph_material import prepare, sha, write_lines
from review_category_graph import link, review


class CategoryLinkViewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.material, self.review, self.links, self.decisions, self.out = (
            root / name for name in ["material", "review", "links", "decisions", "out"])
        scope = dict(project_id="p", category_code="X", period="2026-10")
        facts = [dict(**scope, source="claims", raw_row_id=i, sku=f"S{i}", brand="B", model=f"M{i}", trades=[],
                      slots=[dict(slot=1, title=t, tag=None, description=None)])
                 for i, t in enumerate(["静音铰链", "整机运行安静", "30分贝静音", "尺寸"], 1)]
        write_lines(root / "facts", facts)
        write_lines(root / "prices", [])
        prepare(root / "facts", root / "prices", self.material)
        self.ref = dict(evidence_id="claims:3:slot1", field="title", quote="30分贝静音")
        catalog = dict(**scope, dimension="sellpoint", version="v1", items=[
            dict(code="quiet", name="低噪运行", definition="运行声级", exclude="铰链",
                 examples=[self.ref], rules=[dict(role="claim", field="title", all=["静音"])])])
        (root / "catalog").write_text(json.dumps(catalog))
        reviewed = review(root / "catalog", self.material, self.review)
        self.ledger = {k: reviewed[k] for k in (*scope, "dimension", "version", "material_sha256", "catalog_sha256")}
        (root / "approval").write_text(json.dumps(dict(**self.ledger, decision="approved",
                                                     confirmed_by="fixture", confirmation_ref="test")))
        link(self.review, self.material, root / "approval", self.links)
        self.ledger["links_sha256"] = sha(self.links / "manifest.json")
        self.ledger["decisions"] = [
            dict(evidence_id="claims:1:slot1", sku="S1", item_code="quiet", action="remove",
                 field="title", quote="静音铰链", reason="开合部件"),
            dict(evidence_id="claims:2:slot1", sku="S2", item_code="quiet", action="add",
                 field="title", quote="整机运行安静", reason="运行噪声"),
            dict(**self.ref, sku="S3", item_code="quiet", action="verify", reason="有声级")]

    def run_batch(self):
        self.decisions.write_text(json.dumps(self.ledger))
        return build(self.material, self.review, self.links, self.decisions, self.out)

    def test_forward_inverse_ledger_and_unmatched(self):
        self.ledger["decisions"][0]["action"] = "hold"
        result = self.run_batch()
        self.assertEqual(result, self.run_batch())
        self.assertEqual((result["skus"], result["covered_skus"], result["sku_item_pairs"],
                          result["matched_statements"], result["unmatched_statements"]), (4, 2, 2, 2, 2))
        for filename, expected in [("通用项反查型号.tsv", ["S2", "S3"]), ("待判原文.tsv", ["S1", "S4"]),
                                   ("逐款画像.tsv", ["S2", "S3"])]:
            with (self.out / filename).open(encoding="utf-8-sig") as stream:
                self.assertEqual([r["SKU"] for r in csv.DictReader(stream, delimiter="\t")], expected)

    def test_last_claim_removed_then_restored(self):
        original = self.ledger["decisions"]
        self.ledger["decisions"] = [dict(original[n], action="hold") for n in (0, 2)]
        withdrawn = self.run_batch()
        self.assertEqual(withdrawn["sku_item_pairs"], 0)
        for name in ("通用项覆盖.tsv", "通用项反查型号.tsv", "逐款画像.tsv"):
            with (self.out/name).open(encoding="utf-8-sig") as stream:
                self.assertFalse(list(csv.DictReader(stream, delimiter="\t")))
        self.ledger["decisions"] = original
        self.out = self.out.with_name("restored")
        self.assertEqual(self.run_batch()["sku_item_pairs"], 2)

    def test_invalid_corrections_fail_before_output(self):
        row = self.ledger["decisions"][0]
        for override in [dict(sku="S2"), dict(quote="不存在"), dict(action="add"),
                         dict(item_code="new"), dict(reason=""), dict(action="bad")]:
            with self.subTest(override=override):
                self.ledger["decisions"][0] = dict(row, **override)
                with self.assertRaises(ValueError):
                    self.run_batch()
        self.ledger["decisions"][0] = row
        self.ledger["decisions"].append(row)
        with self.assertRaises(ValueError):
            self.run_batch()
        self.assertFalse(self.out.exists())

    def test_stale_batch_or_evidence_is_rejected(self):
        for key in ("period", "links_sha256"):
            with self.subTest(key=key):
                previous = self.ledger[key]
                self.ledger[key] = "stale"
                with self.assertRaises(ValueError):
                    self.run_batch()
                self.ledger[key] = previous
        (self.links / "unmatched.jsonl").write_text("")
        with self.assertRaises(ValueError):
            self.run_batch()
