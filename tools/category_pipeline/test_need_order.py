"""Offline order, replay, source integrity and pilot-gate tests."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import claim_checks
import claim_order
import intake
import need_order as job
from run import digest, fingerprint, write_state


class NeedOrderTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.plan = self.base / "pilot/plan.json"
        self.plan.parent.mkdir()
        self.scope = dict(category_code="test", project_id="p", version="v", fact_snapshot="f")
        src = self.base / "intake.json"
        docs, accepted = [], {}
        for sku in ("a", "b", "c"):
            identity = dict(self.scope, sku=sku, brand=sku)
            doc = dict(identity=identity, schema=intake.SCHEMA, groups={"facts": {"value": {"source_slots": {}}}})
            path = self.base / ("sku-" + sku + ".json")
            write_state(path, doc)
            docs.append(doc)
            accepted[sku] = dict(sha256=digest(path))
        self.all_skus = sorted(accepted)
        order = dict(count=len(accepted), scope_sha256=fingerprint(self.all_skus))
        write_state(src, dict(order=order, schema=intake.SCHEMA, status="verified", scope=self.scope,
                              accepted=accepted, excluded={}, errors={}))
        cc = self.base / "common/claims/initial/manifest.json"
        cc.parent.mkdir(parents=True)
        prior = self.base / "common/plan.json"
        write_state(prior, dict(action=claim_order.ACTION, run_id="initial", skus=self.all_skus,
                                manifest_sha256=digest(src)))
        graph = claim_checks.project(self.scope, {}, {}, {})
        claim_checks.summarize(graph, {})
        write_state(cc.parent / "graph.json", graph)
        order = dict(action=claim_order.ACTION, run_id="initial", count=len(accepted), stage="full",
                     plan_sha256=digest(prior))
        write_state(cc, dict(order=order, skus=self.all_skus, scope=self.scope, status="candidate",
                             graph_sha256=digest(cc.parent / "graph.json"),
                             counts=claim_checks.verify(graph, docs, self.scope)))
        self.cfg = dict(action=job.ACTION, model="mock", run_id="pilot", program_sha256=job.program_hash(),
                        manifest=str(src), manifest_sha256=digest(src), skus=["b", "a"],
                        claims_manifest=str(cc), claims_sha256=digest(cc))
        write_state(self.plan, self.cfg)
        self.pin = digest(self.plan)
        self.options, self.order, _, self.out = job.prepare(self.plan, self.pin)
        self.request = self.base / "request.json"
        write_state(self.request, self.order)
        self.manifest = self.out / "manifest.json"

    def run_pilot(self):
        def submit(agent, workspace, folder, session, phase, payload, *, task):
            file = folder / (phase + ".json")
            write_state(file, payload)
            return file

        def invoke(cmd, check):
            self.assertEqual(cmd[-3:-1], ["--worker", "--request"])
            job.worker(self.plan, self.pin, Path(cmd[-1]))

        def generate(scope, docs, cc, ask, workers, size):
            self.assertEqual((scope, workers, size), (self.scope, 8, 80))
            self.assertEqual([d["identity"]["sku"] for d in docs], ["a", "b"])
            return ask("names", "test", []), {"checked": True}

        with patch.object(job, "submit", side_effect=submit) as submitter, \
                patch.object(job.subprocess, "run", side_effect=invoke) as child, \
                patch("need_induction.generate", side_effect=generate), \
                patch("model_api.deepseek", return_value={"result": []}) as model, \
                patch("need_checks.verify", return_value={"valid": 2}) as check:
            job.execute(self.plan, self.pin, self.base, self.base)
            self.assertEqual(check.call_count, 2)
            self.assertEqual([c.args[4] for c in submitter.call_args_list], ["order", "ack"])
            self.assertEqual(submitter.call_args.args[5]["manifest_sha256"], digest(self.manifest))
            job.execute(self.plan, self.pin, self.base, self.base)
            self.assertEqual((model.call_count, child.call_count, check.call_count), (1, 1, 3))

    def test_worker_checks_registration_and_does_not_overwrite(self):
        write_state(self.request, dict(self.order, count=999))
        with self.assertRaisesRegex(ValueError, "任务单"):
            job.worker(self.plan, self.pin, self.request)
        self.assertFalse(self.out.exists())
        self.run_pilot()
        write_state(self.request, self.order)
        with self.assertRaisesRegex(ValueError, "已封存"):
            job.worker(self.plan, self.pin, self.request)
        write_state(self.out / "audit.json", {})
        with patch.object(job, "submit") as submit, self.assertRaisesRegex(ValueError, "摘要"):
            job.execute(self.plan, self.pin, self.base, self.base)
        self.assertEqual(submit.call_count, 1)

    def test_pilot_is_bound_to_all_inputs_and_seven_checks(self):
        self.run_pilot()
        full = dict(self.options, skus=self.all_skus, run_id="full")
        population = set(self.all_skus)
        with self.assertRaises(ValueError):
            job.gate(full, population)
        path = self.base / "approval.json"
        checks = dict(audiences=True, tasks=True, scenes=True, concerns=True,
                      standards=True, links=True, negative=True)
        for missing in (*checks, None):
            write_state(path, dict(decision="pass", reviewer="independent", manifest=str(self.manifest),
                                   sha256=digest(self.manifest), checks={k: True for k in checks if k != missing}))
            full["pilot"] = dict(path=str(path), sha256=digest(path))
            if missing:
                with self.assertRaises(ValueError):
                    job.gate(full, population)
        self.assertEqual(job.gate(full, population), "full")
        for key in ("program_sha256", "model", "manifest_sha256", "claims_sha256", "size"):
            with self.subTest(key=key), self.assertRaises(ValueError):
                job.gate({**full, key: "changed"}, population)
        write_state(self.out / "graph.json", {})
        with self.assertRaises(ValueError):
            job.gate(full, population)

    def test_replay_only_for_same_inputs_and_exact_request(self):
        self.run_pilot()
        index = self.out / "response-index.json"
        entry, = (self.out / "calls").glob("*.json")
        write_state(index, dict(requests={entry.stem: digest(entry)}, skus=["a", "b"],
                                manifest_sha256=self.cfg["manifest_sha256"]))
        cfg = dict(self.cfg, resume_calls=dict(path=str(index), sha256=digest(index)))
        with patch("model_api.deepseek", side_effect=AssertionError):
            ask = claim_order.requester("mock", self.base / "resumed", job.prior_calls(cfg))
            self.assertEqual(ask("names", "test", []), {"result": []})
            with self.assertRaises(AssertionError):
                ask("names", "changed", [])
        for change in (dict(claims_sha256="other"), dict(skus=self.all_skus)):
            with self.assertRaisesRegex(ValueError, "缓存范围"):
                job.prior_calls(dict(cfg, **change))

    def test_bad_scope_and_changed_sources_are_refused_before_generation(self):
        for change in (dict(skus=[]), dict(skus=["a", "a"]), dict(skus=["other"]), dict(skus=self.all_skus),
                       dict(workers=0), dict(size=101), dict(run_id="../invalid"), dict(claims_sha256="bad")):
            write_state(self.plan, dict(self.cfg, **change))
            with self.subTest(change=change), self.assertRaises(ValueError):
                job.prepare(self.plan, digest(self.plan))
        write_state(self.plan, self.cfg)
        write_state(self.base / "sku-c.json", {})
        with self.assertRaisesRegex(ValueError, "变更"):
            job.materials(self.cfg, self.scope)
        write_state(self.base / "common/plan.json", {})
        with self.assertRaisesRegex(ValueError, "摘要"):
            job.prepare(self.plan, self.pin)
