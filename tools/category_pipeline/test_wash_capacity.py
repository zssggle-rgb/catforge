import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from run import digest, write_state
from wash_capacity import apply_review


class CapacityReview(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "review.json"
        self.row = dict(model="A1", brand="A", registered="7.00", wash_kg="6.50",
                        image_id=42, image_sha256="e" * 64, mpc_id=1, period="2026-11",
                        evidence="洗涤与脱水分别标为 6.5 公斤")
        scope = dict(project_id="p", category_code="WASHER")
        self.review = dict(scope, schema="wash-capacity-v1", reference="review",
                           review_status="approved", corrections={"a": self.row})
        self.original = {"P.conpacity": dict(raw="7.00", field="conpacity", evidence_id="dim:a:conpacity")}
        doc = dict(identity=dict(sku="a", model="A1", brand="A"),
                   groups=dict(facts=dict(value=dict(parameters=self.original))))
        self.data = dict(scope=scope, market=dict(capacity_field="conpacity"),
                         params={"a": dict(conpacity="7.00")}, originals={"a": doc},
                         registered=dict(products={"a": dict(parameters=self.original)}))

    def anchor(self):
        write_state(self.file, self.review)
        return dict(wash_capacity=dict(path=str(self.file), sha256=digest(self.file)))

    def test_corrects_both_views_keeps_raw_source(self):
        apply_review(self.data, {})
        self.assertEqual(self.data["params"]["a"]["conpacity"], "7.00")
        with patch("wash_capacity.evidence_inputs", side_effect=lambda d, c, m: dict(docs=d, comparison=c)):
            apply_review(self.data, self.anchor())
        expected = dict(field="conpacity", raw="6.50", evidence_id="model_point_comparison_image:42:conpacity")
        self.assertEqual(self.data["params"]["a"]["conpacity"], "6.50")
        self.assertEqual(self.data["comparison"]["products"]["a"]["parameters"]["P.conpacity"], expected)
        facts = self.data["docs"]["a"]["groups"]["facts"]["value"]
        self.assertEqual(facts["parameters"]["P.conpacity"], expected)
        self.assertEqual(self.original["P.conpacity"]["raw"], "7.00")

    def test_refuses_unbound_stale_or_unapproved_readings(self):
        for change in [dict(model="A1B"), dict(brand="B"), dict(registered="9.00"), dict(wash_kg="0.00"),
                       dict(wash_kg="NaN"), dict(image_id=-3), dict(period="2026-13"), dict(image_sha256="")]:
            with self.subTest(change=change), patch.dict(self.row, change), self.assertRaises(ValueError):
                apply_review(self.data, self.anchor())
        for change in [dict(review_status="pending"), dict(category_code="TV"), dict(corrections={"b": self.row})]:
            with self.subTest(change=change), patch.dict(self.review, change), self.assertRaises(ValueError):
                apply_review(self.data, self.anchor())
        anchor = self.anchor()
        self.file.write_text("{}")
        with self.assertRaises(ValueError):
            apply_review(self.data, anchor)
