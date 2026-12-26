import copy
from pathlib import Path
import tempfile
import unittest

from . import category_metrics, category_route, category_stage
from .test_material_update import product


class CategoryTests(unittest.TestCase):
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
