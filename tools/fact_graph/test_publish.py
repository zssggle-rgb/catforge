import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import prices
import publish
from release import freeze_core
from review import canonical, load_config, materialize
from test_review import ROOT, sample


class GraphCodeTests(unittest.TestCase):
    def test_category_identifiers_use_the_native_graph_path_convention(self):
        template = "{category_code}-industry-knowledge"
        self.assertEqual(publish.format_graph_code(template, {"category_code": "ELECTRIC_WATER_HEATER"}),
                         "electric-water-heater-industry-knowledge")
        self.assertEqual(publish.format_graph_code(template, {"category_code": "TV"}), "tv-industry-knowledge")
        with self.assertRaisesRegex(ValueError, "Invalid graph code"):
            publish.format_graph_code(template, {"category_code": "INVALID/CODE"})


class FactReleaseTests(unittest.TestCase):
    def test_bounded_queries_include_external_proofs_and_check_conflicts(self):
        self.assertEqual(list(publish.proof_batches(["a", "b", "c"], 8)), ["'a','b'", "'c'"])
        self.assertEqual(list(publish.proof_batches(["a'b", "甲"], 7)), ["'a''b'", "'甲'"])
        with self.assertRaises(ValueError):
            list(publish.proof_batches(["甲"], 4))
        self.build(self.end)
        p = publish.Projection(*publish.load_package(self.config, self.package))
        slug = "sources/external"
        p.required.add(slug)
        p.proofs[slug] = ["source", "other", "id", "proof"]
        brain = Mock()
        brain.sql.return_value = ""
        with self.assertRaisesRegex(ValueError, "Referenced fact page missing"):
            p.missing(brain)
        self.assertIn("and slug in (", brain.sql.call_args.args[0])
        self.assertIn("'sources/external'", brain.sql.call_args.args[0])
        brain.sql.return_value = canonical([slug, *p.proofs[slug], "deleted"])
        with self.assertRaisesRegex(ValueError, "Existing page differs"):
            p.missing(brain)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = ROOT / "air-conditioner.json"
        self.cfg, _ = load_config(self.config)
        self.core = self.root / "core"
        self.core.write_text("".join(canonical({"input": kind, "table": self.cfg["inputs"][kind]["table"],
                                                "row": row}) + "\n"
                                     for kind, rows in sample(self.cfg).items() for row in rows))
        materialize(self.config, self.core, self.root / "review")
        self.review = self.root / "review/manifest.json"
        self.price_file = self.root / "prices"
        self.kinds = self.cfg["publication_scope"]["price_inputs"]
        self.end = [{"complete": kind, "binding": prices.bind(self.cfg, ["X01"])} for kind in self.kinds]
        self.package = self.root / "package"

    def observation(self, kind, rid, **overrides):
        cols = self.cfg["field_groups"]["price"]
        spec = self.cfg["inputs"][kind]
        raw = dict.fromkeys([*cols.values(), *spec["additional_fields"]])
        values = {"row_id": rid, "date": "2026-10-12", "sku": "X01", "model": "Example", "brand": "Example",
                  "category": self.cfg["category"]["price_labels"][0], "page_price_cny": 0, **overrides}
        raw.update({cols[k]: v for k, v in values.items()})
        return {"input": kind, "table": spec["table"], "row": raw}

    def build(self, data):
        self.price_file.write_text("".join(canonical(row) + "\n" for row in data))
        return materialize(self.config, self.core, self.package, price_snapshot=self.price_file,
                           reviewed_manifest=self.review)

    def test_price_evidence_and_scope(self):
        kind = self.kinds[0]
        result = self.build([self.observation(kind, 1), self.observation(kind, 2, sku="Y"),
                             self.observation(kind, 3, model="Other"), self.observation(kind, 4, sku=None),
                             *self.end])
        self.assertEqual(result["nodes"]["sku"], 1)
        self.assertEqual(result["nodes"][kind], 4)
        self.assertEqual(result["edges"]["sku_" + kind], 1)
        self.assertEqual(result["input_rows"][self.kinds[1]], 0)
        self.assertEqual(set(result["price_match_counts"]),
                         {kind + "." + x for x in ("matched", "outside_roster", "conflict", "unknown_code")})
        package = publish.load_package(self.config, self.package)
        node = next(n for n in package[2] if n["kind"] == kind)
        self.assertEqual(node["data"]["page_price_cny"], 0)
        self.assertEqual(node["evidence"]["source_table"], self.cfg["inputs"][kind]["table"])

    def test_price_query_with_only_a_named_sku_pool(self):
        self.cfg["category"]["price_labels"] = []
        sql = prices.price_query(self.cfg, {"X01"})
        self.assertNotIn("IN ()", sql)
        self.assertNotIn("OR `category` IN", sql)
        self.assertIn("`model_code` IN", sql)

    def test_reject_partial_wrong_conflicting_or_duplicate_snapshot(self):
        obs = self.observation(self.kinds[0], 3)
        for rows in ([obs], [*self.end, obs], [{**self.end[0], "binding": "wrong"}, self.end[1]],
                     [obs, obs, *self.end], [self.observation(self.kinds[0], 4, date="2099-01-02"), *self.end]):
            with self.subTest(rows=len(rows)), self.assertRaises(ValueError):
                self.build(rows)
        self.core.write_text(self.core.read_text() + "\n")
        with self.assertRaises(ValueError):
            self.build(self.end)

    def test_projection_and_full_readback(self):
        self.build(self.end)
        p = publish.Projection(*publish.load_package(self.config, self.package))
        brain = Mock()
        brain.sql.side_effect = ["", ""]
        self.assertEqual(p.missing(brain), (set(p.pages), set(p.links)))
        pages = "\n".join(canonical([slug, *proof, None]) for slug, proof in p.proofs.items())
        edges = "\n".join(canonical([*key, value]) for key, value in p.links.items())
        brain.sql.side_effect = [pages, edges]
        self.assertEqual(p.missing(brain), (set(), set()))
        brain.sql.side_effect = [pages, edges.replace("包含型号", "wrong")]
        with self.assertRaisesRegex(ValueError, "native link"):
            p.missing(brain)
        brain.sql.side_effect = [pages.replace('"source"', '"note"')]
        with self.assertRaisesRegex(ValueError, "Existing page"):
            p.missing(brain)
        node_file = self.package / self.cfg["outputs"]["nodes"]
        node_file.write_text(node_file.read_text() + " ")
        with self.assertRaisesRegex(ValueError, "digest"):
            publish.load_package(self.config, self.package)

    def test_configured_extraction(self):
        calls = []
        def pg(argv, *, input, stdout, env, check):
            calls.append((env["PGDATABASE"], input.decode()))
            if len(calls) == 1:
                stdout.write(self.core.read_bytes())
        with patch.dict(os.environ, CATFORGE_RETAIL_PG_DSN="retail", CATFORGE_MANUFACTURER_PG_DSN="manufacturer"), \
                patch("release.subprocess.run", side_effect=pg):
            freeze_core(self.cfg, self.root / "captured")
        self.assertEqual([r[0] for r in calls], ["manufacturer", "retail"])
        self.assertIn("'X01'", calls[1][1])
        self.assertNotIn("model_point_comparison", calls[1][1])
        self.assertIn("READ ONLY", calls[1][1])
        q = prices.price_query(self.cfg, ["X01"])
        self.assertIn("READ ONLY", q)
        self.assertEqual(q.count("'complete'"), 2)
        with self.assertRaises(ValueError):
            prices.price_query(self.cfg, [])
        with self.assertRaises(ValueError):
            prices.sql_name("id)")

    def test_wrong_target_and_review_mode(self):
        with self.assertRaisesRegex(ValueError, "complete release"):
            publish.load_package(self.config, self.review.parent)
        self.build(self.end)
        with patch.object(publish.Target, "load", return_value=Mock(name="other")), \
                self.assertRaisesRegex(ValueError, "Target name"):
            publish.execute("publish", self.config, self.package, Path("mock"))

    def test_native_write_and_client_bidirectional_proof(self):
        self.build(self.end)
        p = publish.Projection(*publish.load_package(self.config, self.package))
        brain = Mock(home=self.root)
        brain.t.gbrain_bin, brain.t.expected_brain_id = "/bin/gbrain", "mock-instance"
        def native(args, **kwargs):
            with Path(args[-2]).open() as f:
                self.assertEqual({json.loads(line)["slug"] for line in f}, set(p.pages))
            with Path(args[-1]).open() as f:
                links = [json.loads(line) for line in f]
            self.assertEqual(len(links), len(p.links))
            self.assertTrue(all(r["from_source_id"] == p.source and r["link_source"] == p.tag for r in links))
        with patch("publish.subprocess.run", side_effect=native):
            p.write(brain, set(p.pages), set(p.links))
        def query(tool, *, slug, **kwargs):
            if tool == "get_page":
                return {"slug": slug, "source_id": p.source,
                        "compiled_truth": p.pages[slug]["content"].split("---\n\n", 1)[1]}
            if tool == "get_links" and "cursor" not in kwargs:
                return [{"to_slug": "other", "next_cursor": "next"}]
            return [{"from_slug": p.example[0], "to_slug": p.example[1]}]
        client = Mock()
        client.call.side_effect = query
        p.check_client(client)
        self.assertEqual(client.call.call_count, 6)

    def test_execution_resume_idempotence_and_immutable_version(self):
        self.build(self.end)
        target = Mock(source="default", expected_brain_id="example")
        target.name = self.cfg["publish"]["expected_target_name"]
        brain = Mock(home=self.root)
        brain.preflight.return_value = {"action": "reuse"}
        brain.sql.return_value = ""
        calls = []
        def fill(projection, target_brain, pages, links):
            calls.append((len(pages), len(links)))
            page_rows = "\n".join(canonical([slug, *proof, None]) for slug, proof in projection.proofs.items())
            edge_rows = "\n".join(canonical([*key, value]) for key, value in projection.links.items())
            target_brain.sql.side_effect = lambda query: edge_rows if "from links" in query else page_rows
        with patch.object(publish.Target, "load", return_value=target), patch("publish.Brain", return_value=brain), \
                patch("publish.connect_team") as connect, patch.object(publish.Projection, "check_client") as check_client, \
                patch.object(publish.Projection, "write", new=fill):
            def run(action):
                return publish.execute(action, self.config, self.package, Path("mock"))
            with self.assertRaisesRegex(ValueError, "Missing native"):
                run("verify")
            cfg, manifest, nodes, edges = publish.load_package(self.config, self.package)
            p = publish.Projection(cfg, manifest, nodes, edges)
            timings = {}
            connect.reset_mock()
            before_verify = Mock()
            after_verify = Mock(return_value={})
            with patch.object(publish, "perf_counter", side_effect=[10, 13.5]):
                first = publish.deliver("publish", cfg, manifest, p, Path("mock"), after_verify,
                                        timings=timings, before_verify=before_verify)
            self.assertEqual(first["status"], "verified")
            self.assertEqual(timings["native_write"], 3.5)
            connect.assert_called_once_with(brain.endpoint, brain.handoff, target.expected_brain_id, target.source)
            before_verify.assert_called_once_with(brain, connect.return_value)
            check_client.assert_called_once_with(connect.return_value)
            after_verify.assert_called_once_with(brain, connect.return_value, p)
            again = publish.deliver("publish", cfg, manifest, p, Path("mock"), timings=timings)
            self.assertEqual(again["pages_missing_before"], 0)
            self.assertEqual(timings["native_write"], 0)
            self.assertEqual(run("verify")["links_missing_before"], 0)
            self.assertEqual(len(calls), 1)
            manifest = self.package / "manifest.json"
            obj = json.loads(manifest.read_text())
            obj["source_sha256"] = "changed"
            manifest.write_text(canonical(obj))
            with self.assertRaisesRegex(ValueError, "different inputs"):
                run("publish")

    def test_mysql_snapshot_uses_private_profile_and_atomic_output(self):
        profile = self.root / "mysql.json"
        profile.write_text(canonical({"password_env": "CF_TEST_PASS", "host": "localhost", "port": 3306,
                                      "user": "test", "database": "test", "charset": "utf8mb4"}))
        def mysql(command, *, input, stdout, env, check):
            self.assertIn("--ssl-mode=REQUIRED", command)
            self.assertNotIn("mock-secret", repr(command))
            self.assertIn(b"READ ONLY", input)
            self.assertEqual(env["MYSQL_PWD"], "mock-secret")
            stdout.write(b"two complete feeds")
        with patch.dict(os.environ, CATFORGE_PRICE_MYSQL_PROFILE=str(profile), CF_TEST_PASS="mock-secret"), \
                patch("prices.subprocess.run", side_effect=mysql):
            prices.extract(self.cfg, ["X01"], self.price_file)
            self.assertEqual(self.price_file.read_text(), "two complete feeds")
            with self.assertRaises(FileExistsError):
                prices.extract(self.cfg, ["X01"], self.price_file)


if __name__ == "__main__":
    unittest.main()
