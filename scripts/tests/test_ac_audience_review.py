import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import ac_audience_review as review


class AudienceReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "source.csv"
        self.lexicon = self.root / "words.json"
        self.taxonomy = self.root / "groups.json"
        self.first = self.root / "evidence.json"
        self.final = self.root / "candidates.json"
        review.write_json(self.lexicon, {"对象": ["租户", "长租户"], "关注": ["节电", "租户需求"]})
        review.write_json(self.taxonomy, [{"code": "G1", "terms": {"对象": ["长租户", "租户"]}},
                                          {"code": "P1", "terms": {"关注": ["节电"]}}])

    def source_file(self, texts):
        with self.source.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["型号编码", "期次", "原表行ID", "品牌", "型号", *review.SLOT_FIELDS, "其他卖点"])
            for sku, row_id, words in texts:
                writer.writerow([sku, "2026-10", row_id, "甲", "样例", *words, "长租户"])

    def test_extract_is_per_sku_preserves_roles_and_missing(self):
        self.source_file([("AC1", "8", ["长租户重视节电"] * 3), ("AC2", "9", ["", "-", ""])])
        first, missing = review.extract(self.source, self.lexicon, "2026-10")["rows"]
        self.assertEqual(first["evidence_id"], "model_point_comparison:8:slot3")
        self.assertEqual(first["source_state"], "single_text")
        self.assertEqual(len(first["statements"]), 1)
        statement = first["statements"][0]
        self.assertEqual(len(statement["fields"]), 3)
        self.assertEqual([(s["role"], statement["raw"][s["start"]:s["end"]]) for s in statement["spans"]],
                         [("对象", "长租户"), ("关注", "节电")])
        self.assertNotIn("code", statement["spans"][0])
        self.assertEqual(missing["source_state"], "missing")
        self.assertEqual(missing["statements"], [])

    def test_deduplicated_members_and_repeatable_cli(self):
        self.source_file([("AC1", "1", ["长租户和租户", "租户重视节电", "节电"]),
                          ("AC2", "2", ["节电"] * 3)])
        args = [sys.executable, str(SCRIPTS / "ac_audience_review.py")]
        subprocess.run([*args, "extract", "--source", self.source, "--lexicon", self.lexicon,
                        "--period", "2026-10", "--out", self.first], check=True)
        stage_two = [*args, "consolidate", "--extraction", self.first, "--taxonomy", self.taxonomy,
                     "--out", self.final]
        subprocess.run(stage_two, check=True)
        content = self.final.read_bytes()
        actual = json.loads(content)
        self.assertEqual([g["sku_count"] for g in actual["groups"]], [1, 2])
        self.assertEqual(actual["groups"][0]["sku_count_by_role"], {"对象": 1})
        self.assertEqual(actual["members"][0]["source_state"], "multiple_texts")
        self.assertEqual(actual["review_status"], "pending")
        self.assertEqual(len(actual["members"]), 3)
        subprocess.run(stage_two, check=True)
        self.assertEqual(content, self.final.read_bytes())

    def test_invalid_source_and_batch(self):
        self.source_file([("AC1", "1", [""] * 3), ("AC1", "2", [""] * 3)])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            review.extract(self.source, self.lexicon, "2026-10")
        with self.assertRaisesRegex(ValueError, "period"):
            review.extract(self.source, self.lexicon, "2026-11")
        with self.assertRaisesRegex(ValueError, "YYYY-MM"):
            review.extract(self.source, self.lexicon, "2026-13")
        self.source_file([])
        with self.assertRaisesRegex(ValueError, "Empty input"):
            review.extract(self.source, self.lexicon, "2026-10")

    def test_offsets_and_unmapped_terms(self):
        self.source_file([("AC1", "1", ["长租户重视节电"] * 3)])
        data = review.extract(self.source, self.lexicon, "2026-10")
        review.write_json(self.first, data)
        review.write_json(self.taxonomy, [{"code": "P1", "terms": {"关注": ["节电"]}}])
        actual = review.consolidate(self.first, self.taxonomy)
        self.assertEqual(actual["unmapped"], [{"role": "对象", "term": "长租户", "mentions": 1}])
        data["rows"][0]["statements"][0]["spans"][0]["end"] = 1
        review.write_json(self.first, data)
        with self.assertRaisesRegex(ValueError, "offset"):
            review.consolidate(self.first, self.taxonomy)
