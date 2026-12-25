"""A historical lead follows one directed pair, never the slot at rank one."""
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from replay_choice_roles import checked_history, trace


def case(rank=1, active=(), strict=False, in_pool=True):
    cohort = {"scope": {"category_code": "sample"}}
    old = dict(cohort, comparisons={"s": {"t": dict(relation=dict(rank=1),
               choices={"key": dict(label="P"), "unresolved": dict(label="U")})}})
    current = [] if rank == 1 else [dict(sku="r", rank=1)]
    pairs = {}
    if rank:
        current.append(dict(sku="t", rank=rank))
        pairs["t"] = dict(relation=dict(rank=rank), choices={k: dict(label="D") for k in active},
                          reasons={"r": dict(routes=["strict"] if strict else [])})
    new = dict(cohort, comparisons={"s": pairs})
    peers = dict(cohort, tracking=dict(main={"s": current}, tracked_by={"t": ["s"] if rank else []}),
                 peers={"s": [dict(sku="t")] if in_pool else []})
    return old, new, peers


class TraceTests(TestCase):
    def test_checked_history_cannot_mix_shortlists(self):
        source = SimpleNamespace(scope={}, pin="source")
        report = dict(reconstructed="old", source="source", scope={}, publishable=False)
        with patch("replay_choice_roles.read", return_value=report):
            with self.assertRaises(ValueError):
                checked_history(source, ("report", "sha"), ("build", "new"), {}, {})
            with self.assertRaises(ValueError):
                checked_history(source, ("report", ""), ("build", "old"), {}, {})
            report["publishable"] = True
            with self.assertRaises(ValueError):
                checked_history(source, ("report", "sha"), ("build", "old"), {}, {})

    def test_distinguishes_fresh_support_from_reuse(self):
        row, = trace(*case(active=["key", "changed"]))
        self.assertEqual((row["previous"], row["retained"], row["added"]), (["key"], ["key"], ["changed"]))
        self.assertTrue(trace(*case(strict=True))[0]["strict"])

    def test_unranked_is_not_absent_and_not_a_zero(self):
        for pool in (True, False):
            row, = trace(*case(None, in_pool=pool))
            self.assertEqual((row["in_pool"], row["rank"], row["current"]), (pool, None, "r"))
        row, = trace(*case(2))
        self.assertEqual((row["rank"], row["current"], row["retained"]), (2, "r", []))

    def test_rejects_leakage_and_broken_reverse_lookup(self):
        for args in (case(2, ["key"]), case(1, ["key"], strict=True)):
            with self.assertRaises(ValueError):
                trace(*args)
        old, new, peers = case()
        peers["tracking"]["tracked_by"].clear()
        with self.assertRaises(ValueError):
            trace(old, new, peers)
        with self.assertRaises(ValueError):
            trace(old, dict(new, scope={}), case()[2])
