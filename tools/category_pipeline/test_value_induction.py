"""Small cross-brand, withdrawal and prompt-budget tests with no model or network."""
from copy import deepcopy
from json import JSONDecodeError
from unittest import TestCase
from unittest.mock import Mock

import test_need_checks as fixtures
from value_induction import generate
from value_verify import verify


VALUE = "接收通知时不打扰休息"
OTHER = "能在远处看清通知"


class ValueTests(TestCase):
    def setUp(self):
        fixture = fixtures.NeedCheckTests()
        fixture.setUp()
        docs = {d["identity"]["sku"]: d for d in fixture.docs}
        self.data = dict(scope=fixture.scope, docs=docs, skus=sorted(docs), needs=fixture.graph, claims=fixture.cc)
        for sku, text in (("a", "可静音"), ("b", "用指示灯替代提示音")):
            self.benefit(sku, text)
            docs[sku]["groups"]["reasons"]["value"]["whole"]["H1"]["text"] = "休息时免受打扰"
        self.calls = []

    def benefit(self, sku, text):
        self.data["docs"][sku]["groups"]["product"]["value"]["points"]["S1"]["benefit"] = text
        self.data["needs"]["products"][sku]["benefits"]["S1"]["source"]["benefit"] = text

    def ask(self, stage, prompt, data):
        self.calls.append((stage, data))
        if stage == "value_draft":
            return dict(values=[VALUE])
        if stage == "value_align":
            return dict(groups={VALUE: [1, 1, 999]})
        if stage == "value_outcomes":
            return dict(goals={i: r["benefit"] for i, r in data["rows"].items()})
        self.assertEqual(stage, "value_check")
        return dict(choices={i: [OTHER] if "超大字体" in row[1] else [1] for i, row in data["rows"].items()})

    def run_graph(self, data=None, ask=None, workers=2):
        data = data or self.data
        output = generate(data, ask or self.ask, workers)
        return output, verify(output, data)

    def test_same_purpose_different_routes_and_no_promotion_of_unverified(self):
        result, counts = self.run_graph()
        self.assertEqual((counts["questions"], counts["unverified"], counts["candidate"]), (4, 2, 2))
        self.assertEqual(counts["cross_brand"], 1)
        node, = result["drivers"].values()
        self.assertEqual(node["name"], VALUE)
        self.assertEqual(node["members"], ["a/R1", "b/R1"])
        self.assertEqual(result["questions"]["a/R2"]["codes"], [])
        self.assertTrue(self.data["needs"]["questions"]["a/R2"]["claims"])
        self.assertEqual([stage for stage, _ in self.calls].count("value_draft"), 2)
        self.assertEqual(result, self.run_graph(workers=1)[0])

    def test_local_misassignment_with_unique_value_under_same_standard(self):
        self.benefit("b", "超大字体")
        self.data["needs"]["questions"]["b/R1"]["source"]["compare"] = "提示能否看清"
        self.data["needs"]["questions"]["b/R1"]["links"]["standard"] = "提示能否看清"
        self.data["docs"]["b"]["groups"]["demand"]["value"]["directions"]["R1"]["compare"] = "提示能否看清"
        self.data["docs"]["b"]["groups"]["links"]["value"]["rows"]["R1"]["standard"] = "提示能否看清"
        result, counts = self.run_graph()
        self.assertEqual(counts["single_sku"], 2)
        self.assertEqual(counts["corrected"], 1)
        self.assertEqual({n["name"]: n["members"] for n in result["drivers"].values()},
                         {VALUE: ["a/R1"], OTHER: ["b/R1"]})

    def test_replay_withdraw_rollback_unknown_and_input_boundaries(self):
        initial, _ = self.run_graph()
        ask = Mock(side_effect=AssertionError)
        frozen = dict(self.data, value_plan=initial["plan"])
        result, counts = self.run_graph(dict(frozen, withdraw=["b/R1"]), ask)
        self.assertEqual((counts["withdrawn"], counts["candidate"]), (1, 1))
        withdrawn = result["questions"]["b/R1"]
        self.assertEqual(withdrawn["source"], initial["questions"]["b/R1"]["source"])
        self.assertFalse(withdrawn["direct"] or withdrawn["whole"] or withdrawn["codes"])
        self.assertEqual(initial, self.run_graph(frozen, ask)[0])
        self.benefit("b", "全新材料")
        self.assertEqual(self.run_graph(frozen, ask)[1]["unmapped"], 1)
        ask.assert_not_called()
        with self.assertRaises(ValueError):
            self.run_graph(dict(frozen, withdraw=["other/R1"]), ask)

    def test_pilot_uses_only_selected_rows_and_seed_is_advisory(self):
        pilot, counts = self.run_graph(dict(self.data, skus=["a"]))
        self.assertEqual(counts["questions"], 2)
        self.assertNotIn("用指示灯替代提示音", str(self.calls))
        self.calls.clear()
        seeded, counts = self.run_graph(dict(self.data, value_seed=pilot["plan"]))
        self.assertTrue(any(stage == "value_align" and VALUE in job["proposals"] for stage, job in self.calls))
        self.assertEqual(counts["candidate"], 2)
        self.assertEqual(seeded["review_status"], "candidate")

    def test_partial_failure_no_support_for_unchecked_or_absent_questions(self):
        def fail(stage, prompt, data):
            if stage == "value_check":
                raise JSONDecodeError("truncated", "", 0)
            return self.ask(stage, prompt, data)

        result, counts = self.run_graph(ask=fail)
        self.assertEqual((counts["unchecked"], counts["unmapped"], counts["drivers"]), (2, 2, 0))
        self.assertFalse(result["drivers"])
        result, counts = self.run_graph(dict(self.data, withdraw=["a/R1", "b/R1"]), Mock(side_effect=AssertionError))
        self.assertEqual((counts["direct"], counts["withdrawn"]), (0, 2))
        self.assertFalse(result["drivers"])

    def test_multi_members_and_malformed_review(self):
        def multi(stage, prompt, data):
            if stage == "value_check":
                return {"choices": {"1": [1, 1, OTHER], "2": [12345]}}
            return self.ask(stage, prompt, data)

        _, counts = self.run_graph(ask=multi)
        self.assertEqual((counts["multi"], counts["unmapped"], counts["members"]), (1, 1, 2))

    def test_local_methods_share_one_outcome_without_importing_its_mechanism(self):
        def responses(stage, prompt, data):
            if stage == "value_check":
                return dict(choices={"1": ["静音提醒"], "2": ["灯光提醒"]})
            if stage == "value_outcomes":
                return dict(goals={"1": VALUE, "2": VALUE})
            return self.ask(stage, prompt, data)
        graph, counts = self.run_graph(ask=responses)
        self.assertEqual((counts["drivers"], counts["cross_brand"]), (1, 1))
        self.assertEqual(graph["plan"]["goals"], {"静音提醒": VALUE, "灯光提醒": VALUE})
        self.assertEqual(graph, self.run_graph(dict(self.data, value_plan=graph["plan"]),
                                              Mock(side_effect=AssertionError))[0])

    def test_ambiguous_parent_does_not_erase_the_local_record(self):
        def responses(stage, prompt, data):
            if stage == "value_check":
                return dict(choices={"1": [1], "2": [OTHER]})
            if stage == "value_outcomes":
                return dict(goals={"1": [VALUE, OTHER], "2": OTHER})
            return self.ask(stage, prompt, data)
        graph, counts = self.run_graph(ask=responses)
        self.assertEqual((counts["unmapped"], counts["pending_goals"]), (1, 1))
        self.assertEqual(len(graph["plan"]["decisions"]), 2)

    def test_recurring_shared_outcome_hides_technical_paths_from_title(self):
        from value_induction import _outcomes
        decisions = {str(i): [("route-A", "route-B")[i % 2]] for i in range(4)}
        distinct = {k: ("signature", [["criterion"], [], ["task"]]) for k in decisions}
        def joint(stage, prompt, data):
            self.assertEqual(data["rows"], {"1": {"task": ("task",), "criterion": ("criterion",)}})
            return dict(goals={"1": VALUE})
        goals = _outcomes(decisions, distinct, {}, joint, 1)
        self.assertEqual(goals, {"route-A": VALUE, "route-B": VALUE})
        distinct["3"] = ("signature", [["other criterion"], [], ["task"]])
        separate = Mock(return_value=dict(goals={"1": VALUE, "2": OTHER}))
        self.assertEqual(len(set(_outcomes(decisions, distinct, {}, separate, 1).values())), 2)

    def test_independent_check_for_forged_link_scope_or_membership(self):
        result, _ = self.run_graph()
        for error in ("scope", "links", "withdraw", "membership", "brand", "proof", "plan", "unknown"):
            altered = deepcopy(result)
            node = next(iter(altered["drivers"].values()))
            if error == "scope":
                altered["scope"]["version"] = "other"
            elif error == "links":
                altered["questions"]["a/R2"]["direct"] = {"S1": ["E4.1"]}
            elif error == "withdraw":
                altered["questions"]["b/R1"]["status"] = "withdrawn"
            elif error == "membership":
                node["members"].append("a/R1")
            elif error == "brand":
                node["brands"].pop()
            elif error == "proof":
                altered["questions"]["a/R1"]["direct"]["S1"].append("E4.2")
            elif error == "plan":
                altered["plan"]["checked"].clear()
            else:
                altered["questions"]["a/R2"]["codes"] = list(result["drivers"])
            with self.subTest(error=error), self.assertRaises(ValueError):
                verify(altered, self.data)

    def test_large_batch_reuses_standard_and_checks_distinct_evidence(self):
        data = self.data
        standard = next(iter(data["needs"]["catalogue"]["standards"].values()))
        for i in range(1200):
            sku = f"sample{i}"
            doc = deepcopy(data["docs"]["a"])
            doc["identity"].update(sku=sku)
            doc["groups"]["product"]["value"]["points"]["S1"]["benefit"] += str(i)
            data["docs"][sku] = doc
            data["needs"]["products"][sku] = dict(data["needs"]["products"]["a"], identity=doc["identity"])
            for r in ("R1", "R2"):
                data["needs"]["questions"][sku + "/" + r] = data["needs"]["questions"]["a/" + r]
            standard["members"].append(sku + "/R1")
        data["skus"] = sorted(data["docs"])
        _, counts = self.run_graph()
        self.assertEqual(counts["candidate"], len(data["skus"]))
        self.assertLessEqual(len(self.calls), 10)

    def test_omitted_row_cannot_inherit_standard(self):
        def partial(stage, prompt, data):
            if stage == "value_check":
                return {"choices": {"1": [1]}}
            return self.ask(stage, prompt, data)
        _, counts = self.run_graph(ask=partial)
        self.assertEqual((counts["unchecked"], counts["candidate"], counts["corrected"]), (1, 1, 0))
