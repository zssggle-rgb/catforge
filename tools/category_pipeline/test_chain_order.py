"""Negative and positive controls for origin joining and the pilot/full boundary."""
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import chain_inputs
import chain_order
from run import digest, write_state


class OrderTest(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cfg = dict.fromkeys(chain_order.PINS, "p")
        self.cfg.update(program_sha256="v1", skus=["a", "b", "c"])
        self.population = set(self.cfg["skus"])

    def pin(self, name, obj):
        path = self.root / name
        write_state(path, obj)
        return dict(path=str(path), sha256=digest(path))

    def approval(self):
        order = dict(action=chain_order.ACTION, count=2, stage="pilot", run_id="sample",
                     pipeline=chain_order.signature(self.cfg))
        files = {k: self.pin(k + ".json", dict(plan={"fixture": True}))["sha256"] for k in chain_order.STAGES}
        report = self.pin("manifest.json", dict(order=order, status="candidate", files=files,
                          counts=dict(chain=dict(verified_trials=2)), brands=["A", "B"], skus=["a", "b"]))
        ack = self.pin("ack.json", chain_order.receipt(order, report["sha256"]))
        return dict(decision="pass", reviewer="independent", checks=dict.fromkeys(chain_order.STAGES, True),
                    manifest=report["path"], sha256=report["sha256"], ack=ack["path"], ack_sha256=ack["sha256"])

    def test_population_gate(self):
        self.assertIsNone(chain_order.approved(dict(self.cfg, skus=["b", "a"]), self.population))
        for selection in ([], ["a", "a"], ["e"], self.cfg["skus"]):
            with self.assertRaises(ValueError):
                chain_order.approved(dict(self.cfg, skus=selection), self.population)
        proof = self.approval()
        proof["checks"]["peers"] = False
        with self.assertRaises(ValueError):
            chain_order.approved(dict(self.cfg, pilot=self.pin("bad.json", proof)), self.population)

    def test_approval_binds_inputs_code_and_all_results(self):
        self.cfg["pilot"] = self.pin("pass.json", self.approval())
        self.assertTrue(chain_order.approved(self.cfg, self.population)["fixture"])
        for key in (*chain_order.PINS, "program_sha256"):
            with self.assertRaises(ValueError):
                chain_order.approved({**self.cfg, key: "v2"}, self.population)
        self.pin("fields.json", {})
        with self.assertRaises(ValueError):
            chain_order.approved(self.cfg, self.population)

    def test_market_only_and_identity(self):
        rows = [dict(model_code=s, brand_name=s, model_name=s) for s in "abc"]
        weekly = [dict(data=dict(model_code=s)) for s in "abc"]
        files = {}
        for name, items in (("roster", rows), ("weekly", weekly)):
            path = self.root / (name + ".jsonl")
            path.write_text("".join(json.dumps(r) + "\n" for r in items))
            files[path.name] = digest(path)
        scope = dict(category_code="X", project_id="y")
        cert = self.pin("verified.json", dict(**scope, status="verified", weeks=["26W01"], files=files,
                                              publication=dict(metrics=".")))
        cfg = dict(metrics=cert["path"], metrics_sha256=cert["sha256"], skus=["a"],
                   config=dict(market=dict(periods=["26W01"])))
        identities = {s: dict(brand=s, model=s) for s in "ab"}
        roster, observations = chain_inputs.metrics(cfg, scope, identities)
        self.assertEqual((list(roster), len(observations)), (["a"], 1))
        cfg["skus"].append("b")
        roster, observations = chain_inputs.metrics(cfg, scope, identities)
        self.assertEqual((list(roster), len(observations)), (["a", "b", "c"], 3))
        identities["a"]["brand"] = "b"
        with self.assertRaises(ValueError):
            chain_inputs.metrics(cfg, scope, identities)

    def test_parameters_are_pinned_to_snapshot(self):
        path = self.root / "nodes.jsonl"
        row = dict(kind="parameter", data=dict(model_code="x", field="z", raw=False))
        path.write_text(json.dumps(row))
        pin = self.pin("facts.json", dict(batch_key="v", output_sha256=dict(nodes=digest(path))))
        cfg = dict(facts=pin["path"], facts_sha256=pin["sha256"])
        self.assertEqual(chain_inputs.parameters(cfg, dict(fact_snapshot="v"), ["x"]), {"x": {"z": False}})
        with self.assertRaises(ValueError):
            chain_inputs.parameters(cfg, dict(fact_snapshot="other"), ["x"])
        path.write_text("")
        with self.assertRaises(ValueError):
            chain_inputs.parameters(cfg, dict(fact_snapshot="v"), ["x"])

    def test_market_only_registration_is_scoped_and_never_fills_profile_gaps(self):
        nodes = self.root / "nodes.jsonl"
        nodes.write_text("")
        pin = self.pin("facts.json", dict(batch_key="v", output_sha256=dict(nodes=digest(nodes))))
        scope = dict(project_id="p", category_code="c", fact_snapshot="v")
        roster = {s: dict(model_name=s, brand_name="sub") for s in "abcde"}
        row = dict(brand_name="parent", sub_brand_name="sub", kind="k", size=3, noise=10)
        path = self.root / "attributes.jsonl"
        path.write_text("".join(json.dumps(dict(row, model_code=s, model_name=m,
                                  size=n)) + "\n" for s, m, n in
                                  [("a", "a", 1), ("b", "b", 3), ("c", "x", 3), ("d", "d", 1), ("d", "d", 2)]))
        cert = self.pin("verified.json", dict(**scope, status="verified", weeks=["26W01"],
                                              files={path.name: digest(path)}, publication=dict(metrics=".")))
        policy = dict(spec_fields=["kind"], capacity_field="size", periods=["26W01"])
        cfg = dict(facts=pin["path"], facts_sha256=pin["sha256"], metrics=cert["path"],
                   metrics_sha256=cert["sha256"], skus=["a"], config=dict(market=policy))
        self.assertEqual(chain_inputs.parameters(cfg, scope, roster),
                         dict(a={}, b=dict(kind="k", size=3), c={}, d={}, e={}))
        path.write_text("")
        with self.assertRaises(ValueError):
            chain_inputs.parameters(cfg, scope, roster)

    def test_market_exception_requires_recorded_marker_on_same_product(self):
        from market_policy import target
        path = self.root / "nodes.jsonl"
        path.write_text(json.dumps(dict(kind="parameter", data=dict(model_code="x", field="mode", raw="A"))))
        pin = self.pin("facts.json", dict(batch_key="v", output_sha256=dict(nodes=digest(path))))
        rules = dict(spec_fields=["form"], base_markets=[])
        override = dict(when={"form": "-", "mode": "A"}, market="special", compare_actual=True)
        cfg = dict(facts=pin["path"], facts_sha256=pin["sha256"], config=dict(market=dict(overrides=[override])))
        scope = dict(fact_snapshot="v")
        identity = dict(scope, sku="x")
        marker = dict(state="unknown", row="x", field="form", raw="-")
        facts = dict(identity=identity, unknown={"P.form": marker, "P.extra": dict(marker, field="extra")})
        doc = dict(identity=identity, groups=dict(facts=dict(value=facts)))

        def inputs():
            return chain_inputs.parameters(cfg, scope, ["x", "y"], [doc])

        self.assertEqual(inputs(), {"x": {"mode": "A", "form": "-"}, "y": {}})
        self.assertEqual(target("x", inputs()["x"], rules, [override]), "special")
        self.assertIsNone(target("x", inputs()["x"], rules, []))
        self.assertNotIn("form", chain_inputs.parameters(cfg, scope, ["x"])["x"])
        marker["raw"] = None
        self.assertIsNone(target("x", inputs()["x"], rules, [override]))
        for change in (dict(row="y"), dict(field="mode"), dict(state="known")):
            facts["unknown"]["P.form"] = dict(marker, **change)
            with self.assertRaises(ValueError):
                inputs()
        facts["unknown"] = {"P.mode": dict(marker, field="mode")}
        with self.assertRaises(ValueError):
            inputs()

    def test_registration_cannot_overwrite_another_order(self):
        with chain_order.need_order.isolated(self.root):
            chain_order._register(self.root, {"id": 1})
            chain_order._register(self.root, {"id": 1})
            with self.assertRaises(ValueError):
                chain_order._register(self.root, {"id": 2})

    def test_no_registration_no_generation(self):
        out = self.root / "chain" / "test"
        with patch.object(chain_order, "prepare", return_value=({}, dict(run_id="test"), None, out)), \
                patch.object(chain_order, "submit", return_value=self.root / "wrong.json"), \
                patch.object(chain_order, "collect") as collect:
            self.pin("wrong.json", dict(run_id="unexpected"))
            with self.assertRaises(ValueError):
                chain_order.execute(self.root / "plan.json", "sha", None, None)
            collect.assert_not_called()
