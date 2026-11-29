import csv
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from ac_audience_review import digest, write_json
from audit_ac_dimensions import LEVELS, SLOTS, audit


class IndependentCoverageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source, self.members, self.defs, self.rules = (
            root / name for name in ("source.csv", "members.json", "defs.json", "rules.json"))
        fields = ["型号编码", "期次", "原表行ID", "品牌", "型号", "目标人群标签"]
        fields.extend(prefix + suffix for prefix in SLOTS.values() for suffix in ("标题", "说明"))
        with self.source.open("w", encoding="utf-8-sig", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=fields)
            writer.writeheader()
            for i, (target, claim) in enumerate((("卧室用户，重视省电", "节能"), ("租客", "小字屏"), ("", "不适合卧室，支持睡眠曲线"))):
                writer.writerow({"型号编码": f"AC{i}", "期次": "2026-10", "原表行ID": i,
                                 "品牌": "示例", "型号": f"M{i}", "目标人群标签": target, "商详TOP1说明": claim})
        write_json(self.defs, [{"code": "tenant", "facet": "使用方", "label": "租住人群"}])
        self.batch = {"category_code": "AC", "project_id": "test", "period": "2026-10",
                      "source_file_id": digest(self.source), "dictionary_sha256": digest(self.defs),
                      "rows": [{"sku": f"AC{i}", "memberships": []} for i in range(3)]}
        self.batch["rows"][1]["memberships"] = [{"code": "tenant", "evidence": [
            {"statement": 0, "start": 0, "end": 2, "quote": "租客"}]}]
        write_json(self.members, self.batch)
        write_json(self.rules, [
            {"dimension": "场景", "label": "卧室使用", "scope": "both", "pattern": "卧室"},
            {"dimension": "场景", "label": "睡觉时使用", "scope": "infer_claims", "pattern": "睡眠曲线"},
            {"dimension": "关注点", "label": "用电成本", "scope": "target", "pattern": "省电"}])

    def run_audit(self):
        return audit(self.source, self.members, self.defs, self.rules)

    def test_independent_denominators_and_traceable_inference(self):
        result = self.run_audit()
        self.assertEqual(result["sku_count"], 3)
        for counts in result["counts"].values():
            self.assertEqual(sum(counts.values()), 3)
        self.assertEqual(result["counts"]["场景"], dict(zip(LEVELS, [1, 0, 1, 1])))
        self.assertEqual(result["counts"]["关注点"], dict(zip(LEVELS, [1, 0, 0, 2])))
        self.assertEqual(result["counts"]["客群"], dict(zip(LEVELS, [1, 0, 0, 2])))
        self.assertEqual(result["rows"][0]["dimensions"]["客群"]["best_evidence"], "证据不足")
        scenario = result["rows"][2]["dimensions"]["场景"]["by_level"]
        self.assertEqual(list(scenario), ["原文推导"])
        hit, = scenario["原文推导"]
        self.assertEqual(hit["original"][hit["start"]:hit["end"]], "睡眠曲线")
        self.assertEqual(hit["evidence_id"], "model_point_comparison:2:slot4")

    def test_claim_cannot_establish_explicit_user_preference(self):
        write_json(self.rules, [{"dimension": "关注点", "scope": "both", "label": "成本", "pattern": "节能"}])
        with self.assertRaisesRegex(ValueError, "claim"):
            self.run_audit()

    def test_snapshot_drift_duplicate_key_and_evidence_corruption(self):
        original = self.batch["source_file_id"]
        self.batch["source_file_id"] = "changed"
        write_json(self.members, self.batch)
        with self.assertRaisesRegex(ValueError, "hash"):
            self.run_audit()
        self.batch["source_file_id"] = original
        self.batch["rows"].append(self.batch["rows"][0])
        write_json(self.members, self.batch)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.run_audit()
        self.batch["rows"].pop()
        self.batch["rows"][1]["memberships"][0]["evidence"][0]["end"] = 1
        write_json(self.members, self.batch)
        with self.assertRaisesRegex(ValueError, "Untraceable"):
            self.run_audit()
