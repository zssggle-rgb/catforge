"""Synthetic tests for approved market membership export."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_ac_battlefield_graph import build, export


def snapshot():
    p = dict(name="示例市场", count=1, context="住宅", form_hp="小挂机", budget="2200元以内",
             dimensions={"场景":[{"name":"住宅","slug":"wiki/concepts/ac-demand-scene-residence"}]},
             rule="本款定位或住宅适配")
    s = dict(model="合成样本", form="挂式", hp="1", area="约12–17㎡", area_basis="按冷量估算",
             area_ref="参数表:AC01", markets=["S01","S02"])
    rows = []
    for code, channel, key in [("S01","专业电商","specialist"),("S01","平台电商","platform"),("S02","专业电商","specialist")]:
        rows.append(dict(sku="AC01",market=code,channel=channel,price="2180.12",basis="住宅空间适配推定",
                         reason="场景适配",source="参数表:AC01",links=["sources/ac-sales-2026-10-ac01-"+key]))
    return dict(project_id="catforge-test",category_code="AC",period="2026-10",version="example",
                review_date="2026-11-30",source_hashes={},profiles={"S01":p,"S02":dict(p)},skus={"AC01":s},evidence=rows)


class BattlefieldTests(unittest.TestCase):
    def test_legacy_benefit_labels_do_not_add_a_profile_dimension(self):
        graph = snapshot()
        pages, _ = build(graph)
        self.assertIn("本款定位或住宅适配", pages["wiki/concepts/ac-battlefield-s01"])
        graph["profiles"]["S01"]["benefits"] = ["旧版的购买收益文案"]
        self.assertEqual(build(graph)[0], pages)

    def test_cross_market_and_channel_evidence(self):
        pages, members = build(snapshot())
        self.assertEqual(len(pages),5)
        self.assertEqual(list(members.values()),[["AC01"],["AC01"]])
        page = pages["analysis/ac-battlefield-2026-10-s01"]
        self.assertEqual(page.count("[[sources/ac-sku-ac01]]"),1)
        self.assertEqual(page.count("住宅空间适配推定"),2)
        self.assertIn("2 个不同的 SKU 与战场组合",pages["analysis/ac-battlefields-2026-10"])

    def test_inconsistent_input(self):
        mutations = [
            lambda g:g["evidence"].append(g["evidence"][0]),
            lambda g:g["skus"]["AC01"]["markets"].pop(),
            lambda g:g["profiles"]["S02"].update(count=2),
            lambda g:g["evidence"][0].update(price="NaN"),
            lambda g:g["evidence"][0].update(source=""),
            lambda g:g["evidence"][0].update(channel="未知"),
            lambda g:g["evidence"][0]["links"].append("sources/ac-claim-2026-10-ac02-slot1"),
            lambda g:g.update(period="../../other"),
            lambda g:g.update(project_id="another-project"),
        ]
        for change in mutations:
            with self.subTest(change=change), self.assertRaises(ValueError):
                g = snapshot()
                change(g)
                build(g)

    def test_review_hash_and_reproducibility(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            src = root/"input.json"
            src.write_text(json.dumps(snapshot()))
            digest = hashlib.sha256(src.read_bytes()).hexdigest()
            a = export(src,root/"a",digest)
            b = export(src,root/"b",digest)
            self.assertEqual(a,b)
            self.assertEqual(a["evidence_rows"],3)
            self.assertEqual(a["membership_distribution"],{2:1})
            for slug,review_hash in a["pages"].items():
                self.assertEqual(hashlib.sha256((root/"a/pages"/(slug+".md")).read_bytes()).hexdigest(), review_hash)
            with self.assertRaises(ValueError):
                export(src,root/"wrong","bad")
            self.assertFalse((root/"wrong").exists())
