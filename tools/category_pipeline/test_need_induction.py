"""End-to-end synthetic projections with bounded and deterministic model substitutes."""
from copy import deepcopy
from json import JSONDecodeError
from unittest import TestCase

import test_need_checks as cases
from need_checks import verify
from need_induction import generate, propose
from need_material import code
from need_review import unsupported


class InductionTests(TestCase):
    def setUp(self):
        fixture = cases.NeedCheckTests()
        fixture.setUp()
        self.docs, self.scope, self.cc = fixture.docs, fixture.scope, fixture.cc
        for d in self.docs:
            d["groups"]["product"]["value"]["points"]["S1"]["benefit"] = "声音可关"
        self.calls = []

    def answer(self, stage, prompt, data):
        self.calls.append(stage)
        if stage == "audience_seed":
            return dict(audiences=["多人共用"])
        if stage == "needs_seed":
            return dict(tasks=["接收通知"], scenes=["休息时"])
        if stage == "comparison_axes":
            return dict(groups={"干扰": ["可关闭声音"]})
        if stage == "audiences":
            return dict(rows={i: [[1, "多人共用"], ["新客群", "没写过"]] for i in data["rows"]})
        if stage == "audiences_links":
            return dict(rows={i: [1, 2, 404] for i in data["rows"]})
        if stage == "questions":
            return dict(rows={i: [1, 1, [1] if v[2] else [["可见性", "提示清晰度"]]]
                              for i, v in data["rows"].items()})
        if stage == "check_links":
            return dict(flags=[])
        if stage == "recover_numbers":
            return dict(rows={})
        raise AssertionError(stage)

    def run_graph(self, ask=None, **options):
        g, audit = generate(self.scope, self.docs, self.cc, ask or self.answer, 2, 80, **options)
        counts = verify(g, audit, self.docs, self.cc, self.scope)
        return g, audit, counts

    def test_common_and_unique_without_fabrication(self):
        g, audit, counts = self.run_graph()
        self.assertEqual((counts["tasks"], counts["standards"], counts["scenes"]), (1, 2, 1))
        self.assertEqual(self.calls.count("questions"), 1)
        row = g["questions"]["a/R2"]
        self.assertEqual(row["codes"]["scenes"] + row["codes"]["audiences"], [])
        self.assertEqual(row["links"]["state"], "未核实")
        self.assertEqual(row["claims"], {"a/E4": [0, 2]})
        self.assertEqual(audit["decisions"], [])
        self.calls.clear()
        self.docs.reverse()
        self.assertEqual(self.run_graph(seed=audit["plan"], quotes=True), (g, audit, counts))
        self.assertNotIn("needs_seed", self.calls)

    def test_narrow_veto_with_dependent_recheck(self):
        def ask(stage, prompt, data):
            if stage == "check_links":
                return dict(flags=[[1, 1, "多人共用", "误归"], [1, 1, "无此项", "错位"], [3, 2, "接收通知", "疑"]])
            if stage == "verify_risk":
                return dict(rows={i: -1 if row[1] == "audiences" else 0 for i, row in data.items()})
            return self.answer(stage, prompt, data)

        g, audit, _ = self.run_graph(ask)
        self.assertEqual(audit["flagged"], 2)
        self.assertEqual(len(audit["held"]), 2)
        self.assertFalse(g["questions"]["a/R1"]["codes"]["audiences"])
        self.assertTrue(g["questions"]["b/R1"]["codes"]["audiences"])
        self.assertFalse(g["questions"]["a/R2"]["codes"]["tasks"])
        self.assertTrue(g["questions"]["a/R2"]["codes"]["standards"])

    def test_bad_rows_do_not_force_new_groups(self):
        def ask(stage, prompt, data):
            if stage.startswith("questions"):
                if stage.endswith("missing"):
                    self.assertEqual(len(data["rows"]), 1)
                    return {}
                return dict(rows={i: [99, None, ["待核"]] for i in data["rows"] if i != "1"})
            return self.answer(stage, prompt, data)

        g, audit, counts = self.run_graph(ask)
        self.assertEqual(len(audit["missing"]), 1)
        self.assertEqual(len(g["questions"]), 4)
        self.assertEqual(counts["tasks"] + counts["standards"], 0)
        self.assertTrue(audit["decisions"])

    def test_split_only_damaged_batch(self):
        def ask(stage, prompt, data):
            if stage == "questions":
                raise JSONDecodeError("truncated", "", 0)
            if stage == "questions_split":
                self.assertEqual(len(data["rows"]), 2)
                stage = "questions"
            return self.answer(stage, prompt, data)

        g, audit, _ = self.run_graph(ask)
        self.assertEqual(self.calls.count("questions"), 2)
        self.assertEqual(audit["missing"], [])
        self.assertEqual(g, self.run_graph()[0])

    def test_brand_holdout_and_separate_criteria(self):
        products = {str(i): {"identity": {"brand": str(i % 4)}} for i in range(400)}
        rows = {k + "/R": ["问题", "任务", "情境", "关注", k] for k in products}

        def ask(stage, prompt, data):
            if stage == "needs_union":
                return data
            if stage == "outcomes":
                return dict(groups={"听感": ["易打扰"]})
            if stage == "consumer_goals":
                return dict(questions=["提示音是否干扰休息"])
            return self.answer(stage, prompt, data)

        plan = propose({}, rows, products, ask, 2)
        self.assertEqual(plan, propose({}, dict(reversed(list(rows.items()))), products, ask, 1))
        self.assertEqual(len(plan["proposal"]["questions"]), 300)
        self.assertEqual(plan["seeds"]["criteria"], {"1": ["听感", "提示音是否干扰休息"]})
        self.assertTrue(all(products[k.split("/")[0]]["identity"]["brand"] not in plan["held_out"]
                            for k in plan["proposal"]["questions"]))

    def test_repeated_corruption_is_local_and_bounded(self):
        calls = []
        def ask(stage, prompt, data):
            if stage.startswith("questions"):
                calls.append(stage)
                if any(row[2] for row in data["rows"].values()):
                    raise JSONDecodeError("bad", "", 0)
                stage = "questions"
            return self.answer(stage, prompt, data)

        g, audit, _ = self.run_graph(ask)
        self.assertLessEqual(len(calls), 7)
        self.assertEqual(audit["missing"], ["a/R1", "b/R1"])
        self.assertFalse(g["questions"]["b/R1"]["codes"]["standards"])
        self.assertTrue(g["questions"]["b/R2"]["codes"]["standards"])

    def test_unsupported_personas_are_grouped_by_phrase(self):
        def ask(stage, prompt, data):
            self.assertEqual(stage, "audience_proof")
            self.assertEqual(len(data), 1)
            return dict(reject={"1": "未明示职业"})

        origins = {"a/E3": {"专业音乐人": "听音乐"}, "b/E3": {"专业音乐人": "听音乐", "室内用户": "主要室内用户"}}
        plan = {}
        expected = {("听音乐", "专业音乐人"): "未明示职业"}
        self.assertEqual(unsupported(origins, ask, 1, plan), expected)
        self.assertEqual(unsupported(origins, None, 1, plan), expected)

    def test_numeric_recovery_cannot_invent_labels_or_rewrite_missing_scene(self):
        def ask(stage, prompt, data):
            if stage.startswith("questions"):
                return {"rows": {}}
            if stage == "recover_numbers":
                return {"rows": {"1": ["abc", 1, 1], "2": [1, 1, 1]}}
            return self.answer(stage, prompt, data)
        g, audit, _ = self.run_graph(ask)
        self.assertEqual(len(audit["missing"]), 3)
        self.assertTrue(g["questions"]["a/R2"]["codes"]["standards"])
        self.assertFalse(g["questions"]["a/R2"]["codes"]["scenes"])

    def test_withdrawal_keeps_other_product_and_scoped_name(self):
        old, audit, _ = self.run_graph()
        self.docs = deepcopy(self.docs)
        d = self.docs[0]
        d["groups"]["links"]["value"]["rows"]["R1"].update(edges={}, state="未核实")
        new, _, counts = self.run_graph(seed=audit["plan"])
        self.assertEqual(counts["supply_only"], 1)
        self.assertEqual(new["products"]["a"]["benefits"]["S1"]["questions"], [])
        self.assertEqual(new["questions"]["b/R1"], old["questions"]["b/R1"])
        self.assertFalse(new["questions"]["a/R1"]["links"]["edges"])
        self.assertNotEqual(code(self.scope, "tasks", "甲"), code(dict(self.scope, category_code="x"), "tasks", "甲"))
