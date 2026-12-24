import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from .availability import inventory_sql
from .evidence import Evidence
from .package import compile_files, lineage, verify, write_package
from .sources import configuration, read_extract
from .test_evidence import upstream
from .test_sources import example, save_input


def inventory(sku):
    return dict(project_id="catforge", category_code="REFRIGERATOR", model_code=sku, version="v1",
                model_name="example-"+sku, brand_name="example", through="26W02",
                observed=[1, 2], positive=[1, 2], claims=[])


class AvailabilityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = configuration("REFRIGERATOR")
        self.rows = example(self.cfg)
        domain = upstream()
        domain.update(ranks=[], members=[])
        del domain["skus"]["X"]
        self.ev = Evidence(self.cfg.project, self.cfg.category, [], [], domain, [], None,
                           inventory=[inventory("A"), inventory("X")])

    def read(self):
        path = self.root/"frozen"
        save_input(path, self.rows)
        return read_extract(path, self.cfg)

    def test_sales_survive_missing_claims(self):
        frozen = self.read()
        files = compile_files(self.cfg, frozen, evidence=self.ev)
        legacy = replace(self.ev, inventory=None)
        self.assertNotIn("inventory", legacy.payload())
        self.assertEqual(files["reconciliation.jsonl"],
                         compile_files(self.cfg, frozen, evidence=legacy)["reconciliation.jsonl"])
        write_package(self.root/"graph", files)
        result = verify(self.root/"graph", self.cfg, frozen, evidence=self.ev)
        item = lineage(result, "sku:X", sku="X")["availability"]
        self.assertEqual(item["product"], "no_source_row")
        self.assertEqual(item["approved_choices"], 0)
        self.assertEqual(item["metric_weeks"]["average_cny"], frozen.weeks)
        self.assertEqual(lineage(result, "sku:A", sku="A")["availability"]["product"], "linked")

    def test_absent_observations_and_unpublished_claims(self):
        self.rows = [r for r in self.rows if r["kind"] not in ("control", "retail") or r["row"]["model_code"] != "X"]
        rec = inventory("X")
        rec.update(observed=[], positive=[])
        self.ev.inventory[1] = rec
        def status(ev):
            data = compile_files(self.cfg, self.read(), evidence=ev)
            return next(n["data"] for n in map(json.loads, data["nodes.jsonl"].splitlines())
                        if n["id"] == "availability:X")
        info = status(self.ev)
        self.assertEqual(info["metric_weeks"]["units"], [])
        self.assertIsNone(info["last_positive_week"])
        self.assertEqual(info["positive_weeks_ytd"], 0)
        self.assertEqual(status(replace(self.ev, domain=None))["product"], "graph_not_checked")
        claim = dict(category="冰箱", brand="example", model="example-X", id=4, period="2026-01", filled=True)
        for change, expected in (({}, "pending_graph"), (dict(model="other"), "identity_review"),
                                 (dict(filled=False), "empty_claim_fields")):
            rec["claims"] = [dict(claim, **change)]
            self.assertEqual(status(self.ev)["product"], expected)
            self.assertEqual(status(self.ev)["graph_claims"], 0)

    def test_reported_zero_has_units_but_no_price(self):
        for r in self.rows:
            if r["kind"] == "retail" and r["row"]["model_code"] == "X":
                r["row"].update(sale_num=0, sale_amt=0, price=None)
            if r["kind"] == "control" and r["row"]["model_code"] == "X":
                r["row"].update(units=0, revenue=0)
        self.ev.inventory[1]["positive"] = []
        data = compile_files(self.cfg, self.read(), evidence=self.ev)
        item = next(n["data"] for n in map(json.loads, data["nodes.jsonl"].splitlines())
                    if n["id"] == "availability:X")
        self.assertEqual(item["observed_weeks_ytd"], 2)
        self.assertEqual(item["positive_weeks_ytd"], 0)
        self.assertEqual(item["metric_weeks"]["units"], ["26W01", "26W02"])
        self.assertEqual(item["metric_weeks"]["average_cny"], [])

    def test_guard_scope_and_date(self):
        for change in (dict(version="wrong"), dict(through="26W03"), dict(observed=[2, 2]),
                       dict(observed=[1], positive=[1]), dict(positive=[3])):
            ev = replace(self.ev, inventory=[inventory("A"), dict(inventory("X"), **change)])
            with self.assertRaises(ValueError):
                compile_files(self.cfg, self.read(), evidence=ev)
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            compile_files(self.cfg, self.read(), evidence=replace(self.ev, inventory=[inventory("A")]))
        sql = inventory_sql(self.cfg, "26W02")
        self.assertIn("REPEATABLE READ READ ONLY", sql)
        self.assertIn("slot4_title", sql)
        self.assertNotIn("slot3_title", sql)
        with self.assertRaises(ValueError):
            inventory_sql(self.cfg, "26W00")
