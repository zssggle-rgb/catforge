import csv
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ac_audience_claim_names import ClaimNames, claim_names, naming_status
from ac_audience_claim_graph import GraphClaimNames, graph_support_names, graph_support_status
from ac_audience_review import digest, write_json
from export_ac_audience_graph import page
from ac_audience_support import write_support_reports


class ClaimNameTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.catalog, self.edges, self.mapping = [self.out / n for n in ("catalog", "edges", "policy")]
        self.catalog.write_text("编码\t卖点大类\t具体卖点\na\t风\t换气\nb\t光\t柔光\n", encoding="utf-8")
        self.batch = dict(project_id="test", category_code="AC", period="2026-10", source_sha256="source")
        self.rules = {"G": [SimpleNamespace(code="vent")]}
        self.config = {"promises": {"G": {"vent": {"换气": ""}}}, "quote_supplements": {"换气": "引入室外空气"},
                       "reject_quote": {"G": {"vent": "^家居新风尚$"}}}
        edge = dict(project_id="test", category_code="AC", 期次="2026-10", source_file_id="sha256:source",
                    raw_row_id="12", 型号编码="AC1", 槽位="slot4", evidence_id="model_point_comparison:12:slot4",
                    version="v1", 大类编码="a", 卖点大类="风", 具体卖点="换气")
        self.rows = [edge, dict(edge, 大类编码="b", 卖点大类="光", 具体卖点="柔光"),
                     dict(edge, 槽位="slot5", evidence_id="model_point_comparison:12:slot5", 大类编码="", 卖点大类="", 具体卖点="")]

    def load(self):
        self.mapping.write_text(json.dumps(self.config))
        with self.edges.open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=self.rows[0].keys())
            writer.writeheader()
            writer.writerows(self.rows)
        return ClaimNames(self.catalog, self.edges, self.mapping, self.batch, self.rules)

    def test_same_slot_scoped_names_cues_and_pending(self):
        names = self.load()
        new_hit = lambda slot, quote: dict(evidence_id=f"model_point_comparison:12:slot{slot}", slot=slot, quote=quote)
        hits = [new_hit(4, "新风换气"), new_hit(5, "引入室外空气"), new_hit(5, "规格未知"), new_hit(4, "家居新风尚")]
        promise = dict(code="vent", label="旧说明", primary=hits[0], other_sources=hits[1:], target={"quote": "空气"})
        names.annotate("AC1", "G", [promise])
        self.assertEqual([claim_names(h) for h in hits],
                         ["风／换气", "风／换气（品类关系待补）", "通用名称待核对", "原引用词义不符"])
        self.assertEqual(naming_status(hits), "同槽已归类")
        self.assertEqual(naming_status([hits[1]]), "原句可归，品类关系待补")
        self.assertEqual(naming_status(hits[2:]), "通用名称待核对")
        self.assertEqual(naming_status([hits[3]]), "原引用词义不符")
        with self.assertRaisesRegex(ValueError, "Missing source slot"):
            names.annotate("AC2", "G", [promise])
        row = dict(sku="AC1", segment_code="G", label="客群", brand="示例", model="M", raw_row_id="12",
                   status="有直接支撑", target_text="注重空气", promises=[promise])
        other = dict(row, sku="AC2", status="仅厂家定位", promises=[])
        summary = write_support_reports(self.out, [row, other], dict(names.audit, period="2026-10", membership_basis="manufacturer_slot3"))
        self.assertEqual(summary["memberships"], 2)
        self.assertEqual(sum(summary["named_sources"].values()), 4)
        with (self.out / "逐款客群与卖点.csv").open(encoding="utf-8-sig") as f:
            lines = list(csv.DictReader(f))
        self.assertEqual([x["通用卖点（主要出处）"] for x in lines], ["风／换气", ""])
        self.assertNotIn(None, lines[1])

    def test_validate_vocabulary_rules_and_source(self):
        for key, value in (("期次", "2026-11"), ("evidence_id", "other"), ("槽位", "slot3"),
                           ("卖点大类", "误名"), ("version", "v2")):
            original = self.rows[0][key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.rows[0][key] = value
                self.load()
            self.rows[0][key] = original
        self.config["promises"]["G"]["vent"] = {"不存在": ""}
        with self.assertRaisesRegex(ValueError, "Unknown claim topic"):
            self.load()

    def test_published_graph_names_survive_unmatched_and_rejected_audience_support(self):
        period = self.batch["period"]
        meta = dict(self.batch, index="analysis/ac-claim-families-" + period, version="v",
                    review_ref="fixture", reviewed_evidence_sha256="reviewed",
                    counts=dict(slots=2, pending_slots=1, topics=2, families=1, topic_slots=2), pages={})

        def add(slug, kind, title, body, **attrs):
            p = self.out / "pages" / (slug + ".md")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(page("analysis", title, dict(self.batch, record_kind=kind, **attrs), body))
            meta["pages"][slug] = digest(p)
            return p

        add("wiki/concepts/ac-claim-family-air", "claim_family_definition", "空气处理", "",
            family_code="air", review_status="approved")
        for code, label in (("vent", "换气"), ("purify", "过滤")):
            add("wiki/concepts/ac-claim-topic-" + code, "claim_topic_definition", label, "",
                family_code="air", topic_code=code, review_status="approved")
            evidence = add(f"analysis/ac-claim-evidence-{period}-{code}-01", "claim_topic_evidence", label,
                           f"- [[sources/ac-claim-{period}-ac1-slot4]] model_point_comparison:12:slot4 · 原文",
                           topic_code=code, review_status="approved_snapshot")
        add("analysis/ac-claim-pending-" + period, "claim_pending_evidence", "待判读",
            f"- [[sources/ac-sku-ac1]] · [[sources/ac-claim-{period}-ac1-slot5]] · model_point_comparison:12:slot5",
            review_status="pending")
        write_json(self.out / "manifest.json", meta)
        write_json(self.mapping, self.config)
        graph = GraphClaimNames(self.out, self.mapping, self.batch)
        def hit(slot, quote):
            return dict(evidence_id=f"model_point_comparison:12:slot{slot}", slot=slot, quote=quote)
        h, rejected, pending = hit(4, "房间换气"), hit(4, "家居新风尚"), hit(5, "引入室外空气")
        graph.annotate("AC1", "G", [dict(code="vent", primary=h, other_sources=[rejected, pending])])
        self.assertEqual({n["topic"] for n in h["claim_topics"]}, {"换气", "过滤"})
        self.assertEqual(graph_support_names(h), "换气")
        self.assertEqual(rejected["claim_topics"], h["claim_topics"])
        self.assertEqual(graph_support_names(rejected), "原引用词义不符")
        self.assertEqual(claim_names(rejected), claim_names(h))
        self.assertEqual(pending["claim_topics"], [])
        self.assertEqual(naming_status([pending]), "图谱原槽位待判读")
        self.assertEqual(graph_support_status([rejected, pending]), "客群支撑待核对")
        with self.assertRaisesRegex(ValueError, "Absent source"):
            graph.annotate("AC2", "G", [dict(code="vent", primary=h, other_sources=[])])
        with self.assertRaisesRegex(ValueError, "source differ"):
            GraphClaimNames(self.out, self.mapping, dict(self.batch, source_sha256="other"))
        evidence.write_text("changed")
        with self.assertRaisesRegex(ValueError, "hash differs"):
            GraphClaimNames(self.out, self.mapping, self.batch)
