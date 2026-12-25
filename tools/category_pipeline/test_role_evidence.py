"""Synthetic fixtures use arbitrary units, products and purchase purposes."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import role_evidence as build
import role_evidence_check as audit
import role_evidence_order as job


def fixture():
    products, docs, links = {}, {}, {}
    for s in ("a", "b", "c"):
        slots = {"e": dict(kind="selling_point", evidence_id=s),
                 "t": dict(kind="positioning", evidence_id=s + "0", title="12kg")}
        facts = dict(value=dict(source_slots=slots))
        reason = dict(text="portable and robust", standards=["r"], sources=["x", "y"], role="核心")
        docs[s] = dict(identity=dict(sku=s, brand=s), source_sha256=s, passages={"x": ["e", "light"],
                       "y": ["e", "strong"]}, groups=dict(facts=facts, reasons=dict(value=dict(whole={"h": reason}))))
        hit = dict(object_match=True, ref="y", slot="e", evidence_id=s, quote="strong", claims=[0])
        question = dict(source=dict(question="portable?", compare="weight", refs=["x"]), codes=["w"])
        products[s] = dict(questions={s + "/r": question}, evidence={"strong": [hit, hit]},
                           parameters={"P.size": dict(raw="15")})
        entry = dict(reason="h", drivers=["w"], role="核心", recovered=False)
        link = dict(level="lead", config=[], evidence=[entry])
        links[s] = dict(links={"carry": link, "life": link} if s == "a" else {
            "life": dict(level="review", config=["P.size"], evidence=[])})
    drivers = {c: dict(name=title, members=[s + "/r" for s in docs] if c == "w" else [])
               for c, title in zip("wsu", ("light", "strong", "other"))}
    return dict(skus=list(docs), scope={"version": "v"}, source={}, drivers=drivers, docs=docs,
                measures={s + "/t": "unknown" for s in docs},
                market=dict(capacity_field="size", capacity_unit="kg"), nodes={s: dict(segment=None) for s in docs},
                topics={q: dict(name=q, question=q, compare=q) for q in ("carry", "life")},
                comparison=dict(products=products), purposes=dict(products=links),
                main={"a": [dict(sku="b", rank=1)], "b": [], "c": []})


def ask(stage, instruction, data):
    if stage == "compare_readback":
        return {}
    assert set(data) == {"purposes", "factors"}
    return dict(rows={k: [int(i) for i, row in data["purposes"].items()
                          if {"light": "carry", "strong": "life"}.get(title) == row[0]]
                      for k, title in data["factors"].items()})


class Grounding(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.votes = build.propose(self.data, ask)
        self.graph = build.generate(self.data, self.votes)

    def test_split_and_recall(self):
        counts = audit.verify(self.graph, self.data, self.votes)
        self.assertEqual([counts[k] for k in ("prior", "held", "direct", "added", "unique_reasons")],
                         [2, 1, 1, 1, 1])
        self.assertEqual(self.graph["pairs"]["a"]["b"]["axes"]["life"]["readback"], ["s"])
        self.assertEqual(self.graph["drivers"]["u"]["products"], [])
        self.assertEqual(self.graph["products"]["b"]["fields"]["life"]["paths"], {})
        self.assertEqual(counts["conflict_skus"], 3)
        self.data["skus"].reverse()
        self.assertEqual(self.graph, build.generate(self.data, self.votes))

    def test_disagreement_and_no_quote(self):
        self.votes[0]["s"] = []
        self.votes[2]["s"] = []
        self.data["comparison"]["products"]["a"]["questions"]["a/r"]["source"]["refs"] = []
        graph = build.generate(self.data, self.votes)
        self.assertEqual(graph["drivers"]["s"]["review"], ["life"])
        self.assertEqual(audit.verify(graph, self.data, self.votes)["empty_after"], 2)

    def test_missing_is_unknown(self):
        for raw in (None, "-", "NaN", 0, "12"):
            self.data["measures"].pop("b/t", None)
            cp = self.data["comparison"]["products"]["b"]
            cp["parameters"]["P.size"]["raw"] = raw
            cp["evidence"] = {}
            graph = build.generate(self.data, self.votes)
            self.assertEqual(audit.verify(graph, self.data, self.votes)["unknown"], 1)
            self.assertFalse(graph["products"]["b"]["conflicts"])
        self.data["market"] = {}
        self.data["measures"] = {}
        graph = build.generate(self.data, self.votes)
        self.assertEqual(audit.verify(graph, self.data, self.votes)["conflict_skus"], 0)

    def test_tampering(self):
        for change in (lambda g: g["products"]["a"]["passages"]["x"].update(text="other"),
                       lambda g: g["products"]["a"]["fields"]["life"]["paths"].clear(),
                       lambda g: g["products"]["a"]["fields"]["carry"]["paths"]["w"]["reasons"].append("h"),
                       lambda g: g["products"]["b"]["conflicts"].clear(),
                       lambda g: g["reverse"]["b"].clear(),
                       lambda g: g["pairs"]["a"]["b"]["axes"]["carry"]["both"].append("w"),
                       lambda g: g["drivers"]["w"]["products"].pop(),
                       lambda g: g.update(roles={})):
            bad = deepcopy(self.graph)
            change(bad)
            with self.assertRaises(ValueError):
                audit.verify(bad, self.data, self.votes)

    def test_paged_views_recover_only_missing_factors(self):
        calls = []

        def partial(stage, prompt, data):
            calls.append(len(data["factors"]))
            answer = ask(stage, prompt, data)
            if len(data["factors"]) > 1:
                del answer["rows"]["1"]
            return answer

        with patch.object(build, "PAGE_SIZE", 2):
            self.assertEqual(build.propose(self.data, partial), self.votes)
        self.assertEqual(sorted(calls), [1, 1, 1, 1, 1, 1, 2, 2, 2])
        for answer in ({"rows": {"1": []}}, {"rows": {"0": []}}, {"rows": {}}):
            with self.assertRaises(ValueError):
                build.propose(self.data, lambda *args: answer)

    def test_balanced_pages_cover_each_factor_once_per_view(self):
        for size in (0, 1, 64, 65, 129):
            with self.subTest(size=size):
                data = dict(self.data, drivers={str(i): dict(name=str(i)) for i in range(size)})
                pages = {f"driver_scope_{i}": [] for i in range(len(build.VIEWS))}

                def record(stage, prompt, payload):
                    factors = payload["factors"]
                    pages[stage].append(list(factors.values()))
                    return dict(rows={k: [] for k in factors})

                votes = build.propose(data, record)
                for view, vote in enumerate(votes):
                    batches = pages[f"driver_scope_{view}"]
                    self.assertEqual(len(batches), (size + 63) // 64)
                    self.assertEqual([k for batch in batches for k in batch],
                                     sorted(data["drivers"], reverse=view == 1))
                    self.assertEqual(vote, {k: [] for k in data["drivers"]})
                    if batches:
                        sizes = list(map(len, batches))
                        self.assertLessEqual(max(sizes), 64)
                        self.assertLessEqual(max(sizes) - min(sizes), 1)

    def test_invalid_votes(self):
        def mixed(stage, prompt, payload):
            answer = ask(stage, prompt, payload)
            if len(payload["factors"]) > 1:
                answer["rows"]["2"] = [1, len(payload["purposes"]) + 1]
            return answer
        self.assertEqual(build.propose(self.data, mixed), self.votes)
        for result in ({}, {"rows": {"1": [], "2": [True], "3": []}}):
            with self.assertRaises(ValueError):
                build.propose(self.data, lambda *args: result)

    def test_weak_claim_and_disputed_local_quote(self):
        for title, text, quote, decision in [("稳固静音", "稳固", "稳固", False),
                                             ("稳固静音", "兼顾稳固静音", "静音", True),
                                             ("clear bright", "clear", "bright panel", True)]:
            self.assertEqual(build.echoes(title, text, quote), decision)
        self.votes[0]["w"] = []
        self.votes[2]["w"] = []
        self.data["comparison"]["products"]["a"]["evidence"]["light"] = [
            dict(ref="x", slot="e", evidence_id="a", object_match=True, claims=[0], quote="light")]
        graph = build.generate(self.data, self.votes)
        self.assertEqual(audit.verify(graph, self.data, self.votes)["local_review"], 1)
        self.assertEqual(graph["pairs"]["a"]["b"]["axes"]["carry"]["both"], [])

    def test_gate(self):
        with self.assertRaises(ValueError):
            job.approved({}, dict(stage="full"), None, self.data)
        with self.assertRaises(ValueError):
            job.approved({"pilot": True}, dict(stage="pilot"), None, self.data)

    def test_subject_fallback_and_freeze(self):
        expected = self.data["measures"]
        self.assertEqual(build.review_measures(self.data, ask, {}), expected)
        self.assertEqual(build.review_measures(self.data, None, expected), expected)
        self.assertEqual(build.review_measures(self.data, lambda *a: {"rows": {"0": "whole"}}, {}),
                         {**expected, "a/t": "whole"})

    def test_different_factors_on_same_axis(self):
        links = self.data["purposes"]["products"]
        links["b"] = deepcopy(links["a"])
        self.data["comparison"]["products"]["a"]["evidence"].clear()
        graph = build.generate(self.data, self.votes)
        self.assertEqual(audit.verify(graph, self.data, self.votes)["alternatives"], 1)
        self.assertEqual(graph["pairs"]["a"]["b"]["axes"]["life"]["alternatives"], ["s"])
        self.assertEqual(graph["pairs"]["a"]["b"]["axes"]["carry"]["both"], ["w"])

    def test_offline_order_and_pin(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)

            def submit(agent, workspace, folder, run, phase, payload, **kwargs):
                path = root / (run + "-" + phase + ".json")
                job.write_state(path, payload)
                return path

            def run(name, skus, proof=None):
                data = dict(self.data, skus=skus, model="mock")
                cfg = dict(run_id=name, program_sha256=job.program_hash(), action=job.ACTION,
                           peer_plan_sha256="sha", pilot=proof)
                plan = root / (name + ".json")
                job.write_state(plan, cfg)
                with patch.object(job, "inputs", return_value=data), patch.object(job, "submit", submit), \
                     patch.object(job.comparison_order, "bounded", return_value=ask):
                    job.execute(plan, job.digest(plan), None, root)
                return root / "grounding" / name / "manifest.json"

            pilot = run("try-a", ["a", "b"])
            review = root / "review.json"
            job.write_state(review, dict(manifest=str(pilot), sha256=job.digest(pilot), decision="pass",
                                         reviewer="qa", checks=dict.fromkeys(job.CHECKS, True)))
            proof = dict(path=str(review), sha256=job.digest(review))
            full = run("all-b", ["a", "b", "c"], proof)
            self.assertEqual(job.read(full)["files"]["votes"], job.read(pilot)["files"]["votes"])
            job.write_state(pilot.parent / "votes.json", [])
            with self.assertRaises(ValueError):
                run("bad-c", ["a", "b", "c"], proof)
