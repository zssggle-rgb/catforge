import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path

from .daily import Listing, Operator, daily_sql, role, valid_price
from .evidence import Evidence, member_union
from .package import compile_files, verify, write_package
from .matrix import compare_choices, row
from .release import audit, hash_of
from .sources import configuration, read_extract
from .test_sources import example, save_input


def listing(**changes):
    row = dict(id=1, source="market_order", model_code="A", model="example-A", brand="example", day="2026-01-12",
               category="冰箱", hour="9", platform="京东商城", shop="示例旗舰店", shop_id="1", goods_id="2",
               platform_sku="3", page="99", hand="90", terms=None, written="2026-01-12", active="1", stock="1")
    return dict(row, **changes)


def upstream():
    scope = dict(category_code="REFRIGERATOR", project_id="catforge", snapshot="a"*64, period="26W01")
    skus = {k: dict(model="example-"+k, brand="example", sub=None, ref=k) for k in ("A", "X")}
    return dict(scope=scope, skus=skus, brain_id="instance", source="default", manifest="a"*64, battle="b"*64,
                facts="c"*64, current="sources/example-current", old=[
                    dict(model_code="A", channel="平台电商", period_label="26W01", quantity_units=10, amount_cny=30000)],
                claims=[dict(sku="A", ref="c", period="2026-01")], groups=[dict(sku="A", ref="g")],
                members=[dict(kind=k, name=k, ref=k, role="observed", sku=s, evidence_id=k+s)
                         for k in ("market", "battlefield") for s in skus],
                ranks=[dict(anchor="A", peer="X", types=["sample"], evidence_id="pair")])


def feedback():
    return dict(sku="A", category_code="REFRIGERATOR", model_name="example-A", brand="example", source_project="p",
                release_id="v", sample_id="s", month="2026-01", platform="jd", source_kind="review", dimension="need",
                rule_version="1", numerator_n=2, denominator_type="all_valid", denominator_n=4, valid_doc_n=4,
                term_a="a", term_b=None, metric_code="mentions", evidence_ref_digest="hash", business_approved_doc_n=None)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = configuration("REFRIGERATOR")
        save_input(self.root/"base", example(self.cfg))
        self.data = read_extract(self.root/"base", self.cfg)
        self.evidence = Evidence(self.cfg.project, self.cfg.category, [listing()], [], upstream(), [feedback()], "p")

    def test_shop(self):
        op = Operator("京东商城", "1", "示例旗舰店", "hisense", "2026-01-12", "2026-01-12", "proof")
        row = Listing(**listing())
        self.assertEqual(role(row, [op]), ("official", "proof"))
        for variant in (replace(row, day="2026-01-11"), replace(row, shop_id="2"), replace(row, shop=None)):
            self.assertEqual(role(variant, [op])[0], "unknown")
        self.assertEqual(role(replace(row, shop="京东自营旗舰店"), [op])[0], "channel")
        self.assertEqual(role(replace(row, source="checker"), [op])[0], "competitor")
        with self.assertRaises(ValueError):
            role(row, [op, op])
        for value in (None, "-", "NaN", "0", "99999.00"):
            self.assertIsNone(valid_price(value))
        sql = daily_sql(self.cfg, [row.day])
        self.assertIn("START TRANSACTION READ ONLY;", sql)
        self.assertIn("t_daily_checker_data", sql)
        with self.assertRaises(ValueError):
            daily_sql(self.cfg, ["invalid"])

    def test_scope_and_replay(self):
        evidence = replace(self.evidence, daily=[listing(), listing(id=2), listing(id=3, hand="89"),
                                                listing(id=4, model_code="B"), listing(id=5, model="other"),
                                                listing(id=6, source="checker"), listing(id=7, platform_sku=None)])
        files = compile_files(self.cfg, self.data, evidence=evidence)
        out = self.root/"graph"
        write_package(out, files)
        manifest, nodes, edges, _ = verify(out, self.cfg, self.data, evidence=evidence)
        self.assertEqual(manifest["supplement_digest"], evidence.digest)
        report = json.loads(files["evidence.json"])
        self.assertEqual(len(report["gaps"]), 3)
        self.assertEqual(report["daily"]["market_order"]["repeat_hits"], 1)
        self.assertEqual(report["daily"]["market_order"]["conflicting_quotes"], 2)
        self.assertEqual(report["domain"]["market_members"], 2)
        union = member_union(nodes, edges, ["market:market", "battlefield:battlefield"])
        self.assertEqual(union, {"skus": ["A", "X"], "unresolved": [], "denominator": 2})
        with self.assertRaises(ValueError):
            member_union(nodes, edges, ["market:unknown"])
        self.assertEqual(report["domain"]["changed_skus"], ["X"])
        self.assertEqual(report["domain"]["impacted_pairs"], 1)
        self.assertEqual(report["samples"], 1)
        self.assertEqual([e["to"] for e in edges if e["kind"] == "peer"], ["sku:X"])
        self.assertTrue(any(n["kind"] == "feedback" for n in nodes))
        with self.assertRaises(ValueError):
            verify(out, self.cfg, self.data, evidence=self.evidence)

    def test_invalid(self):
        filtered = Evidence.select(self.cfg, [listing(), listing(category=None)], [], upstream(),
                                   [feedback(), dict(feedback(), category_code="AC")], "p")
        self.assertEqual(self.evidence, filtered)
        for changes in (dict(daily=[listing(), listing()]), dict(category_code="AC"), dict(voc_project="q"),
                        dict(domain=dict(upstream(), facts="")), dict(voc=[dict(feedback(), numerator_n=8)]),
                        dict(domain=dict(upstream(), ranks=[dict(anchor="A", peer="A", types=["type"])]))):
            with self.assertRaises(ValueError):
                compile_files(self.cfg, self.data, evidence=replace(self.evidence, **changes))

    def test_replay_requires_exact_original(self):
        out = self.root/"graph"
        files = compile_files(self.cfg, self.data, evidence=self.evidence)
        write_package(out, files)
        result = verify(out, self.cfg, self.data, evidence=self.evidence)
        summary = audit(result, self.data, json.loads(files["evidence.json"]))
        receipt = dict(summary=summary, audit_sha256=hash_of(summary))
        baseline = {"A": ["X"]}
        packet = dict(archived=baseline, baseline=baseline, corrected={"A": []})
        replay = dict(category_code=self.cfg.category, weekly=summary["sources"]["retail"]["digest"],
                      manifest=self.evidence.domain["manifest"], packets=[packet])
        result = row(receipt, asdict(self.evidence), replay)
        self.assertEqual(result["replay"]["approved_removed"], 1)
        self.assertIn("shop_unverified", result["blockers"])
        for packets in ([], [packet, packet], [dict(packet, archived={})], [dict(packet, corrected={"A": ["A"]})]):
            with self.assertRaises(ValueError):
                compare_choices(self.evidence.domain, packets)
        with self.assertRaisesRegex(ValueError, "batch"):
            row(receipt, asdict(self.evidence), dict(replay, weekly="wrong"))
