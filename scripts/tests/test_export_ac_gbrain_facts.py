import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import export_ac_gbrain_facts as facts


class AcFactExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.params = dict.fromkeys(facts.PARAMETERS, "")
        self.params.update(model_code="AC123", model_name="样例机", brand_name="样例牌", ai_wifi="-")
        self.claim = dict(型号编码="AC123", 期次="2026-10", 原表行ID="72", 品牌="样例牌",
                          分类="空调", 原表更新时间="2026-11-26", 目标用户标题="仅供待审的原文")
        for name in facts.SLOTS.values():
            for suffix in ("标签", "标题", "说明"):
                self.claim[name + suffix] = ""
        self.claim["商详TOP1标题"] = "原文 [[示例]] 和 ` 号"
        self.market = dict(型号编码="AC123", 交易月份="2026-10", 商详原表行ID="72",
                           专业电商销量台="", 专业电商销额元="", 平台电商销量台="2",
                           平台电商销额元="10.01", 两渠道销量台="2", 两渠道销额元="10.01",
                           两渠道成交均价元="5.01")

    def csv_file(self, name, *rows):
        path = self.root / (name + ".csv")
        with path.open("w", encoding="utf-8-sig", newline="") as output:
            writer = csv.DictWriter(output, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        return path

    def inputs(self):
        return (self.csv_file("params", self.params), self.csv_file("claims", self.claim),
                self.csv_file("market", self.market))

    def build(self):
        return facts.build(*self.inputs(), "2026-10")

    def test_records_preserve_source_values_and_omit_unreviewed_classifications(self):
        pages, manifest = self.build()
        snapshot = pages[manifest["snapshots"]["AC123"]]
        raw = json.loads(snapshot.split("```json\n")[1].split("\n```")[0])
        self.assertEqual(raw["parameter_record"]["raw"]["ai_wifi"], "-")
        self.assertEqual(raw["manufacturer_statements"]["slots"][0]["title"], self.claim["商详TOP1标题"])
        self.assertEqual(raw["manufacturer_statements"]["slots"][0]["evidence_id"],
                         "model_point_comparison:72:slot4")
        self.assertEqual(len(raw["sales_record"]["by_channel"]), 1)
        self.assertNotIn("仅供待审的原文", "".join(pages.values()))
        self.assertEqual(manifest["counts"], {"manufacturer_statements": 1, "channel_observations": 1})
        self.assertTrue(all(a in pages and b in pages for a, b in manifest["links"]))

    def test_conflicting_sku_source_and_period(self):
        self.params["model_code"] = "AC124"
        with self.assertRaisesRegex(ValueError, "SKU sets"):
            self.build()
        self.params["model_code"] = "AC123"
        self.market["商详原表行ID"] = "73"
        with self.assertRaisesRegex(ValueError, "source"):
            self.build()
        with self.assertRaisesRegex(ValueError, "YYYY-MM"):
            facts.build(*self.inputs(), "2026-13")

    def test_duplicate_source_rows(self):
        path = self.csv_file("two", self.params, self.params)
        with self.assertRaisesRegex(ValueError, "duplicate SKU"):
            facts.read_unique(path, "model_code")

    def test_unknown_brand_and_missing_evidence_id(self):
        self.params["brand_name"] = "-"
        pages, _ = self.build()
        self.assertFalse(any(slug.startswith("sources/ac-brand-") for slug in pages))
        self.claim["原表行ID"] = self.market["商详原表行ID"] = ""
        with self.assertRaisesRegex(ValueError, "source"):
            self.build()

    def test_channel_amounts_and_partial_observation(self):
        self.market["两渠道销额元"] = "12"
        with self.assertRaisesRegex(ValueError, "reconciliation"):
            self.build()
        self.market["平台电商销量台"] = ""
        with self.assertRaisesRegex(ValueError, "Partial quantity"):
            self.build()

    def test_command_is_repeatable_and_refuses_mixed_output(self):
        param, claim, market = self.inputs()
        output = self.root / "export"
        args = [sys.executable, str(SCRIPTS / "export_ac_gbrain_facts.py"), "--parameters", str(param),
                "--claims", str(claim), "--market", str(market), "--period", "2026-10", "--out", str(output)]
        subprocess.run(args, check=True, capture_output=True)
        first = (output / "manifest.json").read_bytes()
        subprocess.run(args, check=True, capture_output=True)
        self.assertEqual((output / "manifest.json").read_bytes(), first)
        extra = output / "pages" / "other.md"
        extra.write_text("preserve me", encoding="utf8")
        result = subprocess.run(args, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("other pages", result.stderr)
        self.assertEqual(extra.read_text(), "preserve me")
