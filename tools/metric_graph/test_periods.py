import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path

from tools.fact_graph.review import hash_of
from .__main__ import main
from .bands import band_label, freeze_bands
from .measures import trend, windows
from .sources import year_to_date
from .test_evidence import upstream


class PeriodTests(unittest.TestCase):
    def test_ytd_export_and_trailing_windows(self):
        output = io.StringIO()
        with redirect_stdout(output):
            main(["--category", "TV", "sql", "--year-through", "26W49"])
        sql = output.getvalue()
        self.assertIn("(own IS TRUE OR in_pool IS TRUE)", sql)
        self.assertIn("(2026,1),(2026,2)", sql)
        self.assertIn("(2026,49)", sql)
        self.assertNotIn("(2026,50)", sql)
        weeks = year_to_date("26W49")
        w = windows(weeks)
        self.assertEqual(w["ytd"], weeks)
        self.assertEqual(w["prior_4"] + w["recent_4"], weeks[-8:])
        self.assertEqual(w["prior_13"] + w["recent_13"], weeks[-26:])
        self.assertEqual(windows(weeks[1:]), {"requested": weeks[1:]})
        self.assertEqual(list(windows(weeks[:5])), ["ytd"])
        with self.assertRaises(ValueError):
            year_to_date("26W00")

    def test_matched_amounts_and_missing_weeks(self):
        obs = {("A", w, "ch"): dict(units=q, revenue=a, average_cny=None, evidence_id=w)
               for w, q, a in [("26W01", 2, 200), ("26W02", 1, 400), ("26W03", 5, None), ("26W04", 0, 0)]}
        m = trend("A", "ch", year_to_date("26W05"), obs, "ytd")
        self.assertIsNone(m.values["period_units"])
        self.assertIsNone(m.values["weighted_price"])
        self.assertEqual(m.coverage["reported_units"], "8.00")
        self.assertEqual(m.coverage["matched_price"], "200.00")
        self.assertEqual(m.coverage["matched_weeks"], 3)
        self.assertEqual(m.coverage["missing"], ["26W05"])
        self.assertEqual(m.coverage["missing_revenue"], ["26W03", "26W05"])

    def test_replay_original_cuts_and_reject_drift(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)

        def write(name, data):
            raw = json.dumps(data).encode()
            (root/name).write_bytes(raw)
            return hashlib.sha256(raw).hexdigest()

        d = upstream()
        write("binding", dict(facts=".", excel_scope="scope", output="."))
        hashes = dict(excel_scope=write("scope", dict(anchors=["A"], candidates=["X"])))
        cfg = dict(channels=["ch"], spec_fields=["class"], capacity_field="volume", period="26W01",
                   base_markets=[dict(name="market", specs=[["one"]])], quartile_min=5,
                   median_min=2, round_steps=[[0, 100]])
        hashes["market_config"] = write("cfg", cfg)
        rows = []
        for sku, price in (("A", 1000), ("X", 2000)):
            for kind, data in [("sku", {}), ("parameter", dict(field="class", raw="one")),
                               ("weekly_retail", dict(period_label="26W01", channel="ch", amount_cny=price,
                                                      quantity_units=1))]:
                rows.append(dict(kind=kind, id=sku + kind, data=dict(data, model_code=sku)))
        content = "\n".join(map(json.dumps, rows)).encode()
        (root/"nodes.jsonl").write_bytes(content)
        hashes["fact_nodes"] = hashlib.sha256(content).hexdigest()
        manifest = dict(category=d["scope"]["category_code"], batch_key=d["scope"]["snapshot"],
                        output_sha256=dict(nodes=hashes["fact_nodes"]))
        write("manifest.json", manifest)
        d["facts"] = hash_of(manifest)
        summary = dict(d["scope"], input_hashes=hashes, price_bands={"market": [1500]})
        write("运行摘要.json", summary)
        basis = freeze_bands(d, root/"binding", root/"cfg")
        self.assertEqual(band_label(basis, "market", "ch", Decimal("1499.99")), "market｜低于1500")
        self.assertEqual(band_label(basis, "market", "ch", 1500), "market｜1500及以上")
        self.assertEqual(band_label(basis, None, "ch", 2000), "未关联基础市场")
        self.assertEqual(band_label(basis, "market", "ch", None), "market｜成交价未知")
        self.assertEqual(band_label(None, "market", "ch", 2000), "market｜分界未核验")
        self.assertEqual(band_label(basis, "market", "other", 2000), "market｜分界未核验")
        write("运行摘要.json", dict(summary, price_bands={"market": [2000]}))
        with self.assertRaisesRegex(ValueError, "disagree"):
            freeze_bands(d, root/"binding", root/"cfg")
        cfg["median_min"] = 5
        hashes["market_config"] = write("cfg", cfg)
        write("运行摘要.json", dict(summary, price_bands={"market": []}))
        basis = freeze_bands(d, root/"binding", root/"cfg")
        self.assertEqual(band_label(basis, "market", "ch", 2000), "market｜按实价比较")
        write("cfg", dict(cfg, period="26W02"))
        with self.assertRaisesRegex(ValueError, "input changed"):
            freeze_bands(d, root/"binding", root/"cfg")
