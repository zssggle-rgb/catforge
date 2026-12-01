import copy
import gzip
import hashlib
import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from export_ac_battlefield_capacity import build, export


class CapacityProfileTests(unittest.TestCase):
    def setUp(self):
        self.index = "analysis/ac-battlefields-2026-10"
        self.slug = "wiki/concepts/ac-battlefield-s01"
        self.detail = "analysis/ac-battlefield-capacity-2026-10-s01"
        self.pages = {
            self.index: "# 总入口\n",
            self.slug: "# 画像\n\n## 市场空间 · 2026-09\n\n旧月数据\n",
        }
        self.receipt = dict(
            project_id="catforge-test",
            period="2026-10",
            version="r1",
            input_sha256="graph",
            pages={
                s: hashlib.sha256(t.encode()).hexdigest() for s, t in self.pages.items()
            },
            members={"analysis/ac-battlefield-2026-10-s01": ["AC01"]},
        )
        self.data = dict(
            meta=dict(
                project_id="catforge-test",
                category_code="AC",
                period="2026-10",
                scope="full",
                review_status="model_estimate",
                membership_version="r1",
                graph_sha256="graph",
                version="v1",
                all_skus=1,
                all_memberships=1,
            ),
            skus={
                "AC01": dict(
                    model="测试型号",
                    units=5,
                    cents=10007,
                    status="单战场",
                    markets={"S01": dict(share=1.0, units=5, cents=10007)},
                )
            },
            markets={"S01": dict(name="战场", sku=1, units=5, cents=10007)},
            summary=dict(skus=1, memberships=1, units=5, cents=10007),
        )

    def test_profile_period_trace_and_idempotence(self):
        pages, before, nav = build(
            self.data, self.receipt, self.pages.__getitem__, "alloc"
        )
        self.assertEqual(len(pages), 3)
        self.assertIn("旧月数据", pages[self.slug])
        self.assertIn("100.07 元", pages[self.slug])
        self.assertIn("[[" + self.detail + "]]", pages[self.slug])
        self.assertIn("[[sources/ac-facts-2026-10-ac01]]", pages[self.detail])
        self.assertIn("allocated_revenue_cents: 10007", pages[self.detail])
        self.assertIn("model_estimate", pages[self.detail])
        self.assertIn(self.slug, nav)
        self.assertEqual(before, self.receipt["pages"])
        newer = copy.deepcopy(self.receipt)
        newer["pages"] = {
            s: hashlib.sha256(pages[s].encode()).hexdigest() for s in before
        }
        self.assertEqual(build(self.data, newer, pages.__getitem__, "alloc")[0], pages)

    def test_scope_amount_members_and_source_guards(self):
        for keypath, value in (
            (("meta", "scope"), "sample"),
            (("summary", "units"), 4),
            (("markets", "S01", "cents"), 10006),
            (("skus", "AC01", "markets", "S01", "units"), 2),
        ):
            with self.subTest(keypath=keypath):
                d = copy.deepcopy(self.data)
                p = d
                for k in keypath[:-1]:
                    p = p[k]
                p[keypath[-1]] = value
                with self.assertRaises(ValueError):
                    build(d, self.receipt, self.pages.__getitem__, "hash")
        for field in ("input_sha256", "members", "pages"):
            other = copy.deepcopy(self.receipt)
            if field == "members":
                other[field]["analysis/ac-battlefield-2026-10-s01"] = ["AC02"]
            elif field == "pages":
                other[field][self.slug] = "wrong"
            else:
                other[field] = "wrong"
            with self.assertRaises(ValueError):
                build(self.data, other, self.pages.__getitem__, "hash")

    def test_export_rerun_and_refuse_changed_output(self):
        with TemporaryDirectory() as tmp:
            d = Path(tmp)
            for s, text in self.pages.items():
                p = d / "pages" / (s + ".md")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
            (d / "manifest.json").write_text(json.dumps(self.receipt))
            a = d / "data.gz"
            a.write_bytes(gzip.compress(json.dumps(self.data).encode()))
            dest = d / "stage"
            first = export(a, d, dest)
            self.assertEqual(export(a, d, dest), first)
            (dest / "pages" / (self.slug + ".md")).write_text("modified")
            with self.assertRaises(ValueError):
                export(a, d, dest)
