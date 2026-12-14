import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from pathlib import Path

from .__main__ import main
from .graph import definitions
from .package import compile_files, lineage, validate_links, verify, write_package
from .sources import configuration, read_extract
from .test_sources import example, save_input


class GraphTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "graph"
        self.path = Path(tmp.name) / "frozen"
        self.cfg = configuration("REFRIGERATOR")
        save_input(self.path, example(self.cfg))
        self.data = read_extract(self.path, self.cfg)

    def test_determinism_and_lineage(self):
        files = compile_files(self.cfg, self.data)
        self.assertEqual(files, compile_files(self.cfg, self.data))
        write_package(self.folder, files)
        result = verify(self.folder, self.cfg, self.data)
        forward = lineage(result, "metric:asp", sku="A")
        refs = {n["id"] for n in forward["nodes"]}
        self.assertTrue({"metric:units", "metric:revenue", "definition:asp@1", "rule:amount",
                         "field:retail.sale_amt", "source:retail", "batch:input", "tool:compare_products"} <= refs)
        self.assertNotIn("metric:asp_gap", refs)
        self.assertEqual(len(forward["observations"]), 2)
        back = lineage(result, "source:retail", reverse=True)
        self.assertEqual(sum(n["kind"] == "metric" for n in back["nodes"]), 6)
        self.assertEqual(sum(n["kind"] == "tool" for n in back["nodes"]), 2)
        self.assertFalse(any(n["kind"] == "question" for n in result[1]))
        for start, sku in (("metric:unknown", None), ("metric:asp", "unknown")):
            with self.assertRaises(ValueError):
                lineage(result, start, sku=sku)
        with self.assertRaises(ValueError):
            write_package(self.folder, files)

    def test_invalid_definitions(self):
        for field, value in (("depends", ["unknown"]), ("depends", ["asp"]), ("unit", "元"),
                             ("min_weeks", 2), ("grain", "日"), ("rules", ["missing"]), ("rules", ["week"]),
                             ("reads", ["retail.price"]), ("id", "asp@0")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                cat = deepcopy(self.cfg.catalog)
                next(d for d in cat["definitions"] if d["id"] == "asp@1")[field] = value
                definitions(cat)
        self.cfg.catalog["definitions"].append(self.cfg.catalog["definitions"][0])
        with self.assertRaisesRegex(ValueError, "Multiple active"):
            definitions(self.cfg.catalog)

    def test_independent_validation(self):
        write_package(self.folder, compile_files(self.cfg, self.data))
        original = verify(self.folder, self.cfg, self.data)
        for change in ("dangling", "category", "key"):
            m, n, e, r = deepcopy(original)
            if change == "dangling":
                e[0]["from"] = "missing"
            if change == "category":
                n[0]["category_code"] = "TV"
            if change == "key":
                r[1] = r[0]
            with self.assertRaises(ValueError):
                validate_links(m, n, e, r)

    def test_reject_tampered_ledger_even_with_recomputed_manifest(self):
        files = compile_files(self.cfg, self.data)
        key = "reconciliation.jsonl"
        files[key] += b"{}\n"
        manifest = json.loads(files["manifest.json"])
        manifest["files"][key] = hashlib.sha256(files[key]).hexdigest()
        files["manifest.json"] = json.dumps(manifest).encode()
        write_package(self.folder, files)
        with self.assertRaisesRegex(ValueError, "Replay mismatch"):
            verify(self.folder, self.cfg, self.data)

    def test_missing_report_and_zero_are_distinct(self):
        rows = example(self.cfg)
        rows[3]["row"]["sale_num"] = rows[4]["row"]["units"] = 0
        del rows[-3:-1]
        save_input(self.path, rows)
        files = compile_files(self.cfg, read_extract(self.path, self.cfg))
        a, x = json.loads(files["coverage.json"])["by_sku"]
        self.assertEqual((a["unknown_units"], a["unknown_average_cny"], x["missing"]), ([], ["26W01"], ["26W02"]))

    def test_cli(self):
        base = ["--category", "REFRIGERATOR"]
        paths = ["--input", str(self.path), "--out", str(self.folder)]
        with redirect_stdout(io.StringIO()) as output:
            main(base + ["build"] + paths)
            main(base + ["verify"] + paths)
            main(base + ["trace", "--start", "source:retail", "--reverse"] + paths)
        built, replay, impacted = output.getvalue().splitlines()
        self.assertEqual(built, replay)
        self.assertIn("metric:unit_gap", impacted)
