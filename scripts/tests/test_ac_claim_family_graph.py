"""Deterministic graph tests using invented SKU and claim records."""

import csv
import hashlib
import json
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import export_ac_claim_family_graph as graph
import verify_ac_claim_family_graph as readback


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ClaimGraphTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source, self.rules = self.root / "source.csv", self.root / "rules.tsv"
        self.rules.write_text("编码\t卖点大类\t主题编码\t具体卖点\t证据表达式\n"
                              "energy\t能耗\tsaving\t节电\t省电\n"
                              "wind\t送风\treach\t范围\t远送\n")
        attrs = ["期次", "型号编码", "原表行ID", "型号", "品牌"]
        self.prefixes = [*graph.SLOTS.values(), "目标人群"]
        attrs += [p + k for p in self.prefixes for k in ("标题", "说明", "标签")]
        with self.source.open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=attrs)
            writer.writeheader()
            writer.writerow(dict(期次="2026-10", 型号编码="AC01", 原表行ID="10", 型号="A1", 品牌="甲",
                                 核心定位标题="省电且远送", 差异化定位说明="支持省电。", 商详TOP1标题="不支持省电",
                                 目标人群标题="远送", 其余卖点槽位9标签="远送"))
            writer.writerow(dict(期次="2026-10", 型号编码="AC02", 原表行ID="20", 型号="B1", 品牌="乙",
                                 核心定位说明="远送", 商详TOP1说明="-", 目标人群标题="省电"))
        expected = [
            ["AC01", "10", "slot1", "energy", "节电", "标题", "省电且远送", "省电"],
            ["AC01", "10", "slot1", "wind", "范围", "标题", "省电且远送", "远送"],
            ["AC01", "10", "slot2", "energy", "节电", "说明", "支持省电", "省电"],
            ["AC01", "10", "slot4", "", "", "", "", ""],
            ["AC01", "10", "slot9", "wind", "范围", "标签", "远送", "远送"],
            ["AC02", "20", "slot1", "wind", "范围", "说明", "远送", "远送"],
        ]
        digest = hashlib.sha256(json.dumps(sorted(expected), ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        self.approval = dict(project_id="catforge-test", category_code="AC", version="v1", period="2026-10",
                             review_ref="test", source_sha256=sha(self.source), rules_sha256=sha(self.rules),
                             reviewed_evidence_sha256=digest,
                             counts=dict(families=2, topics=2, skus=2, brands=2, slots=5, pending_slots=1,
                                         family_skus=3, family_slots=5, topic_slots=5))

    def build(self):
        return graph.build(self.source, self.rules, self.approval)

    def test_graph_keeps_multiple_links_and_unclassified_slot(self):
        pages, manifest = self.build()
        self.assertEqual(manifest["counts"]["family_skus"], 3)
        self.assertNotIn("slot3", "".join(pages.values()))
        key = "[[sources/ac-claim-2026-10-ac01-slot1]]"
        self.assertEqual(sum(key in text for text in pages.values()), 2)
        self.assertIn("slot4", pages["analysis/ac-claim-pending-2026-10"])
        self.assertIn("2 款", pages["analysis/ac-claim-family-2026-10-wind"])
        self.assertEqual(self.build(), (pages, manifest))

    def test_rejects_drift(self):
        for key in ("rules_sha256", "source_sha256", "reviewed_evidence_sha256", "project_id", "category_code", "period"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                graph.build(self.source, self.rules, {**self.approval, key: "other"})
        with self.assertRaisesRegex(ValueError, "evidence differ"):
            graph.build(self.source, self.rules, {**self.approval, "counts": {}})

    def test_rejects_ambiguous_topic_and_duplicate_source_keys(self):
        with self.rules.open("a") as stream:
            stream.write("energy\t能耗\tsaving\t节电\t其他\n")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            graph.build(self.source, self.rules, {**self.approval, "rules_sha256": sha(self.rules)})
        with self.source.open("a") as stream:
            stream.write(self.source.read_text().splitlines()[1] + "\n")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            graph._classify(self.source, "2026-10", [])

    def test_live_readback_against_fake_then_detect_lost_backlink(self):
        pages, manifest = self.build()
        (self.root / "manifest.json").write_text(json.dumps(manifest))
        forward, reverse = {}, defaultdict(set)
        for slug, content in pages.items():
            dest = self.root / "pages" / (slug + ".md")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(content)
            forward[slug] = set(graph.re.findall(r"\[\[([^\]]+)\]\]", content))
            for target in forward[slug]:
                reverse[target].add(slug)

        def call(name, slug, **kwargs):
            if slug == "sources/ac-batch-2026-10" and name == "get_page":
                return dict(source_id="default", frontmatter=dict(project_id="catforge-test"))
            if name == "get_page":
                _, attrs, _ = pages[slug].split("---\n", 2)
                meta = {k: json.loads(v) for k, v in (line.split(": ", 1) for line in attrs.splitlines())}
                return dict(type=meta["type"], title=meta["title"], frontmatter=meta, window=dict(text=pages[slug]))
            if name == "get_links":
                return [dict(to_slug=t, from_source_id="default", to_source_id="default") for t in forward[slug]]
            return [dict(from_slug=s, from_source_id="default", to_source_id="default") for s in reverse[slug]]

        receipt = readback.verify(self.root, call)
        self.assertEqual(receipt["verified_links_each_direction"], sum(map(len, forward.values())))
        reverse["sources/ac-sku-ac01"].pop()
        with self.assertRaisesRegex(ValueError, "Reverse edges differ"):
            readback.verify(self.root, call)


if __name__ == "__main__":
    unittest.main()
