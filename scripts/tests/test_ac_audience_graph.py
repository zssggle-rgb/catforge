import copy
import csv
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from ac_audience_review import digest, write_json
from export_ac_audience_graph import export_graph


class AudienceGraphTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "batch.json"
        self.claims = self.root / "claims.csv"
        record = {"型号编码": "AC1", "期次": "2026-10", "原表行ID": "12", "目标人群标签": "",
                  "目标人群标题": "", "目标人群说明": "关注空气", "商详TOP1说明": "关注空气"}
        with self.claims.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(record))
            writer.writeheader()
            writer.writerow(record)
        self.out = self.root / "graph"
        segment = {"code": "AC-SEG-AIR", "label": "洁净用户", "label_note": "看重空气的用户",
                   "definition": "空气洁净", "sku_count": 1, "display_count": 1}
        second = dict(segment, code="AC-SEG-QUIET", label="安静用户", display_count=0)
        target = {"evidence_id": "model_point_comparison:12:slot3", "quote": "关注", "original": "关注空气",
                  "start": 0, "end": 2, "field": "目标人群说明"}
        claim = dict(target, evidence_id="model_point_comparison:12:slot4", field="商详TOP1说明")
        hits = [dict(target, code=g["code"], label=g["label"], claim_evidence=claim) for g in (segment, second)]
        self.batch = {"version": "ac-single-level-audiences-v1", "project_id": "catforge-test",
                      "category_code": "AC", "period": "2026-10", "review_status": "pending", "min_skus": 1,
                      "sku_count": 1, "covered_skus": 1, "uncovered_skus": [], "segments": [segment, second],
                      "source_sha256": digest(self.claims), "rules_sha256": "rules",
                      "rows": [{"sku": "AC1", "brand": "示例", "model": "X", "raw_row_id": "12",
                                "memberships": hits, "display_code": segment["code"]}]}

    def export(self, data, **kwargs):
        write_json(self.source, data)
        return export_graph(self.source, self.claims, self.out, **kwargs)

    def test_review_scope_period_counts_and_native_links(self):
        draft = self.export(self.batch)
        self.assertEqual(draft["review_status"], "pending")
        result = self.export(self.batch, review_ref="test review")
        self.assertEqual(result["membership_count"], 2)
        self.assertEqual(result, self.export(self.batch, review_ref="test review"))
        self.assertEqual(len(result["pages"]), 6)
        for g in result["segments"].values():
            body = (self.out / "pages" / (g["snapshot"] + ".md")).read_text()
            for dest in (g["definition"], result["index"], "sources/ac-sku-ac1",
                         "sources/ac-claim-2026-10-ac1-slot3", "sources/ac-claim-2026-10-ac1-slot4"):
                self.assertIn("[[" + dest + "]]", body)
            self.assertIn("accepted_for_test", body)
        with self.assertRaisesRegex(ValueError, "row mismatch"):
            self.export(dict(self.batch, period="2026-11"))

    def test_bad_counts_keys_and_evidence_are_rejected(self):
        for bad in ("count", "pair", "foreign_evidence", "offset"):
            data = copy.deepcopy(self.batch)
            hit = data["rows"][0]["memberships"][0]
            if bad == "count":
                data["segments"][0]["sku_count"] = 99
            elif bad == "pair":
                data["rows"][0]["memberships"].append(hit)
            elif bad == "foreign_evidence":
                hit["claim_evidence"]["evidence_id"] = "model_point_comparison:999:slot4"
            else:
                hit["start"] = 1
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.export(data)
