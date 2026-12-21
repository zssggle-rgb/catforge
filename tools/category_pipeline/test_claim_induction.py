"""Synthetic business regression and integrity checks, independent of category or provider."""
from copy import deepcopy
from unittest import TestCase
from unittest.mock import patch

import claim_checks as checks
import claim_induction as ci
import claim_order as job
import claim_review as cr
import intake
import test_intake
from claim_source import from_intake
from run import digest, write_state


def respond(stage, instruction, data):
    if stage in ("read", "retry", "single"):
        return {"rows": {i: [["消除干扰", next(iter(quotes)), "", ""],
                             ["保留提示", next(iter(quotes)), "", ""]] for i, quotes, _ in data}}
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
        checks.summarize(self.graph, {"消除干扰": "用途", "保留提示": "用途"})
        result = checks.verify(self.graph, self.docs, self.scope)
        self.assertEqual((result["comparisons"], result["catalogue"], result["comparison_members"]), (1, 2, 2))
        next(iter(self.graph["comparisons"].values()))["skus"].append("other")
        with self.assertRaises(ValueError):
            checks.verify(self.graph, self.docs, self.scope)

    def test_parent_requires_existing_literal_and_independent_support(self):
        keys = ["a/1", "b/2", "a/3"]
        names = ["定时提醒", "提醒", "提示"]
        graph = dict(catalogue={n: dict(name=n, coverage="跨品牌", skus=["a", "b"], members=keys)
                                for n in names})
        hints = {k: {"提醒": "提醒", "提示": "提示"} for k in keys}
        self.assertEqual(ci.comparisons(graph, hints), {"定时提醒": "提醒"})
        del hints["b/2"]
        self.assertFalse(ci.comparisons(graph, hints))
        graph["catalogue"]["提醒"]["coverage"] = "单款"
        self.assertFalse(ci.comparisons(graph, {k: {"提醒": "提醒"} for k in keys}))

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
        keys = sorted(self.sources)
        cues = {k: {} for k in keys}
        k = keys[0]
        text = next(iter(self.sources[k]["quotes"].values()))
        cues[k] = {"附加用途": text.casefold()}
        with patch.object(cr, "hints", return_value=cues):
            rows, audit = cr.review(self.sources, self.rows, self.names, lambda *a: {"pass": [1]}, 1)
        self.assertEqual(len(audit["changes"]), 1)
        self.assertEqual(len(audit["reviewed"]), len(self.sources))
        self.assertEqual(sum(len(r["claims"]) for r in rows.values()), 2 * len(self.sources) + 1)
        self.assertTrue(all(len(r["claims"]) == 2 for r in self.rows.values()))
        graph = checks.project(self.scope, self.sources, rows, {**self.names, "附加用途": "附加用途"})
        checks.verify_review(graph, audit)
        corrupt = deepcopy(graph)
        corrupt["slots"][k]["decision"]["claims"].pop()
        with self.assertRaises(ValueError):
            checks.verify_review(corrupt, audit)

    def test_invalid_reference_rejected(self):
        edit = cr.Edit("k", -1, "新用途", "1")
        kept, errors = cr.confirm([(edit, ["原话", "", "新用途"])], lambda *a: {"pass": [9]})
        self.assertFalse(kept)
        self.assertEqual(errors, [9])
        with self.assertRaises(ValueError):
            cr.confirm([], lambda *a: {})

    def test_merge_never_force_conflicts(self):
        pairs = ci.merge(["甲", "乙", "丙", "丁"], lambda *args: {"groups":
                         {"甲": [1, 2, 3], "丁": [3, 4], "越界": [4, 5]}})
        self.assertEqual(pairs, [("甲", "甲"), ("乙", "甲"), ("丁", "丁")])
        group = [["甲", "乙", "丙"]]
        self.assertEqual(ci.vet(group, lambda *args: {"keep": {"共同": ["甲", "丁"]}}), {})
        self.assertEqual(ci.vet(group, lambda *args: {"keep": {"共同": ["甲", "乙"]}}),
                         {"乙": "共同", "甲": "共同"})

    def test_link_acceptance_local_to_slot(self):
        aliases = {"消除干扰": "安静", "保留提示": "通知"}
        def ask(stage, instruction, data):
            self.assertEqual(stage, "decide")
            return {"pass": [1]}
        rows, audit = cr.review(self.sources, self.rows, aliases, ask, 1)
        self.assertEqual(sum(x["use"] == "安静" for r in rows.values() for x in r["claims"]), 1)
        self.assertTrue(audit["held"])
        graph = checks.project(self.scope, self.sources, rows, self.names)
        graph["schema"] = "checked-claims-v2"
        checks.summarize(graph, {})
        checks.verify(graph, self.docs, self.scope)
        first = next(iter(graph["slots"].values()))["decision"]["claims"][0]
        first.pop("use")
        with self.assertRaises(ValueError):
            checks.verify(graph, self.docs, self.scope)

    def test_hints_exclude_entire_brand_and_count_distinct_models(self):
        src, ds = {}, {}
        for i in range(7):
            brand = "A" if i < 2 else "B" if i < 5 else "C"
            for pos in range(2):
                key = f"{i}/{pos}"
                src[key] = dict(identity=dict(brand=brand, sku=str(i)), quotes={"1": "提示信息"})
                ds[key] = dict(claims=[dict(name="提示信息")])
        hints = cr.hints(src, ds, {"提示信息": "提示信息"})
        self.assertIn("提示信息", hints["0/1"])
        self.assertFalse(hints["2/1"])
        self.assertEqual(hints["0/1"], hints["0/0"])

    def test_screen_and_no_promotion_from_endorsements(self):
        pairs = {"安静": "平稳", "定时通知": "通知", "照明": "照明"}
        kept = cr.screen(pairs, lambda _, __, data: {"keep": [i for i, k, v in data if v in k]}, 1)
        self.assertEqual(kept, {**pairs, "安静": "安静"})
        empty = {k: dict(status="背书", claims=[]) for k in self.sources}
        cues = {k: {"独立提示": "提示"} for k in self.sources}
        with patch.object(cr, "hints", return_value=cues):
            result, audit = cr.review(self.sources, empty, {}, lambda *a: self.fail(), 1)
        self.assertFalse(audit["changes"])
        self.assertEqual(empty, result)

    def test_distinct_purpose_supported_by_literal_only_once(self):
        src = {"k": dict(identity=dict(brand="a", sku="0"), quotes={"1": "配备定时提醒功能和提示灯"})}
        rows = {"k": dict(status="有承诺", claims=[dict(name="照明", ref="1")])}
        out, log = cr.review(src, rows, {"照明": "照明"}, lambda *a: {"pass": [1, 1]}, 1)
        self.assertEqual([c["use"] for c in out["k"]["claims"]], ["照明", "定时提醒"])
        self.assertTrue(log["changes"]["k"]["actions"][0]["accepted"])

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
                                 checks=dict(common=True, unique=True, routes=True, negative=True,
                                             scope=True, secondary=True)))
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
