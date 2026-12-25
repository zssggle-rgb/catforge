"""Scope, independent reconstruction and less-than-perfect model responses."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import choice_links as links
import choice_links_check as checker
import choice_review
import driver_basis_order as order
from test_choice_audit import snapshot


def fixture():
    src = snapshot()
    graph, docs, needs = src.load("basis"), src.originals(), src.load("needs")
    for sku, p in graph["profiles"].items():
        p.update(source_sha256=docs[sku]["source_sha256"], conflicts=[])
        p["passages"]["E1.1"]["slot"] = "E1"
        p["fields"]["also"] = deepcopy(p["fields"]["scene"])
    pair = graph["comparisons"]["a"]["b"]
    pair["readings"] = {"H1": dict(review=[])}
    pair["reasons"]["H1"]["inherited"] = "保留"
    return graph, docs, needs


class ChoiceLinks(TestCase):
    def setUp(self):
        self.args = fixture()
        self.graph, self.docs, self.needs = self.args
        self.pair = self.graph["comparisons"]["a"]["b"]
        self.rows = links.candidates(*self.args)
        self.key, = self.rows
        self.votes = {self.key: ["D", "原文", "原文", "P"]}

    def test_collapse_fields_preserve_history(self):
        before = deepcopy(self.graph)
        links.attach(*self.args, self.votes)
        counts = checker.verify(*self.args, self.votes)
        self.assertEqual((counts["choice_axes"], counts["choice_P"], counts["choice_pairs"]), (2, 1, 1))
        choice = self.pair.pop("choices")[self.key]
        self.assertEqual(choice["topics"], ["also", "scene"])
        self.assertEqual(choice["common"]["right"]["refs"], ["E1.1"])
        self.assertEqual(self.graph, before)

    def test_one_held_edge_and_one_withdrawn_slot(self):
        self.docs["a"]["groups"]["links"]["value"]["held"]["R1/S1"] = "hold"
        self.assertEqual(links.candidates(*self.args), {})
        self.docs["a"]["groups"]["links"]["value"]["held"].clear()
        self.pair["readings"]["H1"]["review"] = ["E1.2"]
        self.graph["profiles"]["b"]["passages"]["E1.2"] = dict(slot="E1")
        self.assertIn(self.key, links.candidates(*self.args))
        self.pair["reasons"]["H1"]["inherited"] = "撤回"
        links.attach(*self.args, {})
        checker.verify(*self.args, {})
        item, = self.pair["choices"].values()
        self.assertEqual((item["right"], item["state"], item["common"]), ([], "held", {}))
        self.assertFalse(choice_review.review(self.pair["choices"], lambda *_: self.fail("held evidence"), self.needs))

    def test_tampering_is_detected(self):
        links.attach(*self.args, self.votes)
        row = self.pair["choices"][self.key]
        for change in (dict(topics=["scene"]), dict(label="D"), dict(use="core"),
                       dict(left=row["right"]), dict(common={}), dict(question="错题")):
            original = row.copy()
            row.update(change)
            with self.assertRaises(ValueError):
                checker.verify(*self.args, self.votes)
            row.update(original)
        self.pair["choices"].clear()
        with self.assertRaises(ValueError):
            checker.verify(*self.args, self.votes)

    def test_unknown_and_bad_marks_are_local(self):
        def model(stage, _, rows):
            if stage == "choice_propose":
                return dict(items=[[1, "D", "不存在", "原文"], [2, "P", "", ""], [3, "D", "", ""]])
            self.assertEqual([v[3] for v in rows], ["3", "2", "1"])
            return dict(items=[[3, "目标甲", "目标乙", "交集", "P"], [2, "甲", "乙", "无依据", "U"],
                               [1, "甲", "乙", "同一", "D"], [1, "甲", "乙", "同一", "D"]])

        row = self.rows[self.key]
        votes = choice_review.review({k: dict(row, question=k) for k in "123"}, model, self.needs)
        self.assertEqual([links.decision(row, v)[0] for v in votes.values()], ["P", "U", "U"])
        self.assertEqual(links.decision(row, votes["1"])[1]["left"]["highlighted"], [])
        self.assertEqual(links.decision(row, votes["1"])[1]["left"]["refs"], ["E1.1"])
        self.assertEqual(links.decision(row, None)[0], "U")

    def test_mixed_case_empty_and_reverse(self):
        row = self.rows[self.key]
        for label, final, outcome in (("S", "S", "S"), ("D", "D", "D"), ("P", "D", "P"),
                                     ("U", "D", "U"), ("D", "S", "U")):
            def ask(stage, _, rows):
                if stage == "choice_propose":
                    return dict(items=[[1, label, "", ""]])
                return dict(items=[[1, "目标甲", "目标乙", "判断", final]])
            votes = choice_review.review(self.rows, ask, self.needs)
            fresh = fixture()
            links.attach(*fresh, votes)
            checker.verify(*fresh, votes)
            self.assertEqual(links.decision(row, votes[self.key])[0], outcome)
        self.assertEqual(list(choice_review.pages([("a", ["x" * 50])], limit=8)), [])
        self.assertEqual(len(list(choice_review.pages([("a", []), ("b", [])], count=1))), 2)

    def test_foreign_ballot_and_source_are_rejected(self):
        with self.assertRaises(ValueError):
            links.attach(*self.args, {self.key: ["D", "另一款", "原文", "D"]})
        self.graph["profiles"]["a"]["source_sha256"] = "other"
        with self.assertRaises(ValueError):
            links.candidates(*self.args)

    def test_long_standard_is_held_without_cutting_the_original(self):
        rid = self.rows[self.key]["left"][0]["question"]
        self.needs["questions"][rid]["source"]["compare"] = "长条件" * 4000
        self.assertFalse(choice_review.review(self.rows, lambda *_: self.fail("over budget"), self.needs))
        self.assertEqual(links.decision(self.rows[self.key], None)[2], "unreviewed")

    def test_order_binds_votes_only_to_the_pinned_inputs(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            sha = order.seal(root / "graph.json", self.needs)
            path = root / "receipt.json"
            code = {k: order.digest(Path(__file__).with_name(k + ".py")) for k in (
                "choice_links", "choice_review", "choice_links_check", "driver_basis", "driver_basis_check",
                "evidence_scope", "check_evidence_scope")}
            receipt = dict(scope={}, base={}, needs=sha, publishable=False, program=code,
                           files=dict(reviews=order.seal(root / "reviews.json", self.votes)))
            source = dict(path=str(path), sha256=order.seal(path, receipt))
            data = dict(pins={}, scope={}, ground=dict(source=dict(needs=sha)))
            for bad in (dict(scope={"version": "other"}), dict(pins={"profiles": "other"})):
                with self.assertRaises(ValueError):
                    order._bind_choices(dict(data, **bad), source, root, sha)
            order._bind_choices(data, source, root, sha)
            self.assertEqual(data["choice_reviews"], self.votes)
            self.assertEqual(data["pins"]["choice_receipt"], source["sha256"])
