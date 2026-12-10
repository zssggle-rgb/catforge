import unittest
import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from tools.sku_competition.matching import criterion_evidence, matches
from tools.sku_competition.portfolio import validate
from tools.sku_competition.purchase_fit import gap_band, measurements, positive, purchase_fit, rank_by_fit, relative_fit
from tools.sku_competition.test_portfolio import RULES, proof


class PurchaseFitTests(unittest.TestCase):
    def test_conflicting_attribute_drops_only_the_unsupported_purchase_reason(self):
        path = Path(__file__).resolve().parents[2] / "configs/category-pipeline/air-conditioner-excel-comparison.json"
        cfg = dict(json.loads(path.read_bytes()), policy="generic")

        def sku(grade, quote="新一级能效"):
            energy = replace(proof("Q1", 2, 2).left, criterion="ENERGY", claim=quote, quote=quote, tasks={"ENERGY"})
            coverage = replace(proof("Q2", 1, 1).left, criterion="REACH", tasks={"REACH"})
            return SimpleNamespace(core=["Q1"], by_code={"ENERGY": [energy], "REACH": [coverage]},
                                   attr=lambda name: grade if name == "energy_level" else "未知")

        def compare(home, candidate):
            return {m.outcome for m in matches(home, candidate, cfg, False, all_factors=True)[0]}

        first, third, missing = sku("新一级"), sku("新三级"), sku("未知")
        self.assertEqual(compare(first, third), {"REACH"})
        self.assertEqual(compare(third, first), {"REACH"})
        self.assertEqual(compare(first, missing), {"ENERGY", "REACH"})
        self.assertEqual(compare(first, sku("新三级", "AI按需节电")), {"ENERGY", "REACH"})

    def test_context_requires_same_object_in_actual_citation(self):
        settings = dict(RULES, criterion_quote_patterns={"F": "新鲜"},
                        criterion_contexts={"F": {"鲜菜": "青菜|蔬果", "冻肉": "冷冻|解冻"}})
        cfg = {"policy": "generic", "decision_portfolio": settings}
        validate(settings)
        def sku(quote):
            r = replace(proof("Q1", 2, 2).left, name="保鲜", criterion="F", quote=quote, tasks={"存储"})
            return SimpleNamespace(core=["Q1"], by_code={"F": [r]})
        def compare(other):
            return matches(sku("青菜新鲜"), sku(other), cfg, False, all_factors=True)[0]
        self.assertFalse(compare("冷冻肉解冻后新鲜"))
        self.assertFalse(compare("持久新鲜"))
        self.assertFalse(compare("青菜和冷冻肉都新鲜"))
        self.assertFalse(compare("青菜新鲜｜冷冻后仍新鲜"))
        self.assertEqual(len(compare("蔬果持久新鲜")), 1)
        r = sku("冷冻后新鲜").by_code["F"][0]
        self.assertIsNone(criterion_evidence(replace(r, name="青菜保鲜"), cfg))
        with self.assertRaises(ValueError):
            validate(dict(settings, criterion_contexts={"absent": {}}))

    def test_quantity_sources_must_agree_and_have_correct_unit(self):
        rule = {"when": "容量", "source_patterns": [r"冷冻室(?P<value>\d+)升"], "unit": "L"}
        doc = {"source_slots": {"a": {"kind": "selling_point", "evidence_id": "s1", "title": "冷冻室98升",
                                      "description": "冷冻能力20千克；总容积600升"}}}
        self.assertEqual(measurements(doc, {"f": rule})["f"], (98, "s1 冷冻室98升"))
        doc["source_slots"]["a"]["description"] = "冷冻室88升"
        self.assertFalse(measurements(doc, {"f": rule}))
        doc["parameters"] = {"P.z": {"raw": 108, "evidence_id": "p1"}}
        self.assertEqual(measurements(doc, {"f": dict(rule, field="z")})["f"], (108, "p1"))
        self.assertEqual(positive("12.3"), Decimal("12.3"))
        for missing in (None, "-", "NaN", 0, float("inf")):
            self.assertIsNone(positive(missing))
        self.assertEqual(gap_band(Decimal(100), Decimal(105), 0.05), 1)
        with self.assertRaises(ValueError):
            validate(dict(RULES, purchase_fit={"price_step": 0, "spec_step": 0.05}))
        with self.assertRaises(ValueError):
            validate(dict(RULES, purchase_fit={"price_step": .05, "spec_step": .05,
                                              "specs": {"f": dict(rule, source_patterns=["no_group"])}}))

    def test_priority_then_directly_relevant_spec_and_price_with_ties(self):
        p = proof("Q1", 2, 2)
        def sku(code, size, freezer):
            return SimpleNamespace(sku=code, core=["Q1"], by_code={"f": [p.left]}, row={"额定能力原值": size},
                                   measured_specs={"f": (Decimal(freezer), "p."+code)})
        price = {("a", "c"): 100, ("b", "c"): 130}
        policy = dict(RULES, purchase_fit={"price_step": .05, "spec_step": .05,
                                          "specs": {"f": {"when": "Q1", "unit": "L"}}})
        a, b = sku("a", 500, 100), sku("b", 505, 160)
        ev = dict(core_count=1, focus_count=1, support_count=4)
        f = purchase_fit(a, b, [p], ev, price, ["c"], policy)
        self.assertEqual((f["specs"], f["size"], f["price"], f["secondary"]), ({"f": 12}, 0, {"c": 6}, (1,2)))
        g = dict(f, specs={"f": 0}, size=4, price={"c": 1})
        self.assertEqual(relative_fit(g, f, "c"), 1)
        self.assertEqual(relative_fit(dict(g, price={"c": 8}), f, "c"), 0)
        self.assertEqual(relative_fit(dict(g, specs={}, price={}), f, None), -1)
        self.assertEqual(relative_fit(dict(g,tier=(0,3)), f, "c"), -1)
        def entry(fit):
            return dict(purchase_fit=fit, budgets={"c": (True,0,"")})
        h = dict(g, price={})
        items = [entry(fit) for fit in (g, f, g, h)]
        rank_by_fit(items, {"c": 5})
        self.assertEqual([v["rank"] for v in items], [1,4,1,1])
        items = [entry(g), entry(f)]
        items[0]["budgets"]["c"] = (False,1,"")
        rank_by_fit(items, {"c": 5})
        self.assertEqual([v["rank"] for v in items], [2,1])

    def test_refrigerator_config_takes_the_freezer_compartment_only(self):
        config = Path(__file__).resolve().parents[2] / "configs/category-pipeline/refrigerator.json"
        rules = json.loads(config.read_bytes())["competition"]["decision_portfolio"]
        validate(rules)
        for title in ["600L整机配269L独立大冷冻室", "269L超大冷冻空间", "冷冻室容积为269升"]:
            slot = {"title": title, "kind": "selling_point", "evidence_id": "f:2"}
            doc = {"source_slots": {"E2": slot}}
            self.assertEqual(measurements(doc, rules["purchase_fit"]["specs"])["冷冻室容积"][0], 269)
        slot["title"] = "600L大容量冰箱，冷冻力8kg/12h"
        self.assertFalse(measurements(doc, rules["purchase_fit"]["specs"]))
