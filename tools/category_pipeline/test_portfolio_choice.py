"""Category-neutral tests for narrow withdrawals and decision challenges."""
import unittest

from check_portfolio_choice import disposition, review_scope
from review_portfolio_questions import review_plan
from test_portfolio_questions import changes, sample


class ScopeTests(unittest.TestCase):
    def test_paired_receipts_survive_focus_reversal_without_inventing_comparisons(self):
        b, c, p = sample()
        for q in b["questions"]:
            q.update(changes=None)

        def paired():
            return review_scope(b, c, review_plan(b, c, p), p)["paired"]

        first = paired()
        self.assertEqual(first, [dict(via="b", driver="driver", sides=[
            dict(sku="a", cited=True, refs=["quotea"]), dict(sku="b", cited=False, refs=["quoteb"])])])
        p.update(focus="M2")
        self.assertEqual(paired(), first)
        p.update(refs=[["M1", "r"], ["M2", "r"]])
        self.assertEqual(paired(), [])
        p.update(refs=[["M2", "r"]])
        self.assertFalse(paired()[0]["sides"][0]["cited"])
        p.update(edge=None)
        self.assertEqual(paired(), [])

    def test_priority_challenge_tracks_facts_not_first_member_or_growth(self):
        b, c, p = sample()
        for q in b["questions"]:
            q["changes"] = changes(-1 if q["sku"] == "a" else 1)
        p.update(focus="M2", edge=None)
        c["issues"][1]["alert"] = False

        def pressure():
            notes = review_scope(b, c, review_plan(b, c, p), p)["priority"]
            return [v["evidence"]["member"] for v in notes if v["code"] == "pressure-outside-pair"]

        self.assertEqual(pressure(), ["a"])
        b["questions"].reverse()
        self.assertEqual(pressure(), ["a"])
        p["edge"] = "b"
        self.assertEqual(pressure(), [])
        p["edge"] = None
        c["issues"][0]["trend"]["position"] = "above"
        self.assertEqual(pressure(), [])
        c["issues"][0]["kind"] = "growth"
        c["issues"][2]["kind"] = "pressure"
        for q in b["questions"]:
            q.update(changes=changes(-1 if q["sku"] == "c" else 1))
        self.assertEqual(pressure(), ["c"])
        c["issues"][2]["basis"] = "unknown"
        self.assertFalse(pressure())

    def test_individual_and_joint_directions_are_distinct(self):
        b, c, p = sample()
        b["windows"] += [[str(n)] for n in range(4)]
        for q in b["questions"]:
            q.update(changes=None)
        ext = b["directions"][-1]
        ext.update(joint=changes(1), counterpart=changes(1))
        ext["joint"]["fixed"] = [1, 1, None, 0, -1]
        ext["counterpart"]["reported"] = None
        findings = review_scope(b, c, review_plan(b, c, p), p)["facts"]
        conflicts = [v["evidence"] for v in findings if v["code"] == "peer-vs-joint"]
        self.assertEqual(conflicts, [dict(via="d", basis="fixed", window_peer_joint=[["3", 1, -1]])])

    def test_local_objections_do_not_leak_or_veto(self):
        p = dict(decision="保持当前建议", work="整理对照", use="选择受众", tradeoff="A", refs=[["M1","H1"]],
                 switchWhen=dict(metric="share"))
        for field, also in [("work", "use"), ("tradeoff", "refs"), ("switchWhen", None)]:
            active = disposition(p, [field], False)
            self.assertIsNone(active[field])
            if also:
                self.assertFalse(active[also])
            for key in p.keys()-{field, also}:
                self.assertEqual(active[key], p[key])
        self.assertIsNone(disposition(p, [], True))
        with self.assertRaises(ValueError):
            disposition(p, ["decision"], False)

    def test_counterexamples_have_separate_scopes(self):
        b, c, p = sample()
        b["windows"] += [[str(n)] for n in range(4)]
        for q in b["questions"]:
            q["changes"] = dict(fixed=[-1, 1, -1, -1, -1], reported=None)
        for d in b["directions"]:
            d["gap"][0] = -1
        p.update(work="做材料", action="比较")
        review = review_plan(b, c, p)
        found = review_scope(b, c, review, p)
        self.assertTrue(all(found.values()))
        self.assertIn("work-without-use", found["work"])
        self.assertIn("price-order", [x["code"] for x in found["facts"]])
        self.assertIn("window-sensitive", [x["code"] for x in found["facts"]])
        self.assertFalse(any(review_scope(b, c, review, None).values()))
        p.update(defer="保留原安排", work=None, decision="维持", switchWhen=None)
        cleaned = review_scope(b, c, review_plan(b, c, p), p)
        self.assertFalse(cleaned["work"])
        self.assertEqual(cleaned["priority"], found["priority"])
