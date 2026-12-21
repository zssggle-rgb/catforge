"""Synthetic compact-v2 → category readback. No network, real products or model."""
import json
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch

import intake
import intake_openclaw
import test_compact
from intake_check import check, validate_source
from run import digest, fingerprint, write_state
from semantic import material
from start import start


class IntakeTests(TestCase):
    def setUp(self):
        fixture = test_compact.CompactTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        _, self.bundle = fixture.run_case(4)
        base = fixture.case.base
        fixture.case.path.rename(base / "deployment.json")
        self.source = fixture.case.batch.out
        self.source_report = self.source / "report.json"
        self.plan = base / "intake.json"
        self.order = base / "requested.json"
        scope = {k: self.bundle["identity"][k] for k in ("project_id", "category_code", "version", "fact_snapshot")}
        self.cfg = dict(action=intake.ACTION, source=".", source_run=self.source.name, scope=scope,
                        report_sha256=digest(self.source_report), run_id="trial", excluded={},
                        program_sha256=intake.program_hash())
        self.register()

    def register(self):
        write_state(self.plan, self.cfg)
        self.pin = digest(self.plan)
        self.job = intake.prepare(self.plan, self.pin)
        write_state(self.order, self.job.order)
        self.manifest = self.job.output / "manifest.json"

    def test_complete_and_readback(self):
        with patch("model_api.deepseek", side_effect=AssertionError):
            result = intake.execute(self.plan, self.pin, self.order)
        self.assertEqual(result["status"], "verified", intake.read(self.manifest)["errors"])
        docs = list(intake.verified_materials(self.manifest, result["manifest_sha256"]))
        self.assertEqual(len(docs), 1)
        doc = docs[0]
        self.assertEqual(doc["groups"], self.bundle["groups"])
        facts = doc["groups"]["facts"]["value"]
        self.assertEqual(facts["parameters"]["P.value"]["raw"], 0)
        self.assertEqual(facts["origins"]["P.switch"]["state"], "explicit_negative")
        self.assertIn("P.missing", facts["unknown"])
        self.assertNotIn("P.missing", facts["parameters"])
        sections, products = material(doc)
        self.assertEqual(set(products), {"S1", "S2"})
        self.assertEqual(sections["scenes"].keys(), {"R1"})
        self.assertEqual(sections["criteria"]["R1"][-1].keys(), {"R1/S1"})
        self.assertEqual(doc["point_whole"], {"S1": ["H1"], "S2": ["H1"]})
        with self.assertRaises(FileExistsError):
            intake.execute(self.plan, self.pin, self.order)
        write_state(self.job.output / "sku-S.json", {})
        with self.assertRaisesRegex(ValueError, "变更"):
            list(intake.verified_materials(self.manifest, result["manifest_sha256"]))

    def test_pinned_scope_and_request(self):
        with self.assertRaises(ValueError):
            start(self.plan, request=self.order)
        with self.assertRaises(ValueError):
            intake.prepare(self.plan, "0"*64)
        write_state(self.order, dict(self.job.order, count=4))
        with self.assertRaisesRegex(ValueError, "任务单"):
            intake.execute(self.plan, self.pin, self.order)
        for change in ({"source_run": "../bad"}, {"excluded": {"S": "review"}}, {"program_sha256": ""}):
            write_state(self.plan, {**self.cfg, **change})
            with self.assertRaises(ValueError):
                intake.prepare(self.plan, digest(self.plan))
        self.assertFalse(self.job.output.exists())

    def test_blocked_on_bad_file(self):
        write_state(self.source / "S/bundle.json", {})
        result = intake.execute(self.plan, self.pin, self.order)
        self.assertEqual((result["status"], result["errors"]), ("blocked", 1))
        with self.assertRaisesRegex(ValueError, "禁止交接"):
            list(intake.verified_materials(self.manifest, result["manifest_sha256"]))

    def test_quarantine_cross_sku_and_explicitly_exclude_review(self):
        source = self.source.parents[1] / "deployment.json"
        cfg = intake.read(source)
        report = intake.read(self.source_report)
        for sku in ("foreign", "unfinished"):
            cfg["scope"].append(dict(cfg["scope"][0], sku=sku))
        write_state(source, cfg)
        report["order"].update(count=3, scope_sha256=fingerprint(cfg["scope"]), deployment_sha256=digest(source))
        report["results"]["foreign"] = report["results"]["S"]
        report["results"]["unfinished"] = dict(state="review")
        (self.source / "foreign").mkdir()
        (self.source / "foreign/bundle.json").write_bytes((self.source / "S/bundle.json").read_bytes())
        write_state(self.source_report, report)
        self.cfg["report_sha256"] = digest(self.source_report)
        with self.assertRaisesRegex(ValueError, "排除清单"):
            self.register()
        self.cfg["excluded"] = {"unfinished": "review"}
        self.register()
        result = intake.execute(self.plan, self.pin, self.order)
        self.assertEqual(result["status"], "blocked")
        data = intake.read(self.manifest)
        self.assertEqual(data["accepted"].keys(), {"S"})
        self.assertIn("跨款", data["errors"]["foreign"])
        self.assertEqual(data["excluded"], self.cfg["excluded"])
        with self.assertRaisesRegex(ValueError, "禁止交接"):
            next(intake.verified_materials(self.manifest, result["manifest_sha256"]))

    def test_reject_off_scope_and_changed_source(self):
        for part, key, wrong in (("", "pipeline", "other"), ("identity", "sku", "X"),
                                 ("identity", "category_code", "T"), ("", "test_view", {"omit": ["E1"]}),
                                 ("", "result_sha256", "0"*64)):
            data = deepcopy(self.bundle)
            (data[part] if part else data)[key] = wrong
            with self.subTest(field=key), self.assertRaises(ValueError):
                validate_source(data, self.job.scope, self.job.rows["S"], self.job.results["S"])

    def test_reject_wrong_links_even_with_new_checksums(self):
        expected = dict(held="关联无效", reverse="正反向", anchors="双方证据", support="候选因素",
                        identity="行号", pending="被隔离", motive="整机理由支撑", standard="选择标准")
        for field, message in expected.items():
            b = deepcopy(self.bundle)
            g = b["groups"]
            links = g["links"]["value"]
            reasons = g["reasons"]["value"]
            if field == "held":
                links["held"]["R1/S1"] = ["待核"]
            elif field == "reverse":
                links["reverse"]["S1"].clear()
            elif field == "anchors":
                links["rows"]["R1"]["edges"]["S1"]["anchors"] = ["E7.3"]
            elif field == "support":
                reasons["drivers"]["R1"]["points"] = ["S2"]
            elif field == "identity":
                g["facts"]["value"]["origins"]["E7"]["raw_row_id"] = "foreign"
            elif field == "pending":
                b["pending"]["R1"] = "待核"
            elif field == "motive":
                reasons["whole"]["H1"]["standards"] = ["R2"]
                g["reasons"]["view"]["primary"]["H1"]["standards"] = ["R2"]
            else:
                links["rows"]["R1"]["standard"] = "另一个标准"
            b["result_sha256"] = fingerprint(g)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, message):
                check(b, intake.project(b, "test"), "test")

    def test_unverified_kept_and_supplement_does_not_become_support(self):
        b = self.bundle
        g = b["groups"]
        links = g["links"]["value"]
        g["demand"]["value"]["directions"]["R3"] = deepcopy(g["demand"]["value"]["directions"]["R1"])
        links["rows"]["R3"] = dict(links["rows"]["R1"], state="未核实", edges={}, supplemental={"S1": ["E7.2"]})
        links["held"]["R3/S2"] = ["待核"]
        g["links"]["unpaired"].append("R3")
        b["state"] = "partial"
        b["audit"]["conflicts"] = [["E7.2", "P.switch"]]
        g["reasons"]["view"]["complete"] = False
        b["result_sha256"] = fingerprint(g)
        doc = intake.project(b, "test")
        self.assertEqual(check(b, doc, "test")["unpaired"], 1)
        self.assertFalse(material(doc)[0]["criteria"]["R3"][-1])
        self.assertEqual(doc["provenance"]["state"], "partial")
        self.assertEqual(doc["provenance"]["source_conflicts"], [["E7.2", "P.switch"]])

    def test_openclaw_handoff_and_reack(self):
        def agent_or_worker(args, **kwargs):
            if "--await-intake-order" in args:
                intake.execute(self.plan, self.pin, self.plan.parent / "trial-order.json")
                return Mock(returncode=0)
            payload = json.loads(args[-1].split("\n")[-1])
            phase = "order" if "action" in payload else "ack"
            write_state(self.plan.parent / ("trial-" + phase + ".json"), payload)
            meta = dict(toolSummary=dict(calls=1, failures=0, tools=["write"]))
            return Mock(stdout=json.dumps(dict(status="ok", result=dict(meta=meta))))

        with patch("subprocess.run", side_effect=agent_or_worker) as calls:
            for _ in range(2):
                self.assertTrue(intake_openclaw.execute(self.plan, self.pin, self.plan, self.plan.parent))
        self.assertEqual(calls.call_count, 3)
        self.assertEqual(intake.read(self.plan.parent / "trial-ack.json")["manifest_sha256"], digest(self.manifest))
