"""Directional comparisons from synthetic SKU questions and retail observations."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock

import field_links
import segment_market
from peer_links import generate
from peer_verify import verify


class PeerTests(TestCase):
    def setUp(self):
        scope = dict(project_id="p", category_code="T", version="v")
        market = dict(spec_fields=["style"], price_cuts=[120], minimum_peer_price_ratio=.65, boundary_gap=.22)
        self.data = dict(scope=scope, skus=list("abcdefg"), config=dict(market=market), roster={}, docs={},
                         params={}, weekly=[], needs=dict(questions={}),
                         values=dict(scope=scope, questions={}, drivers={}))
        for sku, price in zip(self.data["skus"], [100, 110, 110, 122, 100, 100, 100]):
            self.data["docs"][sku] = dict(groups=dict(reasons=dict(value=dict(whole={}))))
            self.data["roster"][sku] = dict(model_code=sku, brand_name="a" if sku == "b" else sku)
            self.data["params"][sku] = dict(style="other" if sku == "g" else "standard")
            self.data["weekly"].append(dict(model_code=sku, period_label="26W01",
                                            channel="alt" if sku == "e" else "web",
                                            quantity_units="2", amount_cny=str(price * 2)))
            self.add(sku, "X", "different" if sku == "f" else "SR", sku != "d")

    def add(self, sku, driver, standard, whole=True):
        key, point = sku + "/" + driver, "method-" + sku
        evidence = {point: ["src." + driver]}
        codes = dict(tasks=["T"], concerns=[], standards=[standard] if standard else [])
        refs = ["H" + driver] if whole else []
        if whole:
            self.data["docs"][sku]["groups"]["reasons"]["value"]["whole"][refs[0]] = dict(
                role="核心", points=[point], standards=[driver])
        self.data["needs"]["questions"][key] = dict(
            codes=codes, whole=refs, links=dict(edges={point: dict(role="直接回应", anchors=evidence[point])}))
        values = self.data["values"]
        values["questions"][key] = dict(direct=evidence, whole=refs, codes=[driver], status="candidate")
        values["drivers"].setdefault(driver, dict(name=driver, members=[]))["members"].append(key)

    def rebuild(self):
        ask = Mock(side_effect=AssertionError)
        self.data["markets"] = segment_market.generate(self.data, ask, 1)
        self.data["fields"] = field_links.generate(self.data, ask, 1)
        out = generate(self.data, ask, 1)
        counts = verify(out, self.data)
        self.assertEqual(counts["direct"] + counts["conditional"], sum(map(len, out["peers"].values())))
        ask.assert_not_called()
        return out

    def test_common_standard_across_methods_and_asymmetric_budget(self):
        out = self.rebuild()
        rows = out["peers"]["a"]
        self.assertEqual([(e["sku"], e["rank"], e["brand"]) for e in rows],
                         [("b", 1, "same"), ("c", 1, "other"), ("d", 3, "other")])
        self.assertTrue(rows[0]["fields"])
        self.assertEqual(rows[0]["proofs"][0]["standards"], ["SR"])
        self.assertEqual(rows[2]["fields"], [])
        self.assertEqual(rows[2]["observed"][0]["delta"], "22")
        self.assertEqual(out["choices"]["a"]["d"]["condition"], "accept_adjacent_budget")
        self.assertIn("a", out["reverse"]["d"])
        self.assertNotIn("a", out["choices"]["d"])
        self.assertFalse(out["peers"]["g"])
        self.assertEqual(out["pending"]["a"]["e"], "no_common_period")
        self.assertEqual(out["pending"]["a"]["f"], "unmatched_question")

    def test_focus_keeps_ties_and_price_tradeoffs_without_same_brand(self):
        def shortlist():
            return [e["sku"] for e in self.rebuild()["peers"]["a"] if e["focus"]]
        self.assertEqual(shortlist(), ["c"])
        self.data["roster"]["b"]["brand_name"] = "other"
        self.assertEqual(shortlist(), ["b", "c"])
        self.data["weekly"][1]["amount_cny"] = "202"
        self.assertEqual(shortlist(), ["b"])
        for s in "ac":
            self.add(s, "Y", "alt")
        self.assertEqual(shortlist(), ["c", "b"])
        for item in self.data["docs"]["a"]["groups"]["reasons"]["value"]["whole"].values():
            item["role"] = "辅助"
        self.assertEqual(shortlist(), [])

    def test_temporal_budget_and_no_implicit_neighbor(self):
        del self.data["config"]["market"]["boundary_gap"]
        self.data["weekly"][1]["amount_cny"] = "100"
        self.data["weekly"].append(dict(model_code="b", period_label="26W02", channel="web",
                                        quantity_units=2, amount_cny="300"))
        out = self.rebuild()
        self.assertEqual(out["pending"]["a"]["b"], "budget")
        self.assertNotIn("d", out["choices"]["a"])
        self.data["weekly"][2]["amount_cny"] = "100"
        self.assertEqual(self.rebuild()["pending"]["a"]["c"], "budget")

    def test_independent_reasons_and_withdrawal(self):
        for sku in "ab":
            self.add(sku, "Y", None)
            self.data["needs"]["questions"][sku + "/Y"]["codes"]["concerns"] = ["comfort"]
        self.add("a", "anchor", "A")
        self.add("b", "target", "B")
        first = self.rebuild()
        self.assertEqual(first["choices"]["a"]["b"]["preserve"], ["X", "Y"])
        self.assertEqual(first["choices"]["a"]["b"]["recheck"], ["anchor"])
        self.assertEqual(first["choices"]["a"]["b"]["target_claims"], ["target"])
        for driver in ("X", "Y"):
            values = self.data["values"]
            key = "b/" + driver
            values["drivers"][driver]["members"].remove(key)
            values["questions"][key].update(status="withdrawn", codes=[], whole=[], direct={})
            outcome = self.rebuild()
            if driver == "X":
                self.assertEqual(outcome["choices"]["a"]["b"]["preserve"], ["Y"])
        self.assertNotIn("b", outcome["choices"]["a"])
        self.assertNotIn("a", outcome["reverse"]["b"])
        self.assertEqual(outcome["peers"]["a"][0]["sku"], "c")

    def test_replay_and_corruption(self):
        original = self.rebuild()
        self.data["skus"].reverse()
        self.data["weekly"].reverse()
        self.assertEqual(self.rebuild(), original)
        for case, change in enumerate((
                lambda r: r["peers"]["a"].pop(),
                lambda r: r["peers"]["a"].reverse(),
                lambda r: r["peers"]["a"][0].update(rank=2),
                lambda r: r["peers"]["a"][0].update(focus=True),
                lambda r: r["peers"]["a"][0]["proofs"][0].update(target="other/R"),
                lambda r: r["peers"]["a"][0]["observed"][0].update(delta="1"),
                lambda r: r["choices"]["a"]["d"].update(status="approved"),
                lambda r: r["reverse"]["d"].clear(),
                lambda r: r["pending"]["a"].clear())):
            bad = deepcopy(original)
            change(bad)
            with self.subTest(case=case), self.assertRaises(ValueError):
                verify(bad, self.data)
