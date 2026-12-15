import json
import tempfile
import unittest
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from .evidence import Evidence
from .package import compile_files, verify, write_package
from .pool import fields, main, material_sql, select_pool
from .release import audit
from .sources import configuration, read_extract
from .test_availability import inventory
from .test_checker_policy import rules
from .test_evidence import feedback, listing, upstream
from .test_sources import example, save_input


class PoolTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        cfg = self.cfg = configuration("REFRIGERATOR")
        self.rows = example(cfg)
        save_input(self.root/"base", self.rows)
        self.base = read_extract(self.root/"base", cfg)
        self.ev = Evidence(cfg.project, cfg.category, [listing()], [], upstream(), [feedback()], "p",
                           rules(), [inventory("A"), inventory("X")])
        params, slots = fields(cfg)
        self.materials = []
        for i, (item, attrs) in enumerate(zip(self.ev.inventory, self.base.attributes)):
            row = dict(model_name=item["model_name"], model_code=item["model_code"], id=i, category="冰箱",
                       brand="example", data_period="2026-01", updated_at="2026-01-11")
            item["claims"] = [dict(model=row["model_name"], brand="example", category="冰箱", filled=True,
                                   id=i, period="2026-01")]
            row.update({v: None for s in slots.values() for v in s.values()})
            row["slot4_title"] = "节能"
            self.materials.extend([dict(source="manufacturer", row=row),
                                   dict(source="attributes", row=dict(attrs, **dict.fromkeys(params, str(i))))])
        self.replay = dict(category_code=cfg.category, manifest="a"*64, weekly=hash_of(self.base.retail),
                           packets=[dict(archived={"A": ["X"]}, baseline={"A": ["X"]}, corrected={"A": ["X"]})])

    def select(self):
        return select_pool(self.cfg, self.base, self.ev, self.materials, self.replay)[0]

    def test_scoped_package_and_history(self):
        self.rows[1]["row"]["in_pool"] = False
        save_input(self.root/"base", self.rows)
        self.root.joinpath("ev").write_text(canonical(self.ev.payload()))
        self.root.joinpath("replay").write_text(canonical(self.replay))
        save_input(self.root/"raw", self.materials)
        main([self.cfg.category, "--input", str(self.root/"base"), "--evidence", str(self.root/"ev"),
              "--replay", str(self.root/"replay"), "--materials", str(self.root/"raw"), "--out", str(self.root/"p")])
        ev = Evidence.read(self.root/"p/pool.ev")
        frozen = read_extract(self.root/"p/input.jsonl", self.cfg)
        self.assertEqual(ev.pool["summary"]["excluded"], {"not_in_pool": 1})
        self.assertEqual((ev.voc, ev.domain["ranks"], ev.daily), ([], [], []))
        files = compile_files(self.cfg, frozen, evidence=ev)
        write_package(self.root/"graph", files)
        result = verify(self.root/"graph", self.cfg, frozen, evidence=ev)
        report = json.loads(files["evidence.json"])
        self.assertEqual(report["sources"]["inventory"]["product"], {"manufacturer_only": 1})
        self.assertNotIn("voc", audit(result, frozen, report)["missing"])
        self.assertFalse(any(n["id"] == "sku:A" for n in result[1]))
        self.assertTrue(all(n["data"]["denominator"] == 1 for n in result[1] if n["kind"] == "market"))
        self.assertTrue(all(r["sku"] == "X" for r in result[3]))
        self.assertIn("in_pool IS TRUE", material_sql(self.cfg))
        self.assertNotIn("slot3_title", material_sql(self.cfg))

    def test_no_claim_or_removed_peer(self):
        self.replay["packets"][0]["corrected"]["A"] = []
        self.assertEqual(self.select().domain["ranks"], [])
        self.ev.inventory[1]["claims"] = []
        self.assertEqual(set(self.select().pool["profiles"]), {"A"})
        self.ev.inventory[0]["claims"][0]["filled"] = False
        with self.assertRaisesRegex(ValueError, "No eligible"):
            self.select()

    def test_reject_changed_evidence(self):
        self.materials[0]["row"]["model_name"] = "wrong"
        with self.assertRaisesRegex(ValueError, "identity"):
            self.select()
        self.materials[0]["row"]["model_name"] = "example-A"
        self.materials[1]["row"]["write_time"] = "changed"
        with self.assertRaisesRegex(ValueError, "Configuration"):
            self.select()
        self.materials[1]["row"]["write_time"] = "2026-01-01"
        self.replay["weekly"] = "other"
        with self.assertRaisesRegex(ValueError, "replay"):
            self.select()
