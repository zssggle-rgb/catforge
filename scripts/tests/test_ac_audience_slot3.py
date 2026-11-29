import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ac_audience_review import write_json
from ac_audience_slot3 import rebuild_memberships
from export_ac_audience_graph import export_graph


class Slot3MembershipTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source, self.rules, self.baseline = (self.root / n for n in ("source.csv", "rules.json", "old.json"))
        self.room, self.cost = "AC-SEG-ROOM", "AC-SEG-COST"
        self.defs = [{"code": code, "label": name, "label_note": name, "definition": name, "patterns": [pattern]}
                     for code, name, pattern in [(self.room, "空间用户", "大客厅"), (self.cost, "节能用户", "电费")]]
        write_json(self.rules, self.defs)
        self.old = {"period": "2026-10", "index": "analysis/ac-audiences-2026-10", "sku_count": 3,
                    "membership_count": 2, "skus": {"AC1": [self.cost], "AC2": [self.room], "AC3": []},
                    "segments": {r["code"]: {"label": r["label"], "sku_count": 1} for r in self.defs}}
        write_json(self.baseline, self.old)
        self.rows = [{"期次": "2026-10", "原表行ID": str(i), "型号编码": f"AC{i}", "品牌": "示例", "型号": f"X{i}",
                      "目标人群标签": t, "目标人群标题": t, "目标人群说明": "", "商详TOP1说明": claim}
                     for i, t, claim in [(1, "大客厅，关注电费", "节能模式"), (2, "不面向大客厅", "大客厅"),
                                          (3, "", "适合重视电费的家庭")]]

    def run_batch(self):
        with self.source.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(self.rows[0]))
            writer.writeheader()
            writer.writerows(self.rows)
        return rebuild_memberships(self.source, self.rules, self.baseline)

    def test_target_only_memberships_offsets_delta_and_reordering(self):
        data = self.run_batch()
        self.assertEqual(data["uncovered_skus"], ["AC2", "AC3"])
        self.assertEqual(data["changes"][self.room], {"old": 1, "new": 1, "added": ["AC1"], "removed": ["AC2"]})
        hits = data["rows"][0]["memberships"]
        self.assertEqual([h["code"] for h in hits], [self.room, self.cost])
        for h in hits:
            self.assertEqual(h["original"][h["start"]:h["end"]], h["quote"])
            self.assertEqual(h["evidence_id"], "model_point_comparison:1:slot3")
            self.assertNotIn("claim_evidence", h)
        for row in self.rows:
            row.pop("商详TOP1说明")
        self.rows.reverse()
        without_claim_columns = self.run_batch()
        for key in ("rows", "changes", "slot3_sha256", "segments"):
            self.assertEqual(data[key], without_claim_columns[key])

    def test_graph_separates_edges_and_retains_no_support(self):
        data = self.run_batch()
        inp, support, out = (self.root / n for n in ("membership.json", "support.json", "graph"))
        write_json(inp, data)
        write_json(support, {r["code"]: [{"code": "promise", "label": "厂家承诺", "target": r["patterns"][0],
                                         "claim": "节能模式"}] for r in self.defs})
        # The room group has a target but no direct promise.
        config = json.loads(support.read_text())
        config[self.room][0]["claim"] = "双厅覆盖"
        write_json(support, config)
        result = export_graph(inp, self.source, out, support_rules=support)
        self.assertEqual(result["membership_count"], 2)
        self.assertEqual(result["support_summary"]["supported"], 1)
        self.assertEqual(result["support_summary"]["sku"], 3)
        for code in (self.room, self.cost):
            g = result["segments"][code]
            member_page = (out / "pages" / (g["snapshot"] + ".md")).read_text()
            support_page = (out / "pages" / (g["support"] + ".md")).read_text()
            self.assertIn("sources/ac-sku-ac1", member_page)
            self.assertIn("ac1-slot3", member_page)
            self.assertNotIn("ac1-slot4", member_page)
            self.assertEqual("ac1-slot4" in support_page, code == self.cost)
            self.assertEqual("尚未匹配到直接卖点" in member_page, code == self.room)
        with (out / "客群归属变动明细.csv").open(encoding="utf-8-sig") as stream:
            delta = list(csv.DictReader(stream))
        self.assertEqual([(r["变化"], r["SKU"]) for r in delta], [("新增", "AC1"), ("移出", "AC2")])
        self.assertEqual(delta[1]["slot3 归属原文"], "不面向大客厅")

        catalog, edges, alignment = (self.root / n for n in ("catalog.tsv", "edges.csv", "alignment.json"))
        catalog.write_text("编码\t卖点大类\t具体卖点\nenergy\t能效\t用电\n", encoding="utf-8")
        edge = dict(project_id=data["project_id"], category_code="AC", 期次=data["period"],
                    source_file_id="sha256:" + data["source_sha256"], version="test-v1", 型号编码="AC1",
                    raw_row_id="1", 槽位="slot4", evidence_id="model_point_comparison:1:slot4",
                    大类编码="energy", 卖点大类="能效", 具体卖点="用电")
        with edges.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=edge.keys())
            writer.writeheader()
            writer.writerow(edge)
        write_json(alignment, {"promises": {self.cost: {"promise": {"用电": ""}}, self.room: {"promise": {}}},
                               "quote_supplements": {}})
        named = export_graph(inp, self.source, out, support_rules=support, claim_catalog=catalog,
                             claim_relations=edges, claim_alignment=alignment)
        self.assertEqual(named["skus"], result["skus"])
        self.assertEqual(named["support_summary"]["named_promises"], {"同槽已归类": 1})
        slug = named["segments"][self.cost]["support"]
        self.assertIn("能效／用电", (out / "pages" / (slug + ".md")).read_text())
        with self.assertRaisesRegex(ValueError, "requires the catalog"):
            export_graph(inp, self.source, out, support_rules=support, claim_catalog=catalog)

    def test_rejects_different_cohort_rules_and_blank_regex(self):
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, "cohorts differ"):
            self.run_batch()
        write_json(self.rules, self.defs[:1])
        with self.assertRaisesRegex(ValueError, "approved segment codes"):
            self.run_batch()
        self.defs[0]["patterns"] = [".*"]
        write_json(self.rules, self.defs)
        with self.assertRaisesRegex(ValueError, "Empty slot3"):
            self.run_batch()
