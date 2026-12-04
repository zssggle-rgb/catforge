import csv
import gzip
import io
import json
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "category_graph"))
from competitor_graph import COMPARISONS, EVIDENCE, ROSTER, build
from graph_material import records


class CompetitorGraphTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "graph"
        self.roster = {
            sku: {"model": sku, "brand": sku, "markets": {
                field: {"passed": ["B"] if sku == "A" else []} for field in ["W1", "W2"]
            }, "passed": ["B"] if sku == "A" else []} for sku in "ABC"
        }
        self.manifest = dict(project_id="test", category_code="EXAMPLE", period="2026-10",
                             rule_version="v1", review_status="candidate", confidence="observational",
                             targets=3, pool_skus=3, unique_passed=1, pair_rows=3,
                             states={"通过": 2, "待核": 1})
        reason = {"purchase_matches": {"task": {"label": "安装", "target": [["x", "a", "主打"]],
                                                  "peer": [["y", "b", "主打"]]}}}
        self.passed = dict(目标="A", 对手="B", 战场="W1", 状态="通过", 名次="1", 渠道="线上",
                           目标可比价="100", 对手可比价="110", 可算分="70", 未知分="10",
                           证据=json.dumps(reason))
        self.rows = [self.passed, dict(self.passed, 战场="W2"),
                     dict(self.passed, 目标="B", 对手="A", 状态="待核", 名次="", 证据="")]
        with gzip.open(self.root / EVIDENCE, "wt") as stream:
            stream.write("")

    def prepare(self):
        (self.root / "manifest.json").write_text(json.dumps(self.manifest))
        (self.root / ROSTER).write_text(json.dumps(self.roster))
        with gzip.open(self.root / COMPARISONS, "wt", newline="") as stream:
            table = csv.DictWriter(stream, delimiter="\t", fieldnames=self.passed.keys())
            table.writeheader()
            table.writerows(self.rows)

    def test_multifield_direction_evidence_zero_and_retry(self):
        self.prepare()
        result = build(self.root, self.out)
        self.assertEqual(build(self.root, self.out), result)
        self.assertEqual((result["directed_pairs"], result["without_peers"]), (1, 2))
        self.assertEqual(result["without_candidates"], 1)
        edge, = records(self.out / "competitor_edges.jsonl")
        self.assertEqual((edge["target_sku"], edge["competitor_sku"]), ("A", "B"))
        self.assertEqual(edge["battlefields"]["W2"]["comparison_record"], 2)
        self.assertEqual(edge["battlefields"]["W1"]["purchase_matches"]["task"]["peer"][0][1], "b")
        nodes = {r["sku"]: (r["competitors"], r["competitor_of"])
                 for r in records(self.out / "sku_competitors.jsonl")}
        self.assertEqual(nodes, {"A": (["B"], []), "B": ([], ["A"])})
        self.assertEqual([r["sku"] for r in records(self.out/"无竞品关系统计明细.jsonl")], ["C"])
        self.assertEqual((result["linked_skus"], result["isolated_skus"]), (2, 1))

    def test_reject_invalid_pair_or_missing_evidence_before_publish(self):
        for change in [dict(对手="A"), dict(对手="Z"), dict(战场="W3"), dict(名次="2"),
                       dict(证据='{"purchase_matches":{}}'), dict(战场="W2")]:
            with self.subTest(change=change):
                self.rows[0] = dict(self.passed, **change)
                self.prepare()
                with self.assertRaises(ValueError):
                    build(self.root, self.out)
                self.assertFalse(self.out.exists())

    def test_reject_partial_run_and_inconsistent_roster(self):
        self.manifest["pool_skus"] = 4
        self.prepare()
        with self.assertRaises(ValueError):
            build(self.root, self.out)
        self.manifest["pool_skus"] = 3
        self.roster["A"]["passed"] = []
        self.prepare()
        with self.assertRaises(ValueError):
            build(self.root, self.out)

    def test_reject_missing_comparison(self):
        self.rows.pop()
        self.prepare()
        with self.assertRaises(ValueError):
            build(self.root, self.out)

    def test_cli_missing_batch(self):
        command = Path(__file__).resolve().parents[1] / "category_graph" / "competitor_graph.py"
        message = io.StringIO()
        with patch.object(sys, "argv", [str(command), "--batch", str(self.root), "--out", str(self.out)]):
            with redirect_stderr(message), self.assertRaises(SystemExit) as error:
                runpy.run_path(str(command), run_name="__main__")
        self.assertEqual(error.exception.code, 1)
        self.assertIn("竞品图生成失败", message.getvalue())
        self.assertFalse(self.out.exists())
