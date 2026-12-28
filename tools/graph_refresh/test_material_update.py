import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from .engine import digest, factory_entries, write
from . import material_factory as factory
from . import material_update as update
from .sources import read


def product():
    return dict(model="Model", brand="Brand", own=False, in_pool=True, positioning=[],
                profile=dict(sku="A", row_id=2, period="2026-12", attributes={"litres": 100},
                             claims=[dict(slot=4, tag="保鲜", title="保鲜技术", description="有条件")]))


def node(sku="A", tag="保鲜", **extra):
    return dict(kind="selling_point", data=dict(model_code=sku, tag=tag, **extra))


class MaterialTests(unittest.TestCase):
    def test_new_entrant_does_not_change_grant(self):
        changed = {"A": ["entered", "eligibility"], "B": ["entered"], "C": ["scope"],
                   "D": ["exited"], "E": ["ambiguous_or_missing_reference"]}
        grant = {"B"}
        self.assertFalse(factory_entries({}, "TV", changed, grant))
        self.assertEqual(factory_entries({"material_candidates": ["TV"]}, "TV", changed, grant), {"A"})
        self.assertEqual(grant, {"B"})

    def test_identity_and_evidence(self):
        saved = product()
        current = copy.deepcopy(saved)
        current["profile"]["row_id"] = 9
        self.assertEqual(update.content(saved), update.content(current))
        current["profile"]["attributes"]["litres"] = 120
        self.assertNotEqual(update.content(saved), update.content(current))
        self.assertEqual(factory.selection({"A": saved}), {"A": {"row_id": 2, "period": "2026-12"}})
        current = copy.deepcopy(saved)
        current["own"] = True
        self.assertNotEqual(update.content(saved), update.content(current))

    def test_only_referenced_tag_can_be_ignored(self):
        before = [node(source_time=1, row_id=8)]
        after = [node(tag="冷藏", source_time=2, row_id=20)]
        self.assertNotEqual(update.meaning(before, {"A"}), update.meaning(after, {"A"}))
        self.assertEqual(update.meaning(before, {"A"}, include_tags=False),
                         update.meaning(after, {"A"}, include_tags=False))
        after[0]["data"]["title"] = "温度变化"
        self.assertNotEqual(update.meaning(before, {"A"}, include_tags=False),
                            update.meaning(after, {"A"}, include_tags=False))

    def test_captured_source_drift(self):
        saved = {"A": product()}
        rows = [dict(input="sku_attributes", row=dict(model_code="A", litres=100)),
                dict(input="sku_selling_points", row=dict(model_code="A", model_name="Model", brand="Brand",
                     id=2, data_period="2026-12", title="保鲜技术", tag="保鲜", desc="有条件"))]
        with patch.object(factory, "fields", return_value=(["litres"], {4: dict(title="title", tag="tag",
                                                                                description="desc")})):
            factory.validate_rows(None, rows, saved)
            for invalid in (rows[:1], rows + rows, [rows[0], dict(rows[1], row=dict(rows[1]["row"], tag="变更"))]):
                with self.assertRaises(ValueError):
                    factory.validate_rows(None, invalid, saved)

    def test_replacement_retires_links_and_rebinds_batch(self):
        old = [[dict(id="b", kind="batch", data={}), dict(id="1", kind="sku", data=dict(model_code="A")),
                dict(id="2", kind="sku", data=dict(model_code="B"))],
               [dict(kind="batch_sku", name="batch", **{"from": "b", "to": k}, evidence=[{}]) for k in "12"],
               [dict(model_code="A")]]
        new = [[dict(id="c", kind="batch", data={}), old[0][1]],
               [dict(old[1][0], **{"from": "c"})], []]
        merged = factory.merge_graph(old, new, {"A"})
        self.assertEqual({e["from"] for e in merged[1]}, {"c"})
        self.assertFalse(merged[2])
        self.assertEqual(factory.stamp(merged), factory.stamp([r[::-1] for r in merged]))

    def test_sealed_decision_and_grant_change(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            item = product()
            decisions = dict(A=dict(content=update.content(item)))
            write(folder / "facts-check.json", {})
            write(folder / "resolution.json", dict(decisions=decisions, profiles=None,
                                                    facts=digest(folder / "facts-check.json")))
            entry = dict(key="grant", directory=tmp, content=update.content(item),
                         sha256=digest(folder / "resolution.json"))
            update.commit({"state": tmp}, {"TV": {"A": entry}})
            self.assertEqual(read(folder / "material-catalog.json")["TV"]["A"], entry)
            self.assertTrue(update.reusable(entry, "grant", item))
            self.assertFalse(update.reusable(entry, "new", item))
            write(folder / "facts-check.json", {"changed": True})
            with self.assertRaises(ValueError):
                update.reusable(entry, "grant", item)
