import copy
import tempfile
import unittest
from pathlib import Path

from tools.metric_graph.sources import configuration, read_extract
from tools.metric_graph.test_sources import example, save_input
from .engine import freeze_weekly
from .reconcile import reconcile
from .sources import fingerprints


class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.roster = [dict(model_code="X", model_name="M", brand_name="B", own=False, in_pool=True)]
        self.claims = [dict(id=i, period=f"2026-0{i}", model="M", brand="B", category="C")
                       for i in (1, 2)]
        self.inventory = [dict(model_code="X", claims=self.claims)]
        self.rows = [dict(source="manufacturer", row=dict(
            model_code="X", model_name="M", brand="B", category="C", data_period=c["period"],
            id=c["id"], slot1_title=c["period"], slot4_title="a", slot4_tag="", updated_at="x"))
            for c in self.claims]
        self.rows.append(dict(source="attributes", row=dict(model_code="X", capacity="1")))
        self.baseline = fingerprints(self.roster, self.rows)
        for entry in self.rows[:2]:
            entry["row"]["id"] += 10
            entry["row"]["updated_at"] = "later"

    def compare(self, valid=True):
        return reconcile(self.roster, list(reversed(self.rows)), self.baseline,
                         self.inventory, {"X": {}} if valid else {}, {"X"})

    def test_all_periods_remapped_without_mutation(self):
        original = copy.deepcopy(self.rows)
        result = self.compare()
        self.assertFalse(result.blocked or result.pending)
        self.assertEqual({(r["old"], r["new"]) for r in result.references["X"]}, {(1, 11), (2, 12)})
        self.assertEqual(self.rows, original)
        self.rows[0]["row"]["slot4_tag"] = "added"
        self.assertEqual(self.compare().pending, {"X": ["manufacturer"]})
        self.rows[1]["row"]["slot1_title"] = "revised"
        self.rows[2]["row"]["capacity"] = "2"
        self.assertEqual(self.compare().pending["X"], ["attributes", "manufacturer", "positioning"])

    def test_ambiguous_or_unmatched_input_stops(self):
        for change in (dict(data_period="2026-02"), dict(id=12), dict(data_period="invalid"),
                       dict(brand="other"), dict(model_name="other"), dict(category="other")):
            with self.subTest(change=change):
                old = self.rows[0]["row"]
                self.rows[0]["row"] = dict(old, **change)
                self.assertIn("X", self.compare().blocked)
                self.rows[0]["row"] = old
        self.assertIn("X", self.compare(False).blocked)
        self.roster[0]["own"] = True
        self.assertIn("scope", self.compare().blocked["X"])
        self.rows.pop(0)
        self.assertTrue(self.compare().blocked)
        self.inventory.clear()
        with self.assertRaises(ValueError):
            self.compare()

    def test_first_document_does_not_expand_grant(self):
        result = reconcile(self.roster, self.rows, fingerprints(self.roster, self.rows[2:]),
                           [], {"X": {}}, set())
        self.assertFalse(result.blocked)
        self.assertIn("eligibility", result.pending["X"])
        self.assertFalse(result.references)
        self.assertIn("entered", reconcile(self.roster, self.rows, {}, [], {"X": {}}, set()).blocked["X"])
        self.assertIn("exited", reconcile([], [], self.baseline, [], {}, set()).blocked["X"])

    def test_weekly_projection_only_admits_authorized_facts(self):
        cfg = configuration("TV")
        fresh = example(cfg)
        old = [r for r in fresh if r.get("row", {}).get("model_code", "A") == "A"]
        with tempfile.TemporaryDirectory() as tmp:
            previous, incoming, target = (Path(tmp) / k for k in ("old", "new", "target"))
            save_input(previous, old)
            for row in fresh:
                if row["kind"] == "attributes":
                    row["row"]["write_time"] = "changed"
                if row["kind"] in {"retail", "control"}:
                    row["row"]["units" if row["kind"] == "control" else "sale_num"] = 42
            save_input(incoming, fresh)
            freeze_weekly(previous, incoming, target, {"A"})
            result = read_extract(target, cfg)
            self.assertEqual(result.attributes, read_extract(previous, cfg).attributes)
            self.assertEqual({r["model_code"] for r in result.retail + result.controls}, {"A"})
            self.assertEqual({r["units"] for r in result.controls}, {42})
            self.assertEqual({r["sale_num"] for r in result.retail}, {42})
