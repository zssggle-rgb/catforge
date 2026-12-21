"""Directed competitor evidence and supply-side hypotheses, with no model or network."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

from market_roles import generate
from role_verify import verify


class MarketRoleTests(TestCase):
    def setUp(self):
        scope = dict(project_id="p", category_code="TEST", version="v")
        segments = dict(X=dict(skus=["a", "b", "c", "d", "market-only"]), Y=dict(skus=["m", "n"]))
        roster = {sku: dict(brand_name=sku.upper()) for seg in segments.values() for sku in seg["skus"]}
        docs, questions = {}, {}
        for sku in set(roster) - {"market-only"}:
            whole = dict(H1=dict(role="核心", points=["S1"]), H2=dict(role="重要", points=["S2"]))
            docs[sku] = dict(groups=dict(reasons=dict(value=dict(whole=whole))))
            questions[sku + "/R1"] = dict(whole=["H1"], direct={"S1": ["E1.1"]})
            questions[sku + "/R2"] = dict(whole=["H1", "H2"], direct={"S2": ["E2.1"]})
        questions["a/R3"] = dict(whole=[], direct={"S1": ["E1.1"]})
        fields = dict(F=dict(segment="X", driver="V", members={"a": ["a/R1", "a/R2", "a/R3"],
                                                             "b": ["b/R1"], "c": ["c/R2"]}),
                      G=dict(segment="X", driver="W", members={"a": ["a/R2"], "d": ["d/R2"]}),
                      H=dict(segment="Y", driver="V", members={"m": ["m/R1"], "n": ["n/R1"]}))
        self.peers = dict(a=[dict(sku="b", fields=["F"]), dict(sku="c", fields=["F"]),
                             dict(sku="d", fields=["G"]), dict(sku="n", fields=[])],
                          c=[dict(sku="a", fields=["F"])], m=[dict(sku="n", fields=["H"])])
        self.data = dict(scope=scope, roster=roster, docs=docs, peers=dict(scope=scope, peers=self.peers),
                         fields=dict(scope=scope, fields=fields), values=dict(scope=scope, questions=questions),
                         markets=dict(scope=scope, periods=dict(recent=["26W01", "26W02"]), segments=segments))

    def readback(self):
        ask = Mock(side_effect=AssertionError("no model"))
        graph = generate(self.data, ask, 2)
        ask.assert_not_called()
        return graph["roles"], verify(graph, self.data)

    def test_same_value_different_markets_and_independent_roles(self):
        roles, counts = self.readback()
        field = roles["F"]
        self.assertEqual(field["promoted"], {"a": ["a/R1"], "b": ["b/R1"]})
        self.assertEqual(field["shared"], [["a", "b"], ["a", "c"], ["c", "a"]])
        self.assertEqual(field["contrasts"], [["a", "c"], ["a", "d"]])
        self.assertEqual(field["unknown"], ["d", "market-only"])
        self.assertTrue(field["core"] and field["differentiated"])
        self.assertFalse(field["basic"])
        self.assertFalse(roles["G"]["promoted"] or roles["G"]["differentiated"])
        self.assertTrue(roles["H"]["basic"] and roles["H"]["core"])
        self.assertEqual((counts["core"], counts["basic"], counts["differentiated"]), (2, 1, 1))
        self.assertTrue(all(role["emerging"] is None for role in roles.values()))

    def test_same_or_missing_brand_and_adjacent_edges_do_not_supply_evidence(self):
        self.data["roster"]["b"]["brand_name"] = "A"
        self.data["roster"]["c"]["brand_name"] = ""
        self.peers["a"][2]["fields"] = []
        roles, _ = self.readback()
        field = roles["F"]
        self.assertFalse(field["core"] or field["shared"] or field["contrasts"])
        self.assertFalse(field["differentiated"])
        self.assertEqual(len(field["promoted"]), 2)

    def test_full_membership_requires_actual_comparisons_and_current_roster(self):
        self.peers["m"] = []
        roles, _ = self.readback()
        self.assertFalse(roles["H"]["core"] or roles["H"]["basic"])
        self.peers["m"] = [dict(sku="n", fields=["H"])]
        self.data["markets"]["segments"]["X"]["skus"].remove("market-only")
        self.data["markets"]["segments"]["Y"]["skus"].append("market-only")
        roles, _ = self.readback()
        self.assertTrue(roles["H"]["core"])
        self.assertFalse(roles["H"]["basic"])
        self.assertEqual(roles["H"]["unknown"], ["market-only"])

    def test_stable_order_and_no_cross_market_references(self):
        self.peers["a"].reverse()
        initial, _ = self.readback()
        self.peers["a"].reverse()
        self.assertEqual(initial, self.readback()[0])
        result = generate(self.data, None, 1)
        self.peers["a"].append(dict(sku="n", fields=["F"]))
        with self.assertRaises(ValueError):
            verify(result, self.data)
        with self.assertRaises(ValueError):
            generate(self.data, None, 1)

    def test_reject_scope_promotions_and_unsupported_business_conclusions(self):
        result = generate(self.data, None, 1)
        for changes in (dict(periods=[]), dict(scope={}), dict(review_status="approved"), dict(confidence=""),
                        dict(roles={}), dict(sales_lift=1)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                verify(dict(result, **changes), self.data)
        for changes in (dict(unknown=[]), dict(contrasts=[]), dict(shared=[["b", "a"]]),
                        dict(promoted={"a": ["a/R2"]}), dict(core=1), dict(emerging=False),
                        dict(basic=True), dict(differentiated=False), dict(purchase_probability=1)):
            altered = deepcopy(result)
            altered["roles"]["F"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                verify(altered, self.data)
        self.data["values"]["questions"]["a/R1"]["direct"] = {}
        with self.assertRaises(ValueError):
            verify(result, self.data)
