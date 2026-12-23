"""Offline portfolio reconciliation. No model, server or commercial data."""
import copy
import json
import unittest
from unittest.mock import patch

from check_portfolio_decisions import (
    METHOD, decode, digest, distinct, read_review, reconcile, split_plan, verify,
)


class DecisionChecks(unittest.TestCase):
    def test_local_scope_and_evidence(self):
        self.assertEqual(split_plan("东区继续；不调价，西区复核", ["东区", "西区"]), [
            {"channel": "东区", "text": "东区继续；"},
            {"channel": "东区", "text": "不调价，"},
            {"channel": "西区", "text": "西区复核"}])
        self.assertIsNone(split_plan("东区和西区继续", ["东区", "西区"])[0]["channel"])
        with self.assertRaises(ValueError):
            distinct(["x", "x"], str)
        record = dict(parts=split_plan("A hold", ["A"]), roster={"p": "product"}, peers={})
        raw = {"primary": None, "parts": [dict(part=1, quote="hold", mode="preserve", sku=None)]}
        self.assertEqual(decode(json.dumps(raw), record)["parts"][0]["original"], "A hold")
        raw["parts"][0]["quote"] = "made up"
        self.assertIsNone(decode(json.dumps(raw), record))
        pin = digest([METHOD, "read", "rev", record])
        reviews = {pin: dict(phase="read", attempts=["bad", json.dumps(raw)])}
        self.assertEqual(read_review(reviews, "read", "rev", record), (pin, None))
        with self.assertRaises(ValueError):
            read_review(reviews, "read", "rev", record)

    def test_overlap_requires_two_supported_positions(self):
        pair = [dict(owner=s, actions=[dict(mode=mode, original=q, quote=q, sku=target)],
                     areas=[], state="original")
                for s, mode, q, target in (("A", "preserve", "keep", None), ("B", "replace", "swap", "B"))]
        content = {"proposals": [dict(owner=r["owner"], plan=r["actions"][0]["quote"]) for r in pair]}
        verdict = dict(verdict="exclusive", quotes=[dict(owner=s, quote=q) for s, q in (("A","keep"),("B","swap"))],
                       resource="display", reason="same space")
        self.assertEqual(decode(json.dumps(verdict), content), verdict)
        self.assertEqual(reconcile(pair, verdict), "conflict")
        twice = copy.deepcopy(verdict)
        twice["quotes"].append(dict(owner="A", quote="keep"))
        self.assertEqual(decode(json.dumps(twice), content), twice)
        self.assertEqual(reconcile(pair, twice), "conflict")
        pending = dict(owner="C", actions=pair[0]["actions"], areas=[], state="held")
        self.assertEqual(reconcile(pair + [pending], verdict), "conflict")
        pair[1]["actions"][0]["mode"] = "promote"
        self.assertEqual(reconcile(pair, verdict), "tension")
        verdict["quotes"][1]["owner"] = "A"
        self.assertIsNone(decode(json.dumps(verdict), content))
        self.assertEqual(reconcile(pair, verdict), "review")
        pair[1]["state"] = "held"
        self.assertEqual(reconcile(pair, verdict), "partial")
        self.assertEqual(reconcile(pair[:1], None), "single-entry")
        pair[1]["actions"] = []
        self.assertEqual(reconcile(pair, None), "single-proposal")
        self.assertEqual(reconcile(pair[1:], None), "unavailable")

    @patch("check_portfolio_decisions.inspect_case")
    def test_replay_rejects_invented_confirmation_and_lost_evidence(self, inspect):
        scope = dict(goal="units", channel="store", roster=["a"])
        entry = dict(sku="a", comparable=False, evidence="hash", comparisons=[])
        group = dict(key="group", scope=scope, entries=[entry],
                     common=dict(products=[dict(sku="a", model="A", metrics=None)]))
        board = dict(scope=dict(goal="units", sku="a"), key="source", products={"a":"A"},
                     trends=dict(channels=[{"channel":"store"}]), evidence={"e":dict(sku="a",channel="store")})
        final = dict(defaultPlan="store keep", issue="test", lead="e", source=None, switchWhen="trigger", basis=["e"])
        decision = dict(scope=board["scope"], key="source", decisionId="d", method="action-review-v9",
                        final=final, audit=dict(flags=[]))
        payload = dict(owner="a", channels=["store"], roster={"a":"A"}, peers={}, issue="test",
                       parts=[dict(channel="store",text="store keep")])
        rid = digest([METHOD,"read","d",payload])
        receipt = dict(id=rid, phase="read", attempts=["invalid"])
        proposal = dict(owner="a",decisionId="d",evidence="hash",reading=rid,issue="test",lead="a",primary=None,
                        condition=None,trigger="trigger",state="original",actions=[],unscoped=[],
                        areas=["unread","no-baseline","no-statement"],signals=[],change=None,sensitive=None)
        result = dict(method=METHOD,group="group",scope=scope,review_status="internal",confidence="conditional",
                      proposals=[proposal],audit=None,blind=None,status="unavailable",
                      shared=dict(commitments=[],local=[],deferred=[],reviewShared=False))
        result["id"] = digest(result)
        inputs = [[group],[board],[dict(sku="a",decision=decision)],[receipt]]
        self.assertEqual(verify(*inputs, [result])["entries"], 1)
        inspect.assert_called_once()
        for field, value in [("status","compatible"), ("proposals",[]), ("review_status","approved")]:
            bad = copy.deepcopy(result)
            bad[field] = value
            bad.pop("id")
            bad["id"] = digest(bad)
            with self.assertRaises(ValueError):
                verify(*inputs, [bad])
