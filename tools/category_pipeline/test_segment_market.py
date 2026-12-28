"""Deterministic multi-channel examples. No category, deployment or provider required."""
from copy import deepcopy
from decimal import Decimal
import json
from unittest import TestCase
from unittest.mock import Mock

from segment_market import generate
from segment_verify import verify
from market_policy import compile_market, limits, target


def trade(sku, week, q, amount, channel="web"):
    return dict(model_code=sku, period_label=week, channel=channel, quantity_units=q,
                amount_cny=amount, average_price_cny="999")  # Not the source for a weighted mean.


class SegmentTests(TestCase):
    def test_yearly_and_recent_are_independent(self):
        cfg = self.data["config"]["market"]
        cfg.update(periods=["26W51", "26W52", "26W53", "27W01"], recent_weeks=4)
        self.data["weekly"] = [trade("A", "26W53", 10, 900), trade("A", "27W01", 2, 160)]
        result = generate(self.data, None, 1)
        verify(result, self.data)
        self.assertEqual(result["totals"]["recent"]["reported"]["units"], 12)
        self.assertEqual(result["members"]["A"]["ytd"]["units"], 2)
        self.assertEqual(result["totals"]["ytd"]["reported"]["price"], "80")
        result["totals"]["ytd"]["reported"]["units"] = 12
        with self.assertRaises(ValueError):
            verify(result, self.data)

    def test_base_scales_actual_price_and_unknown(self):
        rules = dict(spec_fields=["form"], capacity_field="size", capacity_unit="cm", base_markets=[
            dict(name="light", specs=[["台式"]]), dict(name="heavy", specs=[["落地"]]),
            dict(name="standalone", specs=[])])
        basis = dict(cuts={"light": [90], "heavy": [200]}, channels=["web", "retail"])
        overrides = [dict(when={"form": "-", "kind": "separate"}, market="standalone", compare_actual=True)]
        periods = sorted({r["period_label"] for r in self.data["weekly"]})
        policy = compile_market(rules, basis, periods, overrides)
        self.data["config"]["market"] = policy
        self.data["params"].update(A={"form": "落地"}, B={"form": "未知"}, E={"form": "-", "kind": "separate"})
        result = generate(self.data, None, 1)
        verify(result, self.data)
        members = result["members"]
        self.assertEqual([members[k]["price_band"] for k in "ABCE"], [0, None, 1, 0])
        self.assertEqual(members["E"]["spec"], "standalone")
        self.assertIn("按实价比较", result["segments"][members["E"]["segment"]]["name"])
        self.assertEqual(policy["capacity_unit"], "cm")
        self.assertIsNone(target("D", {"form": "-"}, rules, overrides))
        self.assertIsNone(target("D", self.data["params"]["E"], rules,
                                 overrides + [dict(when={"form": "-"}, market="light")]))
        with self.assertRaises(ValueError):
            compile_market(rules, basis, periods)
        with self.assertRaises(ValueError):
            limits([10, 10], None)
        result["members"]["C"]["price_band"] = 0
        with self.assertRaises(ValueError):
            verify(result, self.data)

    def setUp(self):
        rules = dict(spec_fields=["form"], spec_aliases={"form": {"台式": "桌面"}},
                     capacity_field="size", capacity_unit="cm", capacity_cuts=[10, 20],
                     price_cuts=[100, 200], recent_weeks=4)
        self.data = dict(scope=dict(category_code="TEST", project_id="p", version="v"),
                         config={"market": rules}, skus=["A", "B", "C", "D"],
                         roster={k: dict(model_code=k) for k in "ABCDE"},
                         params={k: dict(form="台式", size="10cm") for k in "ABCDE"},
                         weekly=[trade("A", "25W52", "1", "50"),
                                 trade("A", "26W01", "1", "80.00"),
                                 trade("A", "26W04", "3", "600.00"),
                                 trade("A", "26W04", "1", "100", "retail"),
                                 trade("B", "25W52", "2", "100"),
                                 trade("B", "26W03", "0", "0"),
                                 trade("C", "26W02", "1", "90"),
                                 trade("D", "26W02", None, "10"),
                                 trade("D", "26W03", "3", None),
                                 trade("D", "26W04", "0", "10.50"),
                                 trade("E", "26W01", "-1", "-125"),
                                 trade("E", "26W04", "1", "100.00")])
        self.data["params"]["C"]["size"] = "-"

    def checked(self, data=None):
        data = self.data if data is None else data
        ask = Mock(side_effect=AssertionError)
        result = json.loads(json.dumps(generate(data, ask, 4)))
        ask.assert_not_called()
        counts = verify(result, data)
        self.assertEqual(counts["rows"], len(data["weekly"]))
        return result

    def test_weighted_cohort_and_weekly_placement_are_distinct(self):
        graph = self.checked()
        a = graph["members"]["A"]
        self.assertEqual((a["spec"], a["capacity"], a["capacity_band"]), ("桌面", 10, 1))
        self.assertEqual((Decimal(a["price"]), a["price_band"]), (156, 1))
        self.assertEqual(a["history"]["units"], 6)
        self.assertEqual(graph["periods"]["recent"], ["26W01", "26W02", "26W03", "26W04"])
        cohort = graph["segments"][a["segment"]]
        self.assertEqual(cohort["skus"], ["A", "E"])
        self.assertEqual(cohort["recent"]["units"], 2)
        by_band = {s["price_band"]: s for s in graph["segments"].values()}
        self.assertEqual(by_band[0]["recent"]["units"], 1)
        self.assertEqual(by_band[0]["history"]["units"], 4)
        self.assertEqual(by_band[2]["recent"]["units"], 3)
        self.assertEqual(by_band[2]["skus"], [])
        self.assertFalse(graph["full_market"])
        self.assertFalse(graph["members"]["E"]["semantic"])

    def test_absent_zero_unassigned_and_adjustments(self):
        graph = self.checked()
        b, c, d = (graph["members"][sku] for sku in "BCD")
        self.assertIsNotNone(b["history_segment"])
        self.assertIsNone(b["segment"])
        self.assertEqual(b["recent"]["units"], 0)
        self.assertEqual(c["reason"], "missing_capacity")
        self.assertEqual((d["recent"]["units"], Decimal(d["recent"]["amount"])), (3, Decimal("20.50")))
        self.assertIsNone(d["price"])
        totals = graph["totals"]["recent"]
        self.assertEqual(totals["allocated"]["units"], 6)
        self.assertEqual(totals["adjustments"]["units"], -1)
        self.assertEqual(totals["unallocated"]["units"], 4)
        self.assertEqual(totals["reported"]["units"], 9)
        self.assertEqual(Decimal(totals["reported"]["amount"]), Decimal("865.50"))
        self.data["weekly"] = []
        empty = self.checked()
        self.assertFalse(empty["segments"])
        self.assertIsNone(empty["members"]["A"]["recent"]["units"])

    def test_fixed_period_end_and_new_category_without_size(self):
        cfg = self.data["config"]["market"]
        cfg.update(periods=["26W01", "26W09"], spec_fields=["tone", "mode"])
        for key in ("capacity_field", "capacity_cuts", "capacity_unit"):
            del cfg[key]
        self.data["weekly"] = [trade("A", "26W01", 1, 100), trade("B", "26W09", 1, 300)]
        self.data["params"]["A"] = dict(tone="light", mode="auto")
        graph = self.checked()
        self.assertEqual(graph["periods"]["recent"], ["26W09"])
        self.assertIsNone(graph["members"]["A"]["segment"])
        self.assertIsNotNone(graph["members"]["A"]["history_segment"])
        self.assertEqual(graph["members"]["B"]["reason"], "missing_spec")

    def test_replay_and_locality(self):
        expected = self.checked()
        self.data["weekly"].reverse()
        self.assertEqual(self.checked(), expected)
        self.data["weekly"][0]["amount_cny"] = "200"
        actual = self.checked()
        before, after = expected["members"], actual["members"]
        self.assertEqual([s for s in before if before[s] != after[s]], ["E"])
        self.assertNotEqual(after["E"]["segment"], before["E"]["segment"])
        self.assertEqual(after["E"]["price_band"], 2)

    def test_bad_inputs(self):
        for row in (self.data["weekly"][0], trade("F", "26W01", 1, 2), trade("A", "26W54", 1, 2),
                    trade("C", "26W01", 1, "NaN"), trade("A", "26W03", "0.5", 5)):
            invalid = dict(self.data, weekly=[*self.data["weekly"], row])
            with self.subTest(row=row), self.assertRaises(ValueError):
                generate(invalid, None, 1)
        for change in (dict(price_cuts=[80, 80]), dict(spec_fields=[]), dict(recent_weeks=0),
                       dict(channels=["web"]), dict(periods=["26W01"])):
            invalid = dict(self.data, config={"market": dict(self.data["config"]["market"], **change)})
            with self.subTest(change=change), self.assertRaises(ValueError):
                generate(invalid, None, 1)

    def test_independent_review_blocks_reallocation_and_denominator_drift(self):
        graph = self.checked()
        code = graph["members"]["A"]["segment"]
        mutations = [
            lambda g: g["members"]["A"]["recent"].update(price="999"),
            lambda g: g["members"]["B"].update(segment=code),
            lambda g: g["members"].pop("E"),
            lambda g: g["segments"][code]["skus"].append("E"),
            lambda g: g["weekly"].pop(),
            lambda g: g["weekly"].append(g["weekly"][0]),
            lambda g: g["weekly"][0].update(segment=code),
            lambda g: g["totals"]["history"]["reported"].update(units=999),
            lambda g: g["totals"]["recent"]["adjustments"].update(amount="0"),
            lambda g: g.update(full_market=True),
        ]
        for index, mutate in enumerate(mutations):
            changed = deepcopy(graph)
            mutate(changed)
            with self.subTest(case=index), self.assertRaises(ValueError):
                verify(changed, self.data)
