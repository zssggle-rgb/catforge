import tempfile
import unittest
from collections import Counter
from pathlib import Path

from tools.fact_graph.review import canonical
from .sources import ACTIVE, configuration, export_sql, identities, read_extract
from .weekly import observations


def example(cfg):
    """Synthetic input with one duplicate, matching the public SDK sample across two weeks."""
    lines = [dict(kind="header", project_id=cfg.project, category_code=cfg.category,
                  tables={k: cfg.tables[k] for k in ACTIVE}, weeks=["26W01", "26W02"])]
    for code, units in (("A", [10, 14]), ("X", [13, 12])):
        price = 3000 if code == "A" else 3200
        common = dict(model_code=code, model_name="example-" + code, brand_name="example")
        lines.extend([
            dict(kind="scope", row=dict(**common, own=code == "A", in_pool=True, version="v1",
                                        source_file_id="file", imported_at="2026-01-15", category="test",
                                        project_id=cfg.project, category_code=cfg.category)),
            dict(kind="attributes", row=dict(**common, sub_brand_name=None, write_time="2026-01-01")),
        ])
        for i, qty in enumerate(units, 1):
            obs = dict(dt_year="2026", dt_week=str(i), model_code=code, sale_num=qty,
                       sale_amt=qty * price, price=price, channel_type="平台电商", write_time="2026-01-15")
            lines.append(dict(kind="retail", row=obs))
            if code == "A" and i == 2:
                lines.append(dict(kind="retail", row=dict(obs)))
            lines.append(dict(kind="control", row=dict(model_code=code, year=2026, week=i, rows=1,
                                                       channel_type="平台电商", units=qty, revenue=qty * price)))
    return [*lines, dict(kind="end")]


def save_input(path, lines):
    path.write_text("".join(canonical(line) + "\n" for line in lines))


class SourceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "input.jsonl"
        self.cfg = configuration("REFRIGERATOR")
        self.rows = example(self.cfg)

    def read(self):
        save_input(self.path, self.rows)
        return read_extract(self.path, self.cfg)

    def test_queries_are_scoped_and_read_only(self):
        for category in self.cfg.catalog["categories"]:
            cfg = configuration(category)
            sql = export_sql(cfg, ["26W01"])
            self.assertIn("REPEATABLE READ READ ONLY", sql)
            self.assertIn("SELECT DISTINCT *", sql)
            self.assertIn(cfg.tables["retail"].split(".")[1], sql)
            self.assertIn(category, sql)
            self.assertTrue(sql.endswith("ROLLBACK;\n"))
        with self.assertRaises(ValueError):
            configuration("UNKNOWN")
        for weeks in ([], ["26W01", "26W01"], ["26W00"], ["26W01;bad"]):
            with self.assertRaises(ValueError):
                export_sql(self.cfg, weeks)

    def test_identity_and_weekly_controls(self):
        self.rows[2]["row"].update(brand_name="parent", sub_brand_name="EXAMPLE", model_name="Ｅxample-A")
        data = self.read()
        resolved = identities(data)
        self.assertTrue(resolved["A"]["own"] and resolved["A"]["in_pool"])
        self.assertFalse(resolved["X"]["own"])
        _, rows, totals = observations(self.cfg, data, resolved)
        self.assertEqual(totals, dict(original=5, counted=4, excluded=1, affected=1, groups=4, quarantined=0))
        changed = next(r for r in rows if r["excluded"])
        self.assertEqual((changed["before_units"], changed["units"], changed["average_cny"]), ("28", "14", "3000"))
        self.assertEqual(len({r["evidence_id"] for r in rows}), 4)

    def test_quarantine_unknown_conflicting_and_missing(self):
        self.rows[2]["row"]["model_name"] += "-B"
        del self.rows[9]  # X has no attribute evidence
        data = self.read()
        result = identities(data)
        self.assertEqual(Counter(x["status"] for x in result.values()), {"conflict": 1, "missing_attributes": 1})
        self.assertEqual(observations(self.cfg, data, result)[2]["quarantined"], 5)
        self.rows[1]["row"]["own"] = None
        self.assertEqual(identities(self.read())["A"]["status"], "unknown")

    def test_missing_amount_does_not_erase_volume(self):
        self.rows[3]["row"]["sale_amt"] = None
        self.rows[4]["row"]["revenue"] = None
        data = self.read()
        _, ledger, _ = observations(self.cfg, data, identities(data))
        item = next(r for r in ledger if r["revenue"] is None)
        self.assertEqual(item["units"], "10")
        self.assertIsNone(item["average_cny"])

    def test_missing_or_wrong_control(self):
        for field in ("rows", "units", "revenue"):
            self.rows = example(self.cfg)
            self.rows[4]["row"][field] += 1
            data = self.read()
            with self.assertRaises(ValueError):
                observations(self.cfg, data, identities(data))
        del self.rows[4]
        data = self.read()
        with self.assertRaisesRegex(ValueError, "SQL control"):
            observations(self.cfg, data, identities(data))

    def test_conflicting_native_ids_across_weeks(self):
        self.cfg.facts["inputs"]["weekly_retail"]["row_identity"] = "source_id"
        key = self.cfg.facts["field_groups"]["retail"]["row_id"]
        for line in self.rows:
            if line["kind"] == "retail":
                line["row"][key] = line["row"]["model_code"]
        data = self.read()
        with self.assertRaisesRegex(ValueError, "Source ID conflict"):
            observations(self.cfg, data, identities(data))

    def test_invalid_inputs(self):
        for index, field, value in ((1, "own", "false"), (1, "category_code", "TV"), (3, "dt_week", "5"),
                                    (3, "model_code", "unknown"), (1, "version", "different")):
            self.rows = example(self.cfg)
            self.rows[index]["row"][field] = value
            with self.assertRaises(ValueError):
                self.read()
        self.rows.pop()
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            self.read()
