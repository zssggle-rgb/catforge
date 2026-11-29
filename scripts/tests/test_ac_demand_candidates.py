"""Exercise candidate definition, deduplication, evidence offsets and unknowns with invented rows."""

import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import ac_demand_candidates as demand


class DemandCandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.csv = self.root / "mock.csv"
        self.statements = self.root / "statements.json"
        self.pack = SCRIPTS / "data" / "ac_demand_candidates_v1.tsv"
        self.rules = demand.definitions(self.pack)
        self.output = self.root / "review"

    def write_rows(self, *rows):
        fields = ["期次", "型号编码", "原表行ID", "型号", "品牌"]
        fields += [p + s for p in [*demand.SLOTS.values(), "目标人群"] for s in ("标签", "标题", "说明")]
        with self.csv.open("w", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, fields)
            writer.writeheader()
            for i, row in enumerate(rows, 1):
                values = dict(期次="2026-10", 型号编码=f"AC0{i}", 原表行ID=str(i), 型号=f"A{i}", 品牌=f"B{i}")
                writer.writerow({**values, **row})

    def collect(self, *rows):
        self.write_rows(*rows)
        demand.collect(self.csv, "2026-10", self.statements)
        return json.loads(self.statements.read_text())["records"]

    def test_same_sku_multiple_tasks_roles_and_repeatability(self):
        sentence = "前句。  断网状态下仍可控制空调，另有安装选项。"
        r, s, unknown = self.collect(
            dict(核心定位说明=sentence, 商详TOP1标题="离线语音控制", 差异化定位说明="离线AI算法省电", 目标人群标题="关注电费"),
            dict(商详TOP1说明="蓝牙智联断网控制", 目标人群说明="只写家庭"),
            dict(目标人群说明="-", 核心定位说明="无"),
        )
        self.assertFalse(unknown["statements"])
        hits = list(demand.matches(r, self.rules))
        evidence = next(h for h in hits if h["code"] == "offline-control" and h["field"] == "核心定位说明")
        self.assertEqual(sentence[evidence["start"]:evidence["end"]], evidence["quote"])
        self.assertEqual(evidence["evidence_id"], "model_point_comparison:1:slot1")
        self.assertIn("offline-save", {h["code"] for h in hits})
        self.assertTrue(all(h["slot"] == 3 for h in hits if h["dimension"] == "关注点"))
        result = demand.propose(self.statements, self.pack, self.output)
        self.assertEqual(result, demand.propose(self.statements, self.pack, self.output))
        self.assertEqual(result["covered"], {"场景": 2, "任务": 2, "关注点": 1})
        with (self.output / "候选定义及数量.csv").open(encoding="utf-8-sig") as stream:
            row = next(r for r in csv.DictReader(stream) if r["候选编码"] == "offline-control")
            self.assertEqual((row["SKU数"], row["品牌数"]), ("2", "2"))
        self.assertEqual(result["files"]["逐款归属.csv"], demand.sha(self.output / "逐款归属.csv"))

    def test_excludes_other_objects_lists_negation_and_unconnected_goals(self):
        rows = self.collect(dict(商详TOP1说明="封闭空间散热差，室内新风。", 商详TOP2标题="不支持离线语音控制",
                                 其余卖点槽位9说明="离线语音风随声动鸿蒙AI省电。", 核心定位说明="省电",
                                 差异化定位说明="睡觉", 商详TOP4说明="低噪"),
                            dict(核心定位说明="新风增氧换气，引入室外鲜氧并排出室内污浊空气，解决密闭空间二氧化碳浓度高导致的憋闷问题"))
        codes = {h["code"] for h in demand.matches(rows[0], self.rules)}
        self.assertIn("outdoor-fit", codes)
        self.assertTrue({"windows", "ventilate", "offline-save", "offline-control", "sleep-quiet", "concern-energy"}.isdisjoint(codes))
        self.assertIn("ventilate", {h["code"] for h in demand.matches(rows[1], self.rules)})

    def test_invalid_contracts(self):
        self.write_rows(dict(), dict(型号编码="AC01"))
        with self.assertRaises(ValueError):
            demand.collect(self.csv, "2026-10", self.statements)
        with self.assertRaises(ValueError):
            demand.collect(self.csv, "2026-13", self.statements)
        self.write_rows()
        with self.assertRaises(ValueError):
            demand.collect(self.csv, "2026-10", self.statements)
        bad_rules = self.root / "invalid.tsv"
        lines = self.pack.read_text().splitlines()
        bad_rules.write_text("\n".join(lines + [lines[1]]) + "\n")
        with self.assertRaises(ValueError):
            demand.definitions(bad_rules)
        bad_rules.write_text(self.pack.read_text().replace("\toffline\n", "\tunknown-scene\n"))
        with self.assertRaises(ValueError):
            demand.definitions(bad_rules)
        self.statements.write_text("{}")
        with self.assertRaises(ValueError):
            demand.propose(self.statements, self.pack, self.output)
