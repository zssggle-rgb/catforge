import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
from ac_audience_review import digest, write_json
from ac_audience_support import evaluate_support, read_support_rules, write_additional_candidates
from export_ac_audience_graph import export_graph


class SupportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = self.root / "rules.json"
        self.segment = "AC-SEG-ROOM"
        self.rules = [{"code": "coverage", "label": "两厅覆盖", "target": "客餐厅", "claim": "远距|一机吹两厅",
                       "specific": "一机吹两厅"},
                      {"code": "quiet", "label": "降低噪音", "target": "低噪", "claim": "静音|低噪"},
                      {"code": "fresh", "label": "换新风", "target": "新风", "claim": "引入室外空气"}]
        self.raw = {"期次": "2026-10", "型号编码": "AC123", "原表行ID": "11", "目标人群标签": "客餐厅低噪用户",
                    "目标人群说明": "", "目标人群标题": "", "核心定位标题": "远距送风",
                    "商详TOP1标题": "一机吹两厅", "商详TOP1说明": "一机吹两厅，兼顾洁净。",
                    "商详TOP2标题": "静音风机", "商详TOP3标题": "引入室外空气",
                    "差异化定位标题": "不支持远距送风"}

    def evaluate(self):
        write_json(self.config, {self.segment: self.rules})
        return evaluate_support(self.raw, read_support_rules(self.config, {self.segment})[self.segment])

    def test_many_distinct_promises_and_one_source_per_slot(self):
        actual = self.evaluate()
        self.assertEqual([p["code"] for p in actual], ["coverage", "quiet"])
        self.assertEqual(actual[0]["primary"]["slot"], 4)
        self.assertEqual([s["slot"] for s in actual[0]["other_sources"]], [1])
        for promise in actual:
            for s in [promise["target"], promise["primary"], *promise["other_sources"]]:
                self.assertEqual(self.raw[s["field"]][s["start"]:s["end"]], s["quote"])

    def test_negation_echo_missing_and_concrete_basis(self):
        self.raw["目标人群标签"] = "客餐厅用户"
        self.rules[0]["basis"] = "实际覆盖"
        self.assertEqual(self.evaluate(), [])
        self.raw["商详TOP1说明"] = "实际覆盖客餐厅"
        self.assertEqual(len(self.evaluate()), 1)
        self.raw["目标人群标签"] = "不适用客餐厅"
        self.assertEqual(self.evaluate(), [])
        self.raw["目标人群标签"] = "客餐厅用户远距"
        self.raw["核心定位标题"] = self.raw["目标人群标签"]
        self.raw["商详TOP1标题"] = self.raw["商详TOP1说明"] = "-"
        self.rules[0].pop("basis")
        self.assertEqual(self.evaluate(), [])

    def test_exclusions_fallback_and_invalid_config(self):
        self.rules[0]["fallback"] = True
        self.assertEqual([p["code"] for p in self.evaluate()], ["quiet"])
        self.rules[1]["exclude_title"] = "风机"
        self.assertEqual([p["code"] for p in self.evaluate()], ["coverage"])
        self.rules[0]["exclude"] = "一机吹两厅"
        self.assertEqual(self.evaluate()[0]["primary"]["slot"], 1)
        with self.assertRaises(ValueError):
            read_support_rules(self.config, {"another"})
        self.rules.append(dict(self.rules[0]))
        with self.assertRaises(ValueError):
            self.evaluate()

    def test_export_retains_target_and_flags_unproven_membership(self):
        raws = [self.raw, dict(self.raw, 型号编码="AC456", 原表行ID="12", 目标人群标签="其他用户")]
        claims = self.root / "claims.csv"
        with claims.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(self.raw))
            writer.writeheader()
            writer.writerows(raws)
        rows = []
        for raw in raws:
            def span(slot, field, n):
                return {"evidence_id": f"model_point_comparison:{raw['原表行ID']}:slot{slot}", "field": field,
                        "original": raw[field], "start": 0, "end": n, "quote": raw[field][:n]}
            hit = dict(span(3, "目标人群标签", 2), code=self.segment, label="空间用户",
                       claim_evidence=span(1, "核心定位标题", 2))
            rows.append({"sku": raw["型号编码"], "brand": "样例", "model": "样例型号", "raw_row_id": raw["原表行ID"],
                         "memberships": [hit], "display_code": self.segment})
        group = {"code": self.segment, "label": "空间用户", "label_note": "空间", "definition": "覆盖",
                 "sku_count": 2, "display_count": 2}
        batch = {"version": "ac-single-level-audiences-v1", "project_id": "catforge-test", "category_code": "AC",
                 "period": "2026-10", "review_status": "pending", "min_skus": 1, "sku_count": 2, "covered_skus": 2,
                 "uncovered_skus": [], "segments": [group], "source_sha256": digest(claims), "rules_sha256": "test",
                 "rows": rows}
        src, out = self.root / "batch.json", self.root / "out"
        write_json(src, batch)
        self.evaluate()
        result = export_graph(src, claims, out, support_rules=self.config)
        summary = result["support_summary"]
        self.assertEqual((summary["supported"], summary["promises"], summary["review_only_sku"]), (1, 2, ["AC456"]))
        details = json.loads((out / "support.json").read_text())
        self.assertEqual(details["support_rules_sha256"], digest(self.config))
        body = (out / "pages" / (result["segments"][self.segment]["snapshot"] + ".md")).read_text()
        self.assertIn("ac123-slot4", body)
        self.assertIn("ac456-slot3", body)
        self.assertNotIn("ac456-slot1", body)
        self.assertEqual(len(list(csv.reader((out / "逐款客群与卖点.csv").read_text(encoding="utf-8-sig").splitlines()))), 4)

    def test_scan_outside_confirmed_memberships_uses_both_sources(self):
        self.evaluate()
        policy = read_support_rules(self.config, {self.segment})
        definitions = self.root / "definitions.json"
        write_json(definitions, [{"code": self.segment, "label": "空间用户", "reason": "客餐厅",
                                  "pairs": [{"target": "客餐厅", "claim": "一机吹两厅"}]}])
        a = dict(self.raw, 品牌="示例", 型号="A")
        b = dict(a, 目标人群标签="未指明", 型号="B")
        write_additional_candidates(self.root, {"AC1": a, "AC2": a, "AC3": b},
                                    {"AC1": [self.segment], "AC2": [], "AC3": []}, policy, definitions, {})
        data = json.loads((self.root / "归属外候选.json").read_text())
        self.assertEqual(data["checked_pairs"], 2)
        self.assertEqual([r["sku"] for r in data["rows"]], ["AC2"])
        self.assertEqual(data["review_status"], "pending")
