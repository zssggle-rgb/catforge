import copy
from pathlib import Path
import tempfile
import unittest

from . import category_metrics, category_route, category_stage
from .test_material_update import product


class CategoryTests(unittest.TestCase):
    def test_model_usage_counts_retry_and_unchanged_separately(self):
        from types import SimpleNamespace
        from .category_worker import model_usage, write
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write(root / "facts-check.json", dict(changed=["A"]))
            for rel, sku, n in (("candidates/new", "A", 2), ("incomplete/old", "A", 1),
                                ("candidates/new", "B", 0), ("candidates/new", "C", 1)):
                folder = root / rel / sku
                folder.mkdir(parents=True)
                write(folder / "receipt.json", dict(metrics=dict(issued=n, reused=5-n,
                      metered=n, usage=dict(total_tokens=100*n))))
            write(root / "p1", dict(usage=dict(calls=dict(read=2, read_reused=4, read_failed=1),
                                               tokens=dict(total_tokens=42))))
            write(root / "f6", dict(model_calls=0))
            flow = SimpleNamespace(name="new", root=root, manifest=lambda key: root / key)
            report = model_usage(flow, ["p1", "f6"])
            self.assertEqual(report["unchanged_issued"], ["C"])
            self.assertEqual(report["profiles"]["A"]["reported_tokens"], 300)
            self.assertEqual(report["profiles"]["B"]["reused"], 5)
            self.assertEqual(report["stages"], {"p1": dict(issued=3, reused=4, reported_tokens=42)})

    def test_explicit_brand_promotion_and_grant_partition(self):
        prior = dict(own=["A"], competitors=["B", "C", "D", "E"])
        report = dict(grant=dict(own=["A", "B", "C", "D", "N"], competitors=["E"]),
                      reassigned=["B", "C", "D"], added=["N"])
        cfg = dict(supplemental_competitors=["C"], expert_members=dict(own=[], competitors=["D", "E"]))
        category_stage.expand(cfg, prior, report)
        self.assertEqual(cfg["expert_members"], dict(own=["D", "N"], competitors=["E"]))
        self.assertEqual(cfg["supplemental_competitors"], [])
        self.assertEqual(cfg["supplemental_pool_own"], ["C"])
        self.assertEqual(cfg["promoted_candidates"], ["B"])
        category_stage.expand(cfg, report["grant"], dict(report, added=[], reassigned=[]))
        self.assertEqual(cfg["promoted_candidates"], ["B"])
        with self.assertRaises(ValueError):
            category_stage.expand({}, prior, dict(report, reassigned=["A", "B", "C", "D"]))
        with self.assertRaises(ValueError):
            category_stage.expand({}, prior, dict(report, reassigned=["C", "D"]))

    def test_role_projection_rebinds_only_checked_increment(self):
        from tools.fact_graph.review import hash_of
        manifest = dict(peer_hashes={"X": "old"})
        peer = dict(role_filter=dict(reason="both_own", excluded=[["x","y"]],
                                     promoted=["x"], source_sha256="wrong"))
        with self.assertRaises(ValueError):
            category_stage.refresh_peer_digest(manifest, "X", peer)
        peer["role_filter"]["source_sha256"] = "old"
        category_stage.refresh_peer_digest(manifest, "X", peer)
        self.assertEqual(manifest["peer_hashes"]["X"], hash_of(peer))

    def test_reclassification_preserves_models_and_reverse_evidence(self):
        from types import SimpleNamespace
        row = dict(brand_name="Brand", model_name="Model", own=False, in_pool=True, status="matched")
        item = dict(product(), own=True)
        updated = dict(row, own=True)
        grant = category_metrics.membership({"A": row}, {"A": item}, {"A": updated}, {}, {"A"})
        self.assertEqual(grant["own"], ["A"])
        with self.assertRaises(ValueError):
            category_metrics.membership({"A": dict(row, model_name="X")}, {"A": item}, {"A": updated}, {}, {"A"})
        rows = [dict(anchor=k, peer=v) for k, v in ("AB", "BA", "AC", "CA")]
        ev = SimpleNamespace(domain=dict(ranks=rows), pool=dict(summary={}))
        category_metrics.reclassify(ev, dict(A=updated, B=row, C=updated))
        self.assertEqual(ev.domain["ranks"], [rows[0]])
        self.assertEqual(ev.domain["reverse_evidence"], [rows[1]])

    def test_only_own_to_own_edges_leave_approved_peer_projection(self):
        from .release import filter_peers
        rows = [dict(anchor="A", peer=k) for k in "BCDE"]
        original = dict(edges=rows, index=dict(outgoing={"A": list("BCDE")}))
        graph = dict(peer_increment=original)
        filter_peers(graph, {"A", "B"}, {"B"})
        revised = graph["peer_increment"]
        self.assertEqual(revised["index"]["outgoing"]["A"], list("CDE"))
        self.assertEqual(revised["role_filter"]["excluded"], [["A", "B"]])
        self.assertEqual(len(original["edges"]), 4)
        with self.assertRaises(ValueError):
            filter_peers(graph, {"A", "B", "C"}, {"C"})

    def test_verified_roles_only(self):
        row = dict(brand_name="Brand", model_name="Model", own=False, in_pool=True, status="matched")
        roster = {"A": row, "X": {}}
        gaps = {"X": "no_source_row"}
        self.assertEqual(category_metrics.membership({}, {"A": product()}, roster, gaps),
                         dict(own=[], competitors=["A"]))
        for old, source in [({"X": {}}, roster), ({"A": dict(row, own=True)}, roster),
                            ({}, dict(roster, A=dict(row, own=None))),
                            ({}, dict(roster, A=dict(row, model_name="Another")))]:
            with self.assertRaises(ValueError):
                category_metrics.membership(old, {"A": product()}, source, gaps)
        with self.assertRaises(ValueError):
            category_metrics.membership({}, {"A": product()}, roster, {})

    def test_expansion_has_no_legacy_edges_or_role_movement(self):
        prior = dict(own=["A"], competitors=["B"])
        cfg = dict(supplemental_own=["A"])
        report = dict(grant=dict(own=["A", "C"], competitors=["B", "D"]), added=["D", "C"])
        category_stage.expand(cfg, prior, report)
        self.assertEqual(cfg["expert_members"], dict(own=["C"], competitors=["D"]))
        self.assertEqual(cfg["supplemental_own"], ["A"])
        new = copy.deepcopy(cfg)
        category_stage.expand(new, report["grant"], dict(report, added=[]))
        self.assertEqual(cfg, new)
        with self.assertRaises(ValueError):
            category_stage.expand(cfg, prior, dict(report, added=["D"]))
        with self.assertRaises(ValueError):
            category_stage.expand(cfg, prior, dict(grant=dict(own=["A", "B"], competitors=[]), added=[]))

    def test_ambiguous_service_scope_is_never_published(self):
        data = dict(categories={"TV": dict(pending=[dict(sku="A", route="first_profile")])})
        self.assertFalse(category_route.routes(data, {}))
        rule = dict(scope="checked_category", review_status="approved", reference="decision", categories=["TV"])
        cfg = dict(category_refresh=rule, categories={"TV": {}})
        for route in ("first_profile", "review", "check_grant"):
            data["categories"]["TV"]["pending"][0]["route"] = route
            self.assertEqual(category_route.routes(data, cfg), {"TV": {"A"}})
        data["categories"]["TV"]["pending"] = []
        self.assertFalse(category_route.routes(data, cfg))
        rule["categories"] = ["WASHER"]
        with self.assertRaises(ValueError):
            category_route.routes(data, cfg)

    def test_raw_subset_keeps_ledger_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw"
            target = Path(tmp) / "records"
            rows = ['{"kind":"header"}', '{"kind":"roster","row":{"model_code":"A"}}',
                    '{"kind":"roster","row":{"model_code":"B"}}', '{"kind":"end"}']
            raw.write_text("\n".join(rows))
            category_metrics.subset(raw, target, {"A"})
            self.assertEqual(target.read_text().splitlines(), [rows[0], rows[1], rows[3]])
            with self.assertRaises(FileExistsError):
                category_metrics.subset(raw, target, {"A"})
