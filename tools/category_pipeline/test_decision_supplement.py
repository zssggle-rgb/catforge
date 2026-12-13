from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from acceptance_business import assess
from decision_supplement import _packet, supplement
from purchase_graph import _merge_supplement, _relation


class SupplementTests(unittest.TestCase):
    def setUp(self):
        self.meta = dict(category_code="AC", period="W", minimum_competitors=3, project_id="p", version="1", snapshot="s")
        self.scope = dict(eligible_anchors=["a"])
        self.passed = dict(status="pass", reason="同一商铺可选双机", refs=["本/b", "候/b"],
                           decision=dict(task="商铺", required="同一空间", preference="单机", gain="分区",
                                         tradeoff="两台安装", kind="方案"), proof=dict(anchor="a", peer="b"))

    def edge(self, key):
        def side(k):
            return dict(sku=k, brand=k, positioning=dict(title=k, evidence_id=k), priorities=[])
        return dict(anchor=side("a"), peer=side(key), prices={}, limits=[], route="商铺双机分区方案",
                    shared_tasks=[], needs=["商铺"])

    def test_review_adds_only_uncovered_and_keeps_history(self):
        one = dict(status="pass")
        fail = dict(status="fail")
        decisions = {"a": {"b": fail, "c": one, "d": fail}}
        calls = []
        def check(packets):
            keys = list(packets[0]["checks"])
            calls.append(keys)
            return {"a": {k: one if k in ("b", "h") else fail for k in keys}}
        edges = [self.edge(k) for k in "bcdefghijklm"]
        with patch("decision_supplement._offers", return_value={"a": edges}):
            receipt = supplement(None, None, self.meta, self.scope, decisions, {}, check)
            self.assertEqual(calls, [list("bdef"), list("ghij")])
            self.assertEqual(supplement(None, None, self.meta, self.scope, decisions, {}, check), {})
        self.assertEqual(receipt["a"]["previous"], dict(b=fail, d=fail))
        peers = {k: self.edge(k) for k in "bcd"}
        active = _merge_supplement("a", peers, decisions["a"], receipt["a"])
        self.assertIn("b", active)
        self.assertNotIn("d", active)
        receipt["a"]["previous"]["b"] = one
        with self.assertRaises(ValueError):
            _merge_supplement("a", peers, decisions["a"], receipt["a"])

    def test_no_candidates_is_a_real_shortfall(self):
        with patch("decision_supplement._offers", return_value={"a": []}):
            self.assertEqual(supplement(None, None, self.meta, self.scope, {}, {}, None), {})

    def test_task_proof_is_bound_to_each_product_and_split_context(self):
        edge = self.edge("b")
        packet = _packet(self.meta, "a", [edge])
        def check(row):
            with tempfile.TemporaryDirectory() as folder:
                return assess(packet, {}, Path(folder), ask=lambda *_: dict(checks={"b": row}))["b"]["status"]
        self.assertEqual(check(self.passed), "pass")
        bad = dict(self.passed, proof=dict(anchor="b", peer="a"))
        self.assertEqual(check(bad), "unknown")
        self.assertEqual(check(dict(self.passed, reason="同用途", decision=dict(
            self.passed["decision"], tradeoff="机位"))), "unknown")
        with self.assertRaises(ValueError):
            _relation(self.meta, edge, bad, supplemental=True)
        result = _relation(self.meta, edge, self.passed, supplemental=True)
        self.assertEqual(result["task_proof"], self.passed["proof"])
        self.assertEqual(result["types"], ["方案竞品"])
