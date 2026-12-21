from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import chain_period as cp


def snapshot():
    return dict(scope=dict(fact_snapshot="one", category_code="SIM", project_id="p"),
                docs={s: dict(identity=dict(model=s), passages={"E1": ["S", "原句"]}) for s in "abc"},
                roster={s: dict(brand_name=s) for s in "abc"},
                roles=dict(periods=["26W20"], roles={"F": dict(cohort=list("abc"), members=["a"],
                           shared=[], promoted={})}), values=dict(questions={"b/R": dict(direct={"p": ["E1"]})}))


class PeriodTests(TestCase):
    def setUp(self):
        self.old = snapshot()
        self.new = snapshot()
        self.new["scope"]["fact_snapshot"] = "two"
        self.new["roles"]["periods"] = ["26W30"]
        self.new["roles"]["roles"]["F"].update(members=["a", "b"], shared=[["a", "b"]], promoted={"b": ["b/R"]})
        self.new["docs"]["b"]["passages"]["E1"] = ["S", "新用途"]

    def test_no_timeline_or_same_material(self):
        self.assertEqual(cp.supply_changes(None, self.new)["state"], "pending")
        self.assertEqual(cp.supply_changes(self.old, self.old)["state"], "pending")
        self.new["docs"]["b"]["passages"]["E1"] = ["new-slot", "原句"]
        self.assertFalse(cp.supply_changes(self.old, self.new)["signals"])

    def test_qualified_expansion_keeps_anchor(self):
        signal = cp.supply_changes(self.old, self.new)
        self.assertEqual(signal["state"], "review")
        self.assertEqual(signal["signals"]["F"]["new_promotions"], {"b/R": ["E1"]})
        for mutate in (lambda d: d["roles"]["roles"]["F"].update(cohort=["a", "c"]),
                       lambda d: d["docs"]["b"]["identity"].update(model="other"),
                       lambda d: d["roles"]["roles"]["F"].update(promoted={}),
                       lambda d: d["roles"]["roles"]["F"].update(shared=[])):
            graph = deepcopy(self.new)
            mutate(graph)
            self.assertFalse(cp.supply_changes(self.old, graph)["signals"])

    def test_incompatible_sources(self):
        for edit in (lambda d: d["scope"].update(category_code="other"),
                     lambda d: d["roles"].update(periods=["26W20"])):
            graph = deepcopy(self.new)
            edit(graph)
            with self.assertRaises(ValueError):
                cp.supply_changes(self.old, graph)

    def test_no_recent_data(self):
        data = dict(markets=dict(periods=dict(history=["26W20", "26W21"])),
                    config=dict(market=dict(periods=["26W20", "26W21"])), weekly=[])
        self.assertEqual(cp.weekly(data)["state"], "pending")

    def test_rollback_detects_incomplete_rebuild(self):
        with patch.object(cp, "_trace"), patch.object(cp, "rebuild", return_value=dict(peers="stale")):
            graph = dict(markets=dict(periods=dict(history=["26W20", "26W21"])),
                         config=dict(market=dict(periods=["26W20", "26W21"])),
                         weekly=[dict(period_label="26W21")], fields={}, values={}, peers={}, roles={})
            with self.assertRaisesRegex(ValueError, "全量不符"):
                cp.weekly(graph)

    def test_missing_history_pin(self):
        with patch.object(cp, "_snapshot", return_value=self.new):
            with self.assertRaisesRegex(ValueError, "成对"):
                cp.audit(None, "p", "previous")
