import hashlib
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from .bindings import read_receipt, tool_refs
from .sources import configuration, identities, read_extract
from .test_sources import example, save_input
from .weekly import observations


def capture(cfg, data, ledger):
    scope = dict(project_id=cfg.project, category_code=cfg.category, instance="sample", source_id="sample",
                 snapshot="sample-v1", fact_manifest_hash="a" * 64)
    properties = {k: {"type": "string"} for k in ("units", "revenue", "change_units", "average_cny")}
    channels = {"type": "object", "patternProperties": {r"\S": {"type": "array", "items": {"$ref": "#/$defs/Point"}}}}
    profile = {"properties": {"retail": {"properties": {"channels": channels}}}}
    schema = {"properties": {"own": profile}, "$defs": {"Point": {"properties": properties}}}
    name = "analyze_key_product_performance"
    spec = {"name": name, "inputSchema": {"properties": {"own": {}, "channel": {}}, "required": ["own"]},
            "outputSchema": schema}
    row = next(r for r in ledger if r["sku"] == "A" and r["week"] == "26W02")
    point = dict(week="26W02", units=14, revenue=42000, average_cny="3000.00", change_units=4,
                 evidence_ids=[row["evidence_id"]])
    own = dict(identity=dict(sku="A", model="example-A", brand="example"),
               retail=dict(sku="A", channels={"平台电商": [point]}))
    report = dict(version="sample-v1", status="partial", source="sample", scope=deepcopy(scope), own=own)
    return dict(scope=scope, version="sample-v1", input_sha256=data.digest, revision="demo", source="sample",
                tools=[spec], results={name: report})


class BindingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "input"
        self.cfg = configuration("REFRIGERATOR")
        save_input(self.path, example(self.cfg))
        self.data = read_extract(self.path, self.cfg)
        self.roster = identities(self.data)
        self.ledger = observations(self.cfg, self.data, self.roster)[1]
        self.capture = capture(self.cfg, self.data, self.ledger)

    def refs(self, receipt):
        return tool_refs(self.cfg, self.data, self.roster, self.ledger, receipt)

    def test_growth_requires_comparable_prior_and_version(self):
        schema = self.capture["tools"][0]["outputSchema"]
        schema["$defs"]["Point"]["properties"]["growth_rate"] = {"type": "string"}
        report = next(iter(self.capture["results"].values()))
        point = report["own"]["retail"]["channels"]["平台电商"][0]
        prior = next(r for r in self.ledger if r["sku"] == "A" and r["week"] == "26W01")
        point.update(growth_rate="40.00", previous_evidence_ids=[prior["evidence_id"]])
        report["weekly_edition"] = dict(input_sha256=self.data.digest, weeks=self.data.weeks)
        output = self.refs(self.capture)[1]["outputs"]["unit_change"]
        self.assertEqual(output["missing_components"], [])
        self.assertEqual(output["growth_rate"]["status"], "sample_checked")
        point["growth_rate"] = "0.40"
        with self.assertRaisesRegex(ValueError, "value mismatch"):
            self.refs(self.capture)
        point["growth_rate"] = "40.00"
        point["previous_evidence_ids"] = []
        with self.assertRaisesRegex(ValueError, "Previous evidence"):
            self.refs(self.capture)
        point.update(growth_rate=None, previous_evidence_ids=[prior["evidence_id"]], change_units="14")
        prior["units"] = "0"
        self.assertEqual(self.refs(self.capture)[1]["outputs"]["unit_change"]["growth_rate"]["status"], "declared")
        point["growth_rate"] = "0.00"
        with self.assertRaises(ValueError):
            self.refs(self.capture)
        report["weekly_edition"]["weeks"] = ["26W01"]
        with self.assertRaisesRegex(ValueError, "weekly edition"):
            self.refs(self.capture)

    def test_pinned_sha(self):
        self.path.write_text(json.dumps(self.capture))
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        self.assertEqual(read_receipt(self.path, digest), self.capture)
        self.assertIsNone(read_receipt(None, None))
        for params in ((None, digest), (self.path, None), (self.path, "invalid")):
            with self.assertRaises(ValueError):
                read_receipt(*params)

    def test_states_and_checked_scope(self):
        self.assertTrue(all(r["status"] == "not_observed" for r in self.refs(None)))
        _, single, pair = self.refs(self.capture)
        self.assertEqual(pair["status"], "not_observed")
        self.assertEqual(single["outputs"]["asp"]["status"], "sample_checked")
        self.assertEqual(single["outputs"]["unit_change"]["missing_components"], ["growth_rate"])
        self.assertEqual(single["required_inputs"], ["own"])
        self.capture["results"] = {}
        self.assertEqual(self.refs(self.capture)[1]["outputs"]["asp"]["status"], "declared")

    def test_missing_schema_or_null_does_not_hide_other_measures(self):
        del self.capture["tools"][0]["outputSchema"]["$defs"]["Point"]["properties"]["average_cny"]
        report = next(iter(self.capture["results"].values()))
        report["own"]["retail"]["channels"]["平台电商"][0]["revenue"] = None
        outputs = self.refs(self.capture)[1]["outputs"]
        self.assertEqual(outputs["asp"]["status"], "missing_field")
        self.assertEqual(outputs["units"]["status"], "sample_checked")
        self.assertEqual(outputs["revenue"]["status"], "declared")
        report["status"] = "unavailable"
        self.assertEqual(self.refs(self.capture)[1]["outputs"]["units"]["status"], "declared")

    def test_wrong_value_evidence_role_or_release(self):
        for field in ("units", "change_units", "evidence_ids", "model", "brand", "sku", "snapshot", "version",
                      "source", "input_sha256", "required"):
            receipt = deepcopy(self.capture)
            report = next(iter(receipt["results"].values()))
            if field in ("units", "change_units", "evidence_ids"):
                report["own"]["retail"]["channels"]["平台电商"][0][field] = 55
            elif field in ("sku", "model", "brand"):
                report["own"]["identity"][field] = "X"
            elif field == "snapshot":
                report["scope"][field] = "stale"
            elif field == "version":
                report[field] = "stale"
            elif field == "required":
                receipt["tools"][0]["inputSchema"]["required"].append("extra")
            else:
                receipt[field] = "published"
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.refs(receipt)
