"""Deterministic, non-category fixtures. No evaluation labels enter generation."""
from copy import deepcopy
from unittest import TestCase

import role_evidence as build
import role_evidence_check as check
from test_role_evidence import fixture, ask
import value_facets as facets


class Comparison(TestCase):
    def test_scope_notes_prefer_the_longer_supported_phrase_at_any_position(self):
        item = dict(reasons={"h": dict(text="抑制二次污染及残留", refs=["r"], standards=[])},
                    passages={"r": dict(text="避免二次污染和残留")})
        for name in ("减少桶内污染与二次污染及残留", "二次污染及桶内污染和残留"):
            self.assertEqual(facets.scope_notes(item, {"active": ["h"]}, {"name": name}, {}),
                             {"二次污染": ["r"], "残留": ["r"]})

    def setUp(self):
        self.data = fixture()
        self.data.update(local={s: {} for s in self.data["skus"]})
        for doc in self.data["docs"].values():
            doc["groups"]["reasons"]["value"]["whole"]["h"]["text"] = "light and strong"
        self.votes = build.propose(self.data, ask)
        self.old = build.generate(self.data, self.votes)

    def model(self, stage, instruction, payload):
        if stage == "benefit_catalogue":
            return dict(topics={"1": [["portable", ["light"], []]], "2": [["durable", ["strong"], []]]})
        raise AssertionError(stage)

    def test_joint_reverse_and_freeze(self):
        plan = facets.review(self.data, self.old, self.model)
        graph = build.generate(self.data, self.votes, plan)
        counts = check.verify(graph, self.data, self.votes, plan)
        self.assertEqual(graph["products"], self.old["products"])
        self.assertEqual(counts["axes"], 2)
        self.assertEqual(graph["benefits"]["products"]["a"]["reasons"], ["h"])
        self.assertEqual(len(graph["benefits"]["products"]["a"]["fields"]), 2)
        self.assertEqual(facets.review(self.data, self.old, None, plan), plan)
        self.data["skus"].reverse()
        self.assertEqual(build.generate(self.data, self.votes, plan), graph)

    def test_no_auto_upgrade(self):
        def incomplete(stage, instruction, payload):
            return dict(topics={"1": [["portable", ["light"], ["case"]]],
                                "2": [["durable", ["strong"], ["shell"]]]})
        plan = facets.review(self.data, self.old, incomplete)
        graph = build.generate(self.data, self.votes, plan)
        check.verify(graph, self.data, self.votes, plan)
        self.assertFalse(any(graph["benefits"]["by_axis"].values()))
        with self.assertRaises(ValueError):
            facets.catalogue(self.data, graph, lambda *args: {"topics": {}})

    def test_reject_misplaced_evidence(self):
        plan = facets.review(self.data, self.old, self.model)
        graph = build.generate(self.data, self.votes, plan)
        for edit in (lambda v: v["products"]["a"]["fields"]["life"]["paths"].clear(),
                     lambda v: v["products"]["a"]["fields"]["life"].update(state="no_match"),
                     lambda v: v["products"]["a"]["reasons"].append("h"),
                     lambda v: v["pairs"]["a"]["b"].update(ghost=["x"]),
                     lambda v: v["by_axis"].clear(),
                     lambda v: v["products"]["b"].update(local={"a/r": {}})):
            broken = deepcopy(graph)
            edit(broken["benefits"])
            with self.assertRaises(ValueError):
                check.verify(broken, self.data, self.votes, plan)

    def test_empty_topic_and_subject_do_not_widen(self):
        def sparse(*args):
            return dict(topics={"1": [], "2": [["durable", ["strong"], [""]]]})
        plan = facets.review(self.data, self.old, sparse)
        graph = build.generate(self.data, self.votes, plan)
        self.assertEqual(check.verify(graph, self.data, self.votes, plan)["pending_topics"], 2)
        self.assertFalse(graph["benefits"]["by_axis"])

    def test_verbatim_cue_is_not_a_claim(self):
        self.data["topics"]["life"]["name"] = "strong device"
        plan = facets.review(self.data, self.old, self.model)
        graph = build.generate(self.data, self.votes, plan)
        row = graph["benefits"]["products"]["a"]["fields"]["life"]
        self.assertEqual(row["notes"], {"strong": ["y"]})
        check.verify(graph, self.data, self.votes, plan)
        row["notes"].clear()
        with self.assertRaises(ValueError):
            check.verify(graph, self.data, self.votes, plan)

    def test_short_attribute_does_not_prove_longer_benefit(self):
        def model(*args):
            return dict(topics={"1": [["light", ["light"], []]],
                                "2": [["light resistant", ["light"], []]]})
        plan = facets.review(self.data, self.old, model)
        graph = build.generate(self.data, self.votes, plan)
        check.verify(graph, self.data, self.votes, plan)
        fields = graph["benefits"]["products"]["a"]["fields"]
        self.assertTrue(fields["carry"]["paths"])
        self.assertEqual(fields["life"]["state"], "review")
        self.assertFalse(fields["life"]["paths"])

    def test_same_source_paraphrase_keeps_literal_quote(self):
        doc = self.data["docs"]["a"]
        doc["groups"]["reasons"]["value"]["whole"]["h"]["text"] = "easy to carry"
        def model(*args):
            return dict(topics={"1": [["portable", ["light", "easy to carry"], []]], "2": []})
        plan = facets.review(self.data, self.old, model)
        graph = build.generate(self.data, self.votes, plan)
        check.verify(graph, self.data, self.votes, plan)
        row = graph["benefits"]["products"]["a"]["fields"]["carry"]
        self.assertEqual(next(iter(row["paths"].values()))["anchor"], "light")

    def test_unrelated_passage_is_separate(self):
        original = self.old["products"]["a"]["reasons"]["h"]
        original["refs"] = ["x"]
        plan = facets.review(self.data, self.old, self.model)
        build.project_benefits(self.old, self.data, plan)
        field = self.old["benefits"]["products"]["a"]["fields"]["life"]
        self.assertFalse(field["paths"])
        links = field["leads"]
        self.assertEqual(next(iter(links.values()))["basis"], "elsewhere")
        self.assertFalse(next(iter(links.values()))["reasons"])
