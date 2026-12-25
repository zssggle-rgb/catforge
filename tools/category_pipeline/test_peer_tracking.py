"""No real brands, category names, expected shortlist lengths per SKU or model calls."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

from peer_tracking import validate
from peer_verify import verify
from test_peer_purposes import compare, fixture


def records():
    d = fixture()
    d["tracking"] = dict(form="P.form", price_gap=.22, scale_gap=.10)
    d["config"]["market"]["spec_fields"] = ["family"]
    d["markets"]["periods"].update(history=list("12345678"), recent=list("5678"))
    d["weekly"] = []
    for i, (k, m) in enumerate(d["markets"]["members"].items()):
        m["capacity"] = 100
        if k == "h":
            continue
        for w in "12345678":
            d["weekly"].append(dict(model_code=k, period_label=w, channel="online",
                                    quantity_units=i + 1, amount_cny=(i + 1) * 100))
    return d


def rank(d):
    return {x["sku"]: x for x in compare(d)["tracking"]["main"]["a"]}


def offer(d, sku, topic):
    entry = d["purposes"]["products"][sku]["links"][topic]
    entry["level"] = "option"
    entry["evidence"][0]["role"] = "重要"
    d["docs"][sku]["groups"]["reasons"]["value"]["whole"][topic]["role"] = "重要"


class TrackingTests(TestCase):
    def test_segment_membership_does_not_impute_missing_form(self):
        d = records()
        d["tracking"]["form"] = "P.family"
        graph = compare(d)
        row = next(x for x in graph["tracking"]["main"]["a"] if x["sku"] == "b")
        self.assertIn("P.family", row["unknown"])
        self.assertFalse(row["same"])
        row["unknown"].remove("P.family")
        row["same"] = True
        with self.assertRaises(ValueError):
            verify(graph, d)

    def test_policy_and_periods(self):
        d = records()
        for change in (dict(form="name"), dict(price_gap=True), dict(scale_gap=-1), dict(extra=1)):
            with self.assertRaises(ValueError):
                validate(dict(d["tracking"], **change))
        d["markets"]["periods"]["history"] = ["3", "3", "4", "5"]
        with self.assertRaises(ValueError):
            compare(d)
        d = records()
        d["weekly"].append(d["weekly"][0])
        with self.assertRaises(ValueError):
            compare(d)

    def test_alternative_and_order_invariance(self):
        d = records()
        for q in "xy":
            offer(d, "b", q)
        before = compare(d)
        self.assertNotIn("b", before["pending"]["a"])
        edge = next(e for e in before["peers"]["a"] if e["sku"] == "b")
        self.assertEqual(edge["recalled"], "option_only")
        self.assertEqual(edge["kinds"], ["functional"])
        self.assertEqual(edge["price_signal"], "none")
        self.assertIn("a", before["reverse"]["b"])
        self.assertEqual(before["nodes"]["b"]["option_evidence"]["x"][0]["refs"], ["x"])
        row = rank(d)["b"]
        self.assertEqual(row["covered"], ["x", "y"])
        self.assertEqual(row["independent"], [2, 0, 2])
        self.assertIn("a", before["tracking"]["tracked_by"]["b"])
        for field in ("reverse", "pending", "nodes", "peers"):
            fake = deepcopy(before)
            if field == "reverse":
                fake[field]["b"].remove("a")
            elif field == "pending":
                fake[field]["a"]["b"] = "option_only"
            elif field == "nodes":
                fake[field]["b"]["option_evidence"]["x"].clear()
            else:
                next(x for x in fake[field]["a"] if x["sku"] == "b")["price_signal"] = "alert"
            with self.assertRaises(ValueError):
                verify(fake, d)
        d["skus"].reverse()
        d["weekly"].reverse()
        self.assertEqual(before, compare(d))
        for x in rank(d).values():
            self.assertEqual(sum(x["history"]), x["hits"])
            self.assertLessEqual(x["hits"], 120)
            self.assertGreaterEqual(x["ballots"], x["first"])

    def test_duplicate_passage_cannot_count_twice(self):
        d = records()
        self.assertEqual(rank(d)["b"]["independent"][2], 2)
        d["purposes"]["products"]["b"]["links"]["y"]["evidence"][0]["refs"] = ["x"]
        d["docs"]["b"]["groups"]["reasons"]["value"]["whole"]["y"]["sources"] = ["x"]
        self.assertEqual(rank(d)["b"]["independent"], [1, 1, 1])

    def test_cross_segment_and_scale_fallback(self):
        d = records()
        self.assertIn("f", rank(d))
        d["markets"]["members"]["f"]["capacity"] = 250
        d["skus"] = ["a", "b", "f", "g"]
        self.assertEqual(list(rank(d)), ["b"])
        self.assertEqual(compare(d)["tracking"]["leads"]["a"], [])
        d["markets"]["members"]["f"]["capacity"] = 115
        self.assertEqual(compare(d)["tracking"]["leads"]["a"], [dict(sku="f", relax="scale")])
        d["tracking"].update(scale_gap=None, form=None)
        self.assertIn("f", rank(d))
        d["roster"]["b"]["brand_name"] = "a"
        self.assertNotIn("b", rank(d))
        d["roster"]["f"]["own"] = None
        self.assertEqual(rank(d), {})

    def test_sparse_condition_is_never_promotion(self):
        d = records()
        d["skus"] = ["a", "b"]
        for k in d["skus"]:
            for t in "xy":
                offer(d, k, t)
        self.assertEqual(rank(d), {})
        self.assertEqual(compare(d)["tracking"]["leads"]["a"][0]["relax"], "backup")
        d["markets"]["members"]["b"]["capacity"] = 115
        self.assertEqual(compare(d)["tracking"]["leads"]["a"], [])

    def test_only_one_week_or_no_recent_support(self):
        d = records()
        d["skus"] = ["a", "b"]
        for row in d["weekly"]:
            if row["model_code"] == "b" and row["period_label"] in "5678":
                row["amount_cny"] = 260
        self.assertNotIn("b", rank(d))
        for row in d["weekly"]:
            if row["model_code"] == "b" and row["period_label"] == "8":
                row["amount_cny"] = 200
        self.assertTrue(rank(d)["b"]["persistent"])
        self.assertFalse(rank(d)["b"]["current"])
        d["weekly"] = [x for x in d["weekly"] if x["period_label"] == "8"]
        d["weekly"] += [dict(x, channel="another") for x in d["weekly"]]
        self.assertFalse(rank(d))

    def test_no_scale_and_invalid_cells(self):
        d = records()
        d["skus"] = ["a", "c", "d"]
        d["markets"]["members"]["c"]["capacity"] = None
        d["weekly"] = [dict(x, quantity_units="bad") if x["model_code"] == "d" else x
                       for x in d["weekly"]]
        self.assertFalse(rank(d))
        d["tracking"].update(scale_gap=None)
        self.assertEqual(list(rank(d)), ["c"])

    def test_recent_entrant_and_new_form(self):
        d = records()
        d["skus"] = list("abcdef")
        for row in d["weekly"]:
            if row["model_code"] == "f" and row["period_label"] in "1234":
                row["amount_cny"] *= 3
        target = rank(d)["f"]
        self.assertFalse(target["persistent"])
        self.assertTrue(target["current"])
        self.assertEqual(target["roles"], {})
        # With four stable peers, only three angles may add the new fifth SKU.
        # All candidates tie on fit, so persistence leads 3! orders and cannot add it.
        self.assertEqual(target["history"], [0, 0, 0, 0, 24 - 6])
        del d["comparison"]["products"]["f"]["parameters"]["P.form"]
        self.assertIn("P.form", rank(d)["f"]["unknown"])

    def test_absent_market_membership_never_backfilled(self):
        d = records()
        d["skus"] = ["a", "h"]
        d["weekly"] += [dict(x, model_code="h") for x in d["weekly"] if x["model_code"] == "a"]
        self.assertEqual(rank(d), {})
        self.assertEqual(compare(d)["tracking"]["main"]["h"], [])

    def test_independent_reconstruction_and_mutations(self):
        d = records()
        g = compare(d)
        with patch("peer_tracking.generate", side_effect=AssertionError):
            verify(g, d)
        for change in (lambda z: z["main"]["a"].pop(),
                       lambda z: z["main"]["a"].reverse(),
                       lambda z: z["main"]["a"][0].update(hits=999),
                       lambda z: z["main"]["a"][0].update(joint=[]),
                       lambda z: z["tracked_by"].clear(),
                       lambda z: z["leads"]["a"].append(dict(sku="g")),
                       lambda z: z["weeks"].pop()):
            fake = deepcopy(g)
            change(fake["tracking"])
            with self.assertRaises(ValueError):
                verify(fake, d)
        d["weekly"][0]["amount_cny"] = 400
        with self.assertRaises(ValueError):
            verify(g, d)
