import csv
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from ac_audience_review import write_json
from ac_audience_segments import build_segments
from audit_ac_dimensions import SLOTS


class SegmentCoverageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.source = Path(temp.name) / "source.csv"
        self.rules = Path(temp.name) / "rules.json"
        write_json(self.rules, [
            {"code": "quiet", "label": "喜静派", "label_note": "偏好安静休息的用户", "reason": "需要安静，有低噪设计",
             "pairs": [{"target": "安静", "claim": "低噪"}]},
            {"code": "shop", "label": "商铺采购", "reason": "明确经营场所，有场所适配",
             "explicit_context": True, "pairs": [{"target": "商铺", "claim": "远送风"}]},
            {"code": "rare", "label": "其他具体对象", "reason": "具体对象，有具体设计",
             "explicit_context": True, "pairs": [{"target": "稀有人群", "claim": "少见配置"}]}])

    def batch(self, targets):
        columns = ["型号编码", "原表行ID", "期次", "品牌", "型号", "目标人群标签"]
        columns += [v + suffix for v in SLOTS.values() for suffix in ("标题", "说明")]
        with self.source.open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.DictWriter(stream, fieldnames=columns)
            writer.writeheader()
            for i, target in enumerate(targets):
                writer.writerow({"型号编码": f"AC{i}", "原表行ID": str(i), "期次": "2026-10",
                                 "品牌": "示例", "型号": str(i), "目标人群说明": target,
                                 "核心定位标题": "低噪", "差异化定位标题": "远送风和少见配置"})

    def test_union_after_threshold_and_unique_assignment(self):
        self.batch(["安静、商铺、稀有人群"] * 9 + ["安静、商铺", "安静"])
        result = build_segments(self.source, self.rules, "2026-10", expected_skus=11)
        self.assertEqual(result["covered_skus"], 11)
        sizes = {s["code"]: (s["sku_count"], s["display_count"]) for s in result["segments"]}
        self.assertEqual(sizes, {"quiet": (11, 1), "shop": (10, 10)})
        quiet, shop = result["segments"]
        self.assertEqual((quiet["label"], quiet["label_note"]), ("喜静派", "偏好安静休息的用户"))
        self.assertNotIn("label_note", shop)
        self.assertEqual(result["uncovered_skus"], [])
        self.assertEqual(sum(n[1] for n in sizes.values()), result["sku_count"])
        for row in result["rows"]:
            self.assertEqual(row["display_code"], row["memberships"][0]["code"])
            self.assertTrue(all(m["code"] in sizes for m in row["memberships"]))

    def test_uncovered_remains_visible_and_input_size_is_checked(self):
        self.batch(["安静"] * 10 + ["稀有人群", "家庭用户"])
        result = build_segments(self.source, self.rules, "2026-10")
        self.assertEqual(result["covered_skus"], 10)
        self.assertEqual(result["uncovered_skus"], ["AC10", "AC11"])
        with self.assertRaisesRegex(ValueError, "input size"):
            build_segments(self.source, self.rules, "2026-10", expected_skus=14)
        with self.assertRaisesRegex(ValueError, "threshold"):
            build_segments(self.source, self.rules, "2026-10", min_skus=0)
