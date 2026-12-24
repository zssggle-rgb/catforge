import json
import tempfile
import unittest
from pathlib import Path

from review import ReviewGraph, canonical, ident, load_config, materialize, review_sql


ROOT = Path(__file__).resolve().parents[2] / "configs/fact-graph"


def sample(cfg):
    sp = cfg["inputs"]["sku_selling_points"]
    row = {t.format(slot=s): None for s in range(1, 14) for t in sp["slot_columns"].values()}
    row.update(id=9, model_code="X01", model_name="Example", brand="Example", data_period="2026-10",
               category=sp["category_filter"]["values"][0], updated_at="2026-11-01",
               slot1_title="产品定位", slot3_title="目标人群", slot4_title="节能", slot9_desc="静音")
    dim = dict.fromkeys(cfg["inputs"]["sku_attributes"]["parameter_fields"])
    dim.update(model_code="X01", model_name="Example", brand_code="001", brand_name="Example",
               sub_brand_code="-", sub_brand_name=None, energy_level="1", write_time="2026-11-01")
    week = dict(id=6, model_code="X01", channel_type="online", dt_week=47, dt_year=2026,
                sale_num=2, sale_amt="6.60")
    return {"sku_selling_points": [row], "sku_attributes": [dim], "weekly_retail": [week]}


class ReviewTests(unittest.TestCase):
    def test_weekly_counts_each_full_row_once_and_preserves_all_occurrences(self):
        cfg, model = load_config(ROOT / "washer.json")
        data = sample(cfg)
        row = data["weekly_retail"][0]
        del row["id"]
        data["weekly_retail"] = [row, dict(row, sale_num=4), dict(reversed(list(row.items())))]
        def weekly():
            g = ReviewGraph(cfg, model)
            g.build(data)
            return next(n for n in g.nodes.values() if n["kind"] == "weekly_retail")
        node = weekly()
        self.assertEqual(node["data"]["quantity_units"], "6")
        self.assertEqual(node["data"]["amount_cny"], "13.20")
        self.assertEqual(node["data"]["average_price_cny"], "2.20")
        self.assertEqual(sorted(node["evidence"]["content_sha256_counts"].values()), [1, 2])
        self.assertEqual(node["evidence"]["excluded_duplicate_rows"], 1)
        data["weekly_retail"].reverse()
        self.assertEqual(weekly(), node)
        cfg["inputs"]["weekly_retail"]["row_identity"] = "bad"
        with self.assertRaisesRegex(ValueError, "Unknown weekly"):
            weekly()

    def test_refrigerator_equal_sales_are_not_a_duplicate_key(self):
        cfg, model = load_config(ROOT / "refrigerator.json")
        data = sample(cfg)
        row = data["weekly_retail"][0]
        del row["id"]
        row.update(price="3.30", write_time="2026-12-14 09:00:00")
        data["weekly_retail"] = [
            row, dict(row), dict(row), dict(row, write_time="2026-12-14 10:00:00"),
            dict(row, sale_amt="8.40"), dict(row, channel_type="other"),
        ]
        graph = ReviewGraph(cfg, model)
        graph.build(data)
        by_channel = {n["data"]["channel"]: n for n in graph.nodes.values() if n["kind"] == "weekly_retail"}
        online = by_channel["online"]
        self.assertEqual(online["data"]["quantity_units"], "6")
        self.assertEqual(online["data"]["amount_cny"], "21.60")
        self.assertEqual(online["data"]["average_price_cny"], "3.60")
        self.assertEqual(online["evidence"]["excluded_duplicate_rows"], 2)
        self.assertEqual(by_channel["other"]["data"]["quantity_units"], "2")

    def test_weekly_native_ids_keep_distinct_rows_and_ignore_exact_replays(self):
        cfg, model = load_config(ROOT / "air-conditioner.json")
        cfg["inputs"]["weekly_retail"]["row_identity"] = "source_id"
        data = sample(cfg)
        row = data["weekly_retail"][0]
        data["weekly_retail"] = [row, dict(row), dict(row, id=7)]
        graph = ReviewGraph(cfg, model)
        graph.build(data)
        node = next(n for n in graph.nodes.values() if n["kind"] == "weekly_retail")
        self.assertEqual(node["data"]["quantity_units"], "4")
        self.assertEqual(node["data"]["amount_cny"], "13.20")
        self.assertEqual(node["evidence"]["row_ids"], [6, 7])
        self.assertEqual(node["evidence"]["repeated_row_ids"], [[6, 2]])
        self.assertEqual(node["evidence"]["excluded_duplicate_rows"], 1)

    def test_repeated_missing_sales_stay_unknown(self):
        cfg, model = load_config(ROOT / "washer.json")
        data = sample(cfg)
        row = data["weekly_retail"][0]
        row["sale_num"] = None
        data["weekly_retail"].append(dict(row))
        graph = ReviewGraph(cfg, model)
        graph.build(data)
        node = next(n for n in graph.nodes.values() if n["kind"] == "weekly_retail")
        self.assertIsNone(node["data"]["quantity_units"])
        self.assertIsNone(node["data"]["average_price_cny"])
        self.assertEqual(node["data"]["amount_cny"], "6.60")

    def test_approved_rows_preserve_individual_period_and_require_complete_roster(self):
        cfg, model = load_config(ROOT / "air-conditioner.json")
        data = sample(cfg)
        row = data["sku_selling_points"][0]
        row["data_period"] = "2026-09"
        cfg["sku_scope"]["manufacturer_rows"] = {"X01": {"row_id": 9, "period": "2026-09"}}
        self.assertIn("('X01', '9', '2026-09')", review_sql(cfg))
        graph = ReviewGraph(cfg, model)
        graph.build(data)
        self.assertEqual({r["period"] for r in graph.selling_point_rows}, {"2026-09"})
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            ReviewGraph(cfg, model).build({**data, "sku_selling_points": []})
        row["id"] = 8
        with self.assertRaisesRegex(ValueError, "selected row"):
            ReviewGraph(cfg, model).build(data)

    def test_same_model_across_categories(self):
        brands, skus = [], []
        for file in ("air-conditioner", "refrigerator"):
            cfg, model = load_config(ROOT / (file + ".json"))
            g = ReviewGraph(cfg, model)
            g.build(sample(cfg))
            self.assertEqual([r["slot"] for r in g.selling_point_rows], [1, 3, 4, 9])
            self.assertEqual(g.selling_point_rows[2]["display_rank"], 1)
            self.assertEqual(g.selling_point_rows[2]["title"], "节能")
            by_kind = {n["kind"]: n for n in g.nodes.values()}
            self.assertEqual(by_kind["weekly_retail"]["data"]["average_price_cny"], "3.30")
            self.assertIn("positioning", by_kind)
            self.assertIn("audience_text", by_kind)
            self.assertNotIn("sub_brand", by_kind)
            brands.append(by_kind["brand"]["id"])
            skus.append(by_kind["sku"]["id"])
            self.assertTrue(all(e["from"] in g.nodes and e["to"] in g.nodes for e in g.edges.values()))
            self.assertIn(cfg["inputs"]["weekly_retail"]["table"].split(".")[1], review_sql(cfg))
        self.assertEqual(brands[0], brands[1])
        self.assertNotEqual(skus[0], skus[1])

    def test_missing_quantity_and_unknown_brand(self):
        cfg, model = load_config(ROOT / "refrigerator.json")
        data = sample(cfg)
        data["weekly_retail"][0]["sale_num"] = None
        data["sku_attributes"][0]["brand_code"] = "-"
        g = ReviewGraph(cfg, model)
        g.build(data)
        self.assertFalse(any(e["kind"] == "brand_sku" for e in g.edges.values()))
        sale = next(n for n in g.nodes.values() if n["kind"] == "weekly_retail")
        self.assertIsNone(sale["data"]["average_price_cny"])

    def test_invalid_source_and_conflicting_row_ids(self):
        cfg, model = load_config(ROOT / "air-conditioner.json")
        cfg["inputs"]["weekly_retail"]["row_identity"] = "source_id"
        data = sample(cfg)
        data["weekly_retail"].append(dict(data["weekly_retail"][0], sale_amt="7.10"))
        with self.assertRaisesRegex(ValueError, "duplicate weekly"):
            ReviewGraph(cfg, model).build(data)
        data["sku_selling_points"][0]["category"] = "different"
        with self.assertRaisesRegex(ValueError, "outside"):
            ReviewGraph(cfg, model).build(data)
        with self.assertRaises(ValueError):
            ident("table;drop table")

    def test_portable_output_and_scope(self):
        cfg_path = ROOT / "refrigerator.json"
        cfg, _ = load_config(cfg_path)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.jsonl"
            source.write_text("".join(canonical({"input": key, "table": cfg["inputs"][key]["table"], "row": row})+"\n"
                                      for key, rows in sample(cfg).items() for row in rows))
            first = materialize(cfg_path, source, root / "first")
            second = materialize(cfg_path, source, root / "second")
            self.assertEqual(first, second)
            self.assertEqual(first["omitted_inputs"], ["competitor_prices", "market_order_prices"])
            self.assertEqual(first["nodes"]["selling_point"], 2)
            self.assertEqual(first["selling_point_table_rows"], 4)
            with self.assertRaises(ValueError):
                materialize(cfg_path, source, root / "first")
            source.write_text(json.dumps({"input":"sku_attributes","table":"wrong","row":{}}))
            with self.assertRaisesRegex(ValueError, "mapping"):
                materialize(cfg_path, source, root / "wrong")


if __name__ == "__main__":
    unittest.main()
