"""No-network comparison controls. The fixture category is unrelated to the acceptance sample."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

import comparison_evidence as ev
import comparison_order as job
from comparison_verify import readback, verify
from run import digest, write_state


class PageRetryTest(TestCase):
    def test_split_preserves_original_ids_and_does_not_fill_gaps(self):
        fail = json.JSONDecodeError("broken", "", 0)
        ask = Mock(side_effect=[fail, {"rules": {"1": ["first"]}}, {"rules": {"2": ["third"]}}])
        rows = {"1": "a", "2": "b", "3": "c"}
        reply = ev._page(ask, "compare_purposes", "task", dict(values=rows, uses=["t"]))
        self.assertEqual(reply["rules"], {"1": ["first"], "3": ["third"]})
        self.assertEqual(ask.call_args.args[2], dict(values={"1": "b", "2": "c"}, uses=["t"]))
        ask = Mock(side_effect=[ValueError("did not finish"), {"review": {"1": []}}, {"review": {}}])
        self.assertEqual(ev._page(ask, "compare_counterexample", "task", dict(rows=rows)), {"review": {"1": []}})

    def test_propagate_business_errors_and_incomplete_singletons(self):
        for error, rows in [(ValueError("budget"), {"1": "a", "2": "b"}),
                            (json.JSONDecodeError("broken", "", 0), {"1": "a"})]:
            ask = Mock(side_effect=error)
            with self.assertRaises(ValueError):
                ev._page(ask, "compare_purposes", "task", dict(values=rows))
            self.assertEqual(ask.call_count, 1)


class EvidenceTest(TestCase):
    def setUp(self):
        self.scope = dict(project_id="p", category_code="audio", version="v")
        self.old = dict(scope=self.scope, drivers={"one": dict(name="耳机轻便又防水", members=["a/R1"])},
                        questions={"a/R1": dict(codes=["one"])}, sources={"a": "h", "b": "i"})
        self.claims = dict(scope=self.scope, slots={})
        self.docs = {}
        for s, quote in (("a", "充电盒防水"), ("b", "耳机防水")):
            row = dict(kind="selling_point", title="", description=quote, evidence_id=s)
            self.docs[s] = dict(identity=dict(self.scope, sku=s, brand=s), source_sha256=self.old["sources"][s],
                                passages={"E.1": ["E", quote]},
                                groups=dict(facts=dict(value=dict(source_slots=dict(E=row)))))
            self.claims["slots"][s + "/E"] = dict(evidence_id=s, decision=dict(
                claims=[dict(name=quote, use="防水", ref="1")]))
        proposals = {"rules": {"1": [["耳机轻便", ["耳机"], ["轻便"]], ["耳机防水", [], ["耳机防水"]]]}}
        catalog = ev.dictionary(self.old["drivers"], [], Mock(return_value=proposals), 1)
        self.draft = catalog
        self.catalog = catalog = ev.reconcile(self.old, catalog, catalog)
        self.topic = next(i for i, name in catalog["topics"].items() if name == "耳机轻便又防水")
        p = ev.review(self.docs, self.claims, catalog)
        self.audit = dict(catalog=catalog, decisions=p)
        self.graph = ev.project(self.docs, self.claims, self.old, catalog, self.audit['decisions'])

    def check(self, graph):
        return verify(graph, self.docs, self.claims, self.old, self.audit)

    def test_discovery_is_blind_and_order_invariant(self):
        for docs in (self.docs, dict(reversed(self.docs.items()))):
            votes = ev.review(docs, self.claims, self.catalog)
            self.assertEqual(votes, {"a/E": [], "b/E": [[self.topic, "E.1", "耳机防水"]]})
        self.assertEqual(self.check(self.graph)["quoted"], 0)
        self.assertEqual(self.graph["products"]["b"]["drivers"]["one"]["state"], "related")
        self.assertEqual(self.graph["products"]["a"]["drivers"]["one"]["state"], "review")
        self.assertEqual(ev.compare(self.graph, "a", "b"), ev.compare(self.graph, "b", "a"))
        self.assertIsNone(ev.compare(self.graph, "a", "b")["耳机防水"]["a"])
        self.assertEqual(len(self.graph["source_terms"]["防水"]), 2)
        with self.assertRaises(ValueError):
            ev.compare(self.graph, "a", "a")

    def test_reverse_and_omission(self):
        self.assertEqual(set(ev.trace_value(self.graph, "a", "one")), {"a/R1"})
        self.assertEqual(set(ev.lookup(self.graph, ["防水"])), {"a", "b"})
        with self.assertRaises(ValueError):
            ev.lookup(self.graph, "防水")
        self.audit["decisions"]["b/E"] = []
        fresh = ev.project(self.docs, self.claims, self.old, self.catalog, self.audit["decisions"])
        with self.assertRaises(ValueError):
            self.check(fresh)

    def test_wrong_object_and_missing_patterns(self):
        rules = {"rules": {"1": [["防护", ["充电盒"], ["防水"]]]}}
        draft = ev.dictionary(self.old["drivers"], [], Mock(return_value=rules), 1)
        cat = ev.reconcile(self.old, draft, draft)
        decisions = ev.review(self.docs, self.claims, cat)
        fresh = ev.project(self.docs, self.claims, self.old, cat, decisions)
        self.assertFalse(fresh["products"]["b"]["evidence"])
        self.assertFalse(ev.leads(fresh, "耳机轻便又防水")["b"][0]["object_match"])
        self.assertIsNone(ev.compare(fresh, "a", "b")["防水"]["b"])
        with self.assertRaises(ValueError):
            ev.dictionary(self.old["drivers"], [], Mock(return_value={"rules": {}}), 1)

    def test_independent_reread_not_voting(self):
        def read(stage, prompt, payload):
            self.assertEqual(stage, "compare_counterexample")
            self.assertEqual(payload["rows"]["1"][0], "耳机轻便又防水")
            return {"review": {"1": ["耳机防水/*/耳机防水", "轻便/耳机/佩戴轻便"]}}
        cat = ev.challenge(self.docs, self.claims, self.old, self.draft, read, 1)
        self.assertEqual(cat["pending"], [])
        self.assertEqual(cat["parts"]["one"], ["耳机防水","轻便"])
        self.assertEqual(len(ev.review(self.docs, self.claims, ev.reconcile(self.old, self.draft, cat))["b/E"]),1)

    def test_business_readback_is_blind_and_rejects_ungrounded_quotes(self):
        for text, result in (("耳机防水", "partial"), ("充电盒防水", "unknown")):
            fn = Mock(return_value={"checks": {"1": ["partial", text, "仅有防水"]}})
            report = readback(self.graph, self.old, fn)
            self.assertEqual(report[0]["verdict"], result)
            self.assertEqual(fn.call_args.args[2], {"1": ["耳机轻便又防水", ["耳机防水"]]})
        self.assertEqual(readback(self.graph, self.old, None, exclude={"b"}), [])
        with self.assertRaises(ValueError):
            readback(self.graph, self.old, None, focus=[["b", "不存在", ""]])

    def test_tampering_and_scope(self):
        for edit in (
            lambda g: g["index"].clear(),
            lambda g: g["source_terms"].clear(),
            lambda g: g["products"]["b"]["evidence"]["耳机轻便又防水"][0].update(quote="耳机轻便"),
            lambda g: g["products"]["a"].update(source_sha256="i"),
            lambda g: g["products"]["b"]["drivers"]["one"].update(state="supported"),
            lambda g: g.update(scope={}),
        ):
            bad = deepcopy(self.graph)
            edit(bad)
            with self.assertRaises(ValueError):
                self.check(bad)
        self.claims["slots"]["a/E"]["evidence_id"] = "other"
        with self.assertRaises(ValueError):
            ev.sources(self.docs["a"], self.claims)

    def test_new_source_withdrawal(self):
        self.docs["b"]["groups"]["facts"]["value"]["source_slots"] = {}
        self.audit["decisions"].pop("b/E")
        fresh = ev.project(self.docs, self.claims, self.old, self.catalog, self.audit["decisions"])
        self.assertEqual(self.check(fresh)["anchors"], 0)
        self.assertEqual(ev.compare(fresh, "a", "b"), {})
        self.assertEqual(len(fresh["source_terms"]["防水"]), 1)

    def test_unmapped_driver_retained(self):
        response = {"rules": {"1": [["有依据", [], ["有依据"]]]}}
        out = ev.dictionary({"a": {"name": "有依据"}, "b": {"name": "新价值"}}, [],
                            Mock(return_value=response), 1)
        self.assertEqual(out["parts"]["b"], ["新价值"])
        self.assertEqual(out["pending"], ["b"])

    def test_budget_scales_by_catalogue_pages_and_remains_capped(self):
        self.assertEqual(job.budget_ceiling(1), 20)
        self.assertEqual(job.budget_ceiling(ev.PAGE_SIZE * 5), 24)
        self.assertEqual(job.budget_ceiling(ev.PAGE_SIZE * 5 + 1), 28)

    def test_no_network_resume_and_limit(self):
        with TemporaryDirectory() as root, patch("model_api.deepseek", side_effect=[TimeoutError(), {"rows": {}}]) as model:
            cache = Path(root)
            ask = job.bounded("model", cache, 2)
            self.assertEqual(ask("read", "same", {}), {"rows": {}})
            replay = job.bounded("model", cache, 2)
            self.assertEqual(replay("read", "same", {}), {"rows": {}})
            with self.assertRaises(ValueError):
                replay("read", "updated", {})
            self.assertEqual(model.call_count, 2)

    def test_optional_readback_fails_closed_and_respects_budget(self):
        with TemporaryDirectory() as root, patch("model_api.deepseek", side_effect=ValueError()) as model:
            ask = job.bounded("model", Path(root), 2)
            self.assertEqual(ask("compare_readback", "test", {}), {})
            self.assertEqual(ask("compare_readback", "test", {}), {})
            self.assertEqual(model.call_count, 2)

    def test_registration_both_stages_refusal_and_replay(self):
        with TemporaryDirectory() as root:
            self.root = Path(root)
            graph = deepcopy(self.old)
            graph["sources"]["c"] = "extra"
            common = dict(action=job.ACTION, program_sha256=job.program_hash(), workers=1, budget=4,
                          baseline_sha256="b", manifest_sha256="m")

            def submit(agent, workspace, folder, run, phase, payload, task):
                p = workspace / (run + "-" + phase + ".json")
                write_state(p, payload)
                return p

            plan = self.root / "plan.json"
            def execute(run, **kw):
                write_state(plan, dict(common, run_id=run, **kw))
                job.execute(plan, digest(plan), None, self.root)
            with patch.object(job, "inputs", return_value=(self.docs, self.claims, graph, "model")), \
                 patch.object(job, "submit", side_effect=submit), \
                 patch.object(job, "readback", return_value=[]), \
                 patch.object(ev, "dictionary", return_value=self.draft), \
                 patch.object(ev, "challenge", return_value=self.draft) as calls:
                with self.assertRaisesRegex(ValueError, "预算"):
                    execute("over", budget=job.budget_ceiling(len(graph["drivers"])) + 1)
                execute("pilot")
                execute("pilot")
                graph["sources"].pop("c")
                with self.assertRaises(ValueError):
                    execute("full")
                graph["sources"]["c"] = "extra"
                pilot = self.root / "comparison/pilot/manifest.json"
                approval = self.root / "pass.json"
                write_state(approval, dict(manifest=str(pilot), sha256=digest(pilot), decision="pass",
                                           reviewer="test", checks=dict.fromkeys(job.CHECKS, True)))
                self.docs["c"] = deepcopy(self.docs["b"])
                self.docs["c"]["identity"].update(sku="c")
                self.docs["c"].update(source_sha256="extra")
                self.docs["c"]["groups"]["facts"]["value"]["source_slots"] = {}
                execute("full", pilot=dict(path=str(approval), sha256=digest(approval)), skus=["a", "b", "c"])
                self.assertEqual(calls.call_count, 1)
