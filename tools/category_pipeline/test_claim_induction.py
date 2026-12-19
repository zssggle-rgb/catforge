"""Synthetic business regression and integrity checks, independent of category or provider."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import claim_checks as checks
import claim_induction as ci
import claim_order as job
import intake
import test_intake
from claim_source import from_intake
from run import digest, write_state


def respond(stage, instruction, data):
    if stage in ("read", "retry", "single"):
        return {"rows": {i: [["消除干扰", next(iter(quotes)), "", ""],
                             ["保留提示", next(iter(quotes)), "", ""]] for i, quotes, _ in data}}
    if stage == "review":
        return {"changes": {}}
    if stage == "merge":
        return {"groups": {}}
    raise AssertionError(stage)


class ClaimTests(TestCase):
    def setUp(self):
        case = test_intake.IntakeTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        self.case = case
        self.base = case.plan.parent
        doc = intake.project(case.bundle, "frozen")
        self.scope = case.cfg["scope"]
        other = deepcopy(doc)
        other["identity"].update(sku="other", brand="new")
        self.docs = [doc, other]
        self.sources = dict(pair for d in self.docs for pair in from_intake(d))
        self.assertTrue(self.sources)
        self.rows, self.names, self.audit = ci.induce(self.sources, sorted, respond, 2, 6)
        self.graph = checks.project(self.scope, self.sources, self.rows, self.names)
        checks.summarize(self.graph, {})

    def test_same_purpose_union_does_not_remove_originals(self):
        def ask(stage, instruction, data):
            return {"groups" if stage == "compare" else "keep": {"用途": ["消除干扰", "保留提示"]}}
        checks.summarize(self.graph, ci.comparisons(self.graph, ask, 1))
        result = checks.verify(self.graph, self.docs, self.scope)
        self.assertEqual((result["comparisons"], result["catalogue"], result["comparison_members"]), (1, 2, 2))
        next(iter(self.graph["comparisons"].values()))["skus"].append("other")
        with self.assertRaises(ValueError):
            checks.verify(self.graph, self.docs, self.scope)

    def test_multi_purpose_duplicate_coverage(self):
        counts = checks.verify(self.graph, self.docs, self.scope)
        self.assertEqual(counts["跨品牌"], 2)
        self.assertEqual(counts["members"], 4)
        self.assertEqual(counts["claims"], 2 * len(self.sources))
        self.assertEqual(len(list(checks.evidence(self.docs[0], self.graph))), len(self.sources))
        self.assertEqual(ci.induce(dict(reversed(list(self.sources.items()))), sorted, respond, 1, 1)[:2],
                         (self.rows, self.names))

    def test_scope_and_broken_refs(self):
        for action in ("method", "measure", "ref", "slot", "member", "status", "approval", "brand", "hash"):
            graph = deepcopy(self.graph)
            node = next(iter(graph["catalogue"].values()))
            slot = next(iter(graph["slots"].values()))
            if action == "slot":
                graph["slots"].popitem()
            elif action == "member":
                node["members"].popitem()
            elif action == "brand":
                node["brands"].pop()
            elif action == "approval":
                graph["review_status"] = "approved"
            elif action == "status":
                slot["decision"]["status"] = "处理失败"
            elif action == "hash":
                slot["input_sha256"] = "stale"
            else:
                slot["decision"]["claims"][0][action] = "fabricated"
            with self.subTest(action=action), self.assertRaises((ValueError, KeyError)):
                checks.verify(graph, self.docs, self.scope)

    def test_independent_claim_and_withheld(self):
        row = ci.parse([["提示", 1, "屏幕", "99%"], ["提示", 1, "屏幕", ""]], {"1": "屏幕提示"})
        self.assertEqual(len(row["claims"]), 1)
        self.assertEqual(row["withheld"], [["提示", "measure"]])
        for reason in ("参数", "背书", "空泛", "待核"):
            self.assertEqual(ci.parse(reason, {})["status"], reason)
        with self.assertRaises(ValueError):
            ci.parse([], {})
        with self.assertRaises(ValueError):
            ci.parse([["提示", 9, "", ""]], {"1": "提示"})

    def test_missing_answer_is_not_a_negative(self):
        batch = [("k", [{"1": "提示"}, []])]
        decision = ci.propose(batch, lambda *args: {})["k"]
        self.assertEqual(decision["status"], "处理失败")
        self.assertEqual(ci.propose(batch, lambda stage, *args: {} if stage == "read" else respond(stage, *args))
                         ["k"]["status"], "有承诺")

    def test_local_recheck(self):
        batch = [("k", [{"1": "屏幕提示"}, []], ci.parse("待核", {}))]
        for passed in ([], ["1"]):
            def ask(stage, instruction, data):
                if stage == "review":
                    return {"changes": {"1": [["提示", "1", "屏幕", ""]]}}
                return {"accept": passed}
            action = ci.inspect(batch, ask)["k"]
            self.assertEqual(action["state"], "采纳" if passed else "保留待核")
            self.assertEqual(action["before"]["status"], "待核")
        with self.assertRaises(ValueError):
            ci.inspect(batch, lambda *args: {"changes": {"2": "参数"}})

    def test_merge_never_force_conflicts(self):
        pairs = ci.merge(["甲", "乙", "丙", "丁"], lambda *args: {"groups":
                         {"甲": [1, 2, 3], "丁": [3, 4], "越界": [4, 5]}})
        self.assertEqual(pairs, [("甲", "甲"), ("乙", "甲"), ("丁", "丁")])
        group = [["甲", "乙", "丙"]]
        self.assertEqual(ci.vet(group, lambda *args: {"keep": {"共同": ["甲", "丁"]}}), {})
        self.assertEqual(ci.vet(group, lambda *args: {"keep": {"共同": ["甲", "乙"]}}),
                         {"乙": "共同", "甲": "共同"})

    def test_independent_promises_are_not_lost_on_merge(self):
        aliases = {"消除干扰": "提醒", "保留提示": "提醒", "不同用途": "额外承诺", "不受干扰": "减少打扰"}
        checked, held = ci.reconcile(self.rows, aliases, lambda *args: {"pass": [1]}, 1)
        self.assertEqual(checked["保留提示"], "保留提示")
        self.assertEqual(checked["消除干扰"], "消除干扰")
        self.assertEqual(len(held), 3)

    def test_pilot_gate(self):
        cfg = dict(skus=["a"], program_sha256=job.program_hash(), manifest_sha256="pin", model="test", size=8)
        population = {"a", "b", "c"}
        self.assertEqual(job.gate(cfg, population), "pilot")
        cfg["skus"] = sorted(population)
        with self.assertRaises(ValueError):
            job.gate(cfg, population)
        path = self.base / "result.json"
        graph = self.base / "graph.json"
        write_state(graph, self.graph)
        write_state(path, dict(status="candidate", order=dict(stage="pilot", pipeline=job.signature(cfg)),
                               skus=["a", "b"], brands=["x", "y"], counts={"跨品牌": 1}, graph_sha256=digest(graph)))
        signed = self.base / "sign.json"
        write_state(signed, dict(decision="pass", manifest=str(path), sha256=digest(path),
                                 checks=dict(common=True, unique=True, routes=True, negative=True)))
        cfg["pilot"] = dict(path=str(signed), sha256=digest(signed))
        self.assertEqual(job.gate(cfg, population), "full")
        for key in ("model", "program_sha256", "manifest_sha256", "size"):
            with self.assertRaises(ValueError):
                job.gate({**cfg, key: "changed"}, population)
        write_state(graph, {})
        with self.assertRaises(ValueError):
            job.gate(cfg, population)

    def test_cached_attempts(self):
        with patch("model_api.deepseek", side_effect=[ValueError, {"rows": {}}]) as fake, patch("time.sleep"):
            ask = job.requester("m", self.base / "calls")
            for _ in range(2):
                self.assertEqual(ask("read", "task", []), {"rows": {}})
        self.assertEqual(fake.call_count, 2)
        self.assertEqual(job.usage(self.base / "calls")["calls"], {"read": 1, "read_failed": 1})
        saved = next(p for p in (self.base / "calls").glob("*.json") if not p.name.startswith("failure-"))
        prior = saved.parent, {saved.stem: digest(saved)}
        with patch("model_api.deepseek", side_effect=AssertionError):
            ask = job.requester("m", self.base / "resumed", prior)
            self.assertEqual(ask("read", "task", []), {"rows": {}})
            self.assertEqual(job.usage(self.base / "resumed")["calls"], {"read_reused": 1})
            with self.assertRaises(AssertionError):
                ask("read", "changed", [])
            write_state(saved, {})
            with self.assertRaises(ValueError):
                job.requester("m", self.base / "altered", prior)("read", "task", [])

    def test_recovery_uses_compact_local_ids(self):
        calls = []
        def ask(stage, instruction, data):
            calls.append((stage, len(data)))
            return {"rows": {}} if stage != "single" else respond(stage, instruction, data)
        rows = ci.propose([(n, [{"1": "提示"}, []]) for n in range(9)], ask)
        self.assertEqual(calls[:3], [("read", 9), ("retry", 8), ("retry", 1)])
        self.assertTrue(all(v["status"] == "有承诺" for v in rows.values()))
