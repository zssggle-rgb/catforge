import json
import tempfile
import unittest
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of
from .evidence import Evidence
from .package import compile_files, verify, write_package
from .indicators import CODES
from .measures import quotes, share, trend
from .pool import fields, main, material_sql, select_pool
from .published import _peer_index, choice_index, common_weeks, read_current, read_metric, seal
from .release import activate, audit
from .sources import configuration, read_extract
from .test_availability import inventory
from .test_checker_policy import rules
from .test_evidence import feedback, listing, upstream
from .test_sources import example, save_input


class PoolTests(unittest.TestCase):
    def test_peer_evidence_and_direction(self):
        members = {k: dict(model_name=k, own=k == "A", in_pool=k != "A", brand_name=k) for k in "PABC"}
        edges = [dict(anchor="P", peer=k, version="v", category_code="REFRIGERATOR",
                      sources=dict(anchor=dict(model="P", sku="P"), peer=dict(model=k, sku=k))) for k in "ABC"]
        scope = dict(category_code="REFRIGERATOR")
        graph = dict(schema="peer-purchase-v1", edges=edges, scope=scope, version="v",
                     approval=dict(decision="approved", reference="owner", relations_sha256="x", report_sha256="y"),
                     index=dict(outgoing={"P": list("ABC")}, incoming={k: ["P"] for k in "ABC"}))
        group = dict(scope=scope, peer_increment=graph)
        result, versions = {("B", "P"): "existing"}, {}
        _peer_index(group, members, result, versions)
        self.assertEqual(result["B", "P"], "existing")
        self.assertEqual(result["P", "A"]["evidence_id"], hash_of(graph) + "/P/A")
        self.assertNotIn(("A", "P"), result)
        with self.assertRaises(ValueError):
            _peer_index(group, members, result, {})
        members["P"]["own"] = True
        with self.assertRaises(ValueError):
            _peer_index(group, members, {}, {})
        members["A"].update(own=False, in_pool=True)
        reclassified = {}
        _peer_index(group, members, reclassified, {})
        self.assertEqual(reclassified, {k: v for k, v in result.items() if k[0] == "P"})
        members["P"]["in_pool"] = False
        with self.assertRaises(ValueError):
            _peer_index(group, members, {}, {})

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
        self.rows[1]["row"].update(in_pool=False, own=False)
        save_input(self.root/"base", self.rows)
        self.root.joinpath("ev").write_text(canonical(self.ev.payload()))
        self.root.joinpath("replay").write_text(canonical(self.replay))
        save_input(self.root/"raw", self.materials)
        main([self.cfg.category, "--input", str(self.root/"base"), "--evidence", str(self.root/"ev"),
              "--replay", str(self.root/"replay"), "--materials", str(self.root/"raw"), "--out", str(self.root/"p")])
        ev = Evidence.read(self.root/"p/pool.ev")
        frozen = read_extract(self.root/"p/input.jsonl", self.cfg)
        self.assertEqual(ev.pool["summary"]["excluded"], {"outside_scope": 1})
        self.assertEqual((ev.voc, ev.domain["ranks"], ev.daily), ([], [], []))
        files = compile_files(self.cfg, frozen, evidence=ev)
        write_package(self.root/"graph", files)
        result = verify(self.root/"graph", self.cfg, frozen, evidence=ev)
        report = json.loads(files["evidence.json"])
        self.assertEqual(report["sources"]["inventory"]["product"], {"manufacturer_only": 1})
        self.assertNotIn("voc", audit(result, frozen, report)["missing"])
        summary = audit(result, frozen, report)
        approval = dict(action="publish", review_status="approved", previous=None,
                        audit_sha256=hash_of(summary), reviewer="test", reference="fixture")
        event = activate(self.root, self.root/"graph", summary, approval, None, "publish")
        history, package = read_current(self.root, self.cfg.category)
        self.assertEqual(seal(history, package)["event"], event)
        self.assertEqual(choice_index(self.root, self.cfg.category, history, package), ({"metric_event": event}, {}))
        self.assertEqual(read_metric(package, "period_units", {"sku": "X"})["matches"], 1)
        self.assertEqual(read_metric(package, "period_units", {"sku": "A"})["matches"], 0)
        self.assertEqual(len([n for n in result[1] if n["kind"] == "source_claim"]), 1)
        self.assertFalse(any(n["id"] == "sku:A" for n in result[1]))
        self.assertTrue(all(n["data"]["denominator"] == 1 for n in result[1] if n["kind"] == "market"))
        self.assertTrue(all(r["sku"] == "X" for r in result[3]))
        self.assertIn("(own IS TRUE OR in_pool IS TRUE)", material_sql(self.cfg))
        self.assertNotIn("slot3_title", material_sql(self.cfg))

    def test_own_outside_monitoring_and_overlap(self):
        for monitored in (False, True):
            self.rows[1]["row"]["in_pool"] = monitored
            save_input(self.root/"base", self.rows)
            self.base = read_extract(self.root/"base", self.cfg)
            ev = self.select()
            self.assertEqual(ev.pool["summary"]["scope_rule"], "own_or_in_pool")
            files = compile_files(self.cfg, self.base, evidence=ev)
            roster = [json.loads(line) for line in files["roster.jsonl"].splitlines()]
            self.assertEqual([(r["model_code"], r["in_pool"]) for r in roster if r["own"]], [("A", monitored)])
            self.assertEqual(len(files["weekly.jsonl"].splitlines()), 4)
            if not monitored:
                ev.pool["summary"].pop("scope_rule")
                with self.assertRaisesRegex(ValueError, "Invalid analysis scope"):
                    compile_files(self.cfg, self.base, evidence=ev)
        self.ev.inventory[0]["claims"] = []
        self.assertEqual(set(self.select().pool["profiles"]), {"X"})

    def test_no_claim_or_removed_peer(self):
        self.replay["packets"][0]["corrected"]["A"] = []
        self.assertEqual(self.select().domain["ranks"], [])
        self.ev.inventory[1]["claims"] = []
        self.assertEqual(set(self.select().pool["profiles"]), {"A"})
        self.ev.inventory[0]["claims"][0]["filled"] = False
        with self.assertRaisesRegex(ValueError, "No eligible"):
            self.select()

    def test_only_monitored_non_own_peers_and_voc_backlog(self):
        rank = self.ev.domain["ranks"][0]
        self.ev.domain["ranks"].extend([dict(rank, anchor="X", peer="A"), dict(rank, peer="outside")])
        self.ev.domain["skus"]["outside"] = dict(self.ev.domain["skus"]["X"])
        for history in self.replay["packets"][0].values():
            history["X"] = ["A"]
            history["A"].append("outside")
        ev = self.select()
        self.assertEqual(ev.domain["ranks"], [rank])
        self.assertEqual(ev.domain["reverse_evidence"], [dict(rank, anchor="X", peer="A")])
        files = compile_files(self.cfg, self.base, evidence=ev)
        nodes = list(map(json.loads, files["nodes.jsonl"].splitlines()))
        self.assertEqual(sum(n["kind"] == "choice" and n["data"].get("reverse_only", False) for n in nodes), 1)
        self.assertFalse(any(r["keys"].get("peer") == "A" for r in
                             map(json.loads, files["measures.jsonl"].splitlines())))
        ev.domain["reverse_evidence"].append(rank)
        with self.assertRaisesRegex(ValueError, "Invalid reverse evidence"):
            compile_files(self.cfg, self.base, evidence=ev)
        ev.domain["reverse_evidence"].pop()
        sources = {n["id"]: n["data"]["status"] for n in nodes if n["kind"] == "source"}
        self.assertEqual([s for s, status in sources.items() if status == "deferred"], ["source:voc"])
        self.assertEqual(sources["source:voc_scope"], "supporting")
        self.assertFalse(set(sources) & {"source:" + s for s in (
            "reviews", "benefits", "portfolio", "successor", "manual", "extras", "calendar", "reconciliation")})
        ev.domain["ranks"].append(dict(rank, anchor="X", peer="A"))
        with self.assertRaisesRegex(ValueError, "Invalid competitor"):
            compile_files(self.cfg, self.base, evidence=ev)

    def test_bands_are_bound_to_the_market_edition(self):
        ev = self.select()
        basis = dict(period="26W01", facts=ev.domain["facts"], battle=ev.domain["battle"],
                     channels=["平台电商"], cuts={"market": [3200]}, labels={"market": ["低于3200", "3200及以上"]})
        ev.domain["segmentation"] = basis
        ev.pool["summary"]["market_basis_sha256"] = hash_of(basis)
        files = compile_files(self.cfg, self.base, evidence=ev)
        result = read_metric(files, "price_bands", {"week": "26W02", "group": "pool"})
        row = result["observations"][0]
        self.assertEqual(row["value"], {"market｜低于3200": "14.00", "market｜3200及以上": "12.00"})
        self.assertIn(hash_of(basis), row["evidence"])
        self.assertIn("band_basis:" + hash_of(basis), {n["id"] for n in result["lineage"]["nodes"]})
        basis["cuts"]["market"] = [999]
        with self.assertRaisesRegex(ValueError, "Changed price"):
            compile_files(self.cfg, self.base, evidence=ev)
        basis["period"] = "26W02"
        ev.pool["summary"]["market_basis_sha256"] = hash_of(basis)
        with self.assertRaisesRegex(ValueError, "Unrelated market"):
            compile_files(self.cfg, self.base, evidence=ev)

    def test_annual_coverage_on_existing_approved_relations(self):
        files = compile_files(self.cfg, self.base, evidence=self.select())
        pairs = {(a, b): {"evidence_id": "approved"} for a, b in (("A", "X"), ("X", "A"), ("A", "Z"))}
        def coverage():
            return common_weeks(self.cfg, self.base, files, pairs)["pairs"]
        self.assertEqual(coverage(), [dict(anchor="A", peer="X", evidence_id="approved",
                                           channels={"平台电商": self.base.weeks}, common_positive_weeks=2)])
        for row in self.base.retail + self.base.controls:
            if row["model_code"] == "X":
                row["channel_type"] = "专业电商"
        self.assertEqual(coverage()[0]["common_positive_weeks"], 0)
        self.base.roster[1]["version"] = "v2"
        with self.assertRaisesRegex(ValueError, "roster changed"):
            coverage()
        self.base.weeks.pop(0)
        with self.assertRaisesRegex(ValueError, "continuous"):
            coverage()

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

    def test_measures_and_denominators(self):
        self.ev.daily.append(listing(id=2, shop="自营店", page="70"))
        ev = self.select()
        ev.operators.append(dict(platform="京东商城", shop="示例旗舰店", shop_id="1", operator="hisense",
                                 start="2026-01-01", end="2026-01-31", evidence_id="proof"))
        files = compile_files(self.cfg, self.base, evidence=ev)
        rows = list(map(json.loads, files["measures.jsonl"].splitlines()))
        self.assertEqual({k for r in rows for k in r["values"]}, CODES)
        by = {r["family"]: r["values"] for r in rows}
        self.assertEqual(by["market"]["sample_units"], "26.00")
        self.assertEqual(by["market"]["unit_rank"], {"A": 1, "X": 2})
        self.assertEqual(by["market"]["rank_change"]["A"], 1)
        self.assertEqual(by["battle"]["battle_share"], "53.85")
        self.assertEqual(by["products"]["config_similarity"], "0.00")
        self.assertEqual(by["products"]["claim_difference"]["anchor"], [])
        self.assertEqual(by["competition"]["pair_volume"], "2.00")
        self.assertEqual(by["competition"]["pair_price"], "200.00")
        self.assertEqual(by["competition"]["pair_shift"], "5.00")
        self.assertEqual(by["quality"]["duplicate_rows"], 1)
        self.assertEqual(by["trend"]["period_units"], "25.00")
        self.assertEqual(by["trend"]["weighted_price"], "3200.00")
        self.assertTrue(by["quotes"]["inversion"])
        self.assertEqual(by["quotes"]["channel_gap"], "-29.00")
        self.assertTrue(all(r["evidence_id"] for r in rows))

    def test_no_invented_quotes_or_zeros(self):
        record = dict(conflicting_quotes=False, role="official", active=None, stock=None, platform="京东",
                      shop="旗舰店", sku="A", page_cny="90", monitored_hand_cny=None, evidence_id="1", day="2026-01-01")
        rows = list(quotes([record, dict(record, day="2026-01-10", page_cny="99"),
                            dict(record, stock="0", page_cny="10"), dict(record, conflicting_quotes=True)]))
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0].values["inversion"])
        self.assertEqual(rows[1].values["quote_change"]["official"]["delta"], "9.00")
        self.assertIsNone(share(2, 0))
        self.assertIsNone(trend("A", "JD", ["26W02"], {}).values["period_units"])
