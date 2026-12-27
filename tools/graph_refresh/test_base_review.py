import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from . import base_review as review
from .engine import digest, write


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.pool = [dict(project_id="p", category_code="TV", brand_name="B", model_name="M",
                          model_code=k, own=k == "T1") for k in ("T1", "T2")]
        self.pending = {"T3": dict(own=False, model="=TEST()", brand="Z", category_code="TV",
                                   reasons=["过半报价标题另标规格"], source_row=15, evidence_id="audit",
                                   observations={"过半报价标题另标规格": ["登记 65，报价标题 75", "报价行 checker:42"]})}
        self.group = dict(version="edition", roster=2, skipped={}, review={})
        self.spec = dict(project_id="p", schema="daily-spec-review-v1", stats=dict(scanned=2),
                         source_digest="src", registry=dict(sha256="pin"), categories=dict(TV=self.group))

    def test_batch_changes_and_csv(self):
        with patch.object(review, "graph_evidence", return_value=[]):
            def run(previous=None):
                return review.collect(self.pool, self.pending, self.spec, previous=previous)
            first = run()
            self.assertEqual(first["counts"], {"首次": 2})
            self.assertEqual(run(first)["counts"], {"持续": 2})
            self.pending["T3"]["observations"]["过半报价标题另标规格"][1] = "报价行 checker:43"
            self.assertEqual(run(first)["counts"], {"持续": 2})
            self.pending["T3"]["observations"]["过半报价标题另标规格"][0] = "登记 65，报价标题 85"
            self.pool[1]["own"] = True
            self.group["skipped"]["T1"] = "no_source_row"
            changed = run(first)
            self.assertEqual(changed["counts"], {"新增": 1, "变化": 1})
            self.assertEqual(changed["closed"][0]["sku"], "T2")
            self.assertFalse(changed["not_observed"])
            saved = self.pending.pop("T3")
            gap = run(changed)
            self.assertEqual(gap["not_observed"][0]["sku"], "T3")
            self.assertEqual(run(gap)["not_observed"], gap["not_observed"])
            self.pending["T3"] = saved
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp) / "result"
                review.export(changed, root, {"TV": "彩电"})
                with (root / "base-review.csv").open(encoding="utf-8-sig") as handle:
                    table = list(csv.reader(handle))
                self.assertEqual(len(table), 4)
                self.assertIn("'=TEST()", table[1])
                self.assertIn("checker:43", table[1][9])
                self.assertEqual(review.read(root / "base-review.json"), changed)
            self.group["roster"] = 1
            with self.assertRaises(ValueError):
                run()

    def test_verified_merge_and_changed_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            def pin(name, data):
                path = Path(tmp) / name
                write(path, data)
                return dict(path=str(path), sha256=digest(path))

            item = dict(conflicts=[dict(field="P.prod_size", slot="E1", evidence_id="ref")],
                        parameters={"P.prod_size": dict(raw="65", evidence_id="dim")},
                        sources={"E1": dict(title="电视75英寸")})
            facts = pin("basis.json", dict(profiles=dict(T1=item)))
            pack = pin("manifest.json", dict(project_id="p", edition="edition", category_code="TV",
                                             files={"basis.json": facts["sha256"]}))
            self.group["pack"] = pack["sha256"]
            self.spec["registry"] = pin("registry", dict(entries=[dict(category_code="TV", pack=pack,
                                                                        edition="edition")]))
            self.group["review"]["T1"] = dict(action="review", findings=[dict(context="title", slot="E1",
                    registered="65", mentioned="75", field="prod_size", unit="英寸", evidence_id="ref")])
            self.group["review"]["T2"] = dict(action="recheck_graph", row_id=32)
            result = review.collect(self.pool, {}, self.spec)
            self.assertEqual(len(result["issues"]), 3)
            row, = [i for i in result["issues"] if i["sku"] == "T1"]
            self.assertEqual(row["evidence"], ["dim", "ref"])
            self.assertEqual(len(row["observations"]), 2)
            pin("basis.json", {})
            with self.assertRaises(ValueError):
                review.collect(self.pool, {}, self.spec)

    def test_daily_uses_post_release_roster_and_pinned_sources(self):
        from .expert_switch import pin
        from tools.fact_graph.review import hash_of
        with tempfile.TemporaryDirectory() as tmp, patch.object(review, "graph_evidence", return_value=[]), \
                patch("tools.graph_refresh.admission_source.pool", return_value=self.pool), \
                patch("tools.graph_refresh.expert_switch.registry", return_value=self.spec["registry"]):
            folder = Path(tmp)
            site = dict(state=tmp)
            for row in self.pool:
                row["category"] = "彩电"
            source = folder / "candidates.json"
            write(source, dict(project_id="p", days=["2026-12-26"], through="26W51", decisions=self.pending))
            write(folder / "admission-current.json", dict(registry=self.spec["registry"], source=pin(source),
                                                         roster=hash_of(self.pool), program="commit"))
            spec = folder / "spec-review"
            spec.mkdir()
            write(spec / "review.json", self.spec)
            write(spec / "current.json", dict(report=pin(spec / "review.json")))
            first = review.daily(site)
            self.assertEqual(review.daily(site), first)
            self.assertEqual(first["skus"], 2)
            self.assertEqual(first, review.read(folder / "base-review/current.json"))
            self.pool[1]["own"] = True
            with self.assertRaises(ValueError):
                review.daily(site)
            self.pool[1]["own"] = False
            write(source, {})
            with self.assertRaises(ValueError):
                review.daily(site)
