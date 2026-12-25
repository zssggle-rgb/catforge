"""Synthetic controls. No real SKU, live graph or model is needed."""

import json
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from analysis import digest, packed
from evidence_check import inspect_candidate, repair
from sku_evidence import _await_order, generate, main
from source_material import load_material


def hashed(value):
    return digest(packed(value).encode())


class SourceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run_dir = Path(temp.name)
        (self.run_dir / "facts").mkdir()
        sp = dict(table="t.claims", sku_field="code", model_field="model", brand_field="brand",
                  category_filter=dict(field="type", values=["fixture"]), row_id="id",
                  period_filter=dict(field="period"), source_time_fields=["when"],
                  slot_groups=[dict(slots=[7, 21], output_kind="selling_point", role="other")],
                  slot_columns=dict(title="h{slot}", description="d{slot}", tag="t{slot}"))
        dim = dict(table="t.attributes", sku_field="code", model_field="model",
                   brand_columns=dict(brand_name="brand"), source_time_field="when",
                   parameter_fields=["value", "switch", "missing"])
        cfg = dict(project_id="project", category=dict(code="fixture"), graph_model="model.json",
                   inputs=dict(sku_selling_points=sp, sku_attributes=dim), periods=dict(manufacturer="P"),
                   sku_scope={}, fact_rules=dict(unknown_values=[None, "", "-"]))
        model = dict(nodes=dict(sku={}, parameter={}, selling_point={}), edges={
            k: {"from": "sku", "to": k} for k in ("parameter", "selling_point")})
        self.put("base.json", cfg)
        self.put("model.json", model)
        self.put("fact-config.json", dict(extends="base.json"))
        terms = dict(project_id="project", category_code="fixture", version="1", source_table="t.attributes",
                     fields=dict(value=dict(status="已确认", unit="u"), switch=dict(status="待核", unit="invalid")))
        self.put("field-dictionary.json", terms)
        self.args = type("Args", (), dict(run=self.run_dir, sku="S", category="fixture", brand="B",
                                         model="M", dictionary=hashed(terms), source="default", brain="test"))()
        self.manifest = dict(category="fixture", batch_key="sample", config_sha256=hashed([cfg, model]))
        common = dict(code="S", model="M", brand="B", when="T")
        self.rows = [
            dict(input="sku_selling_points", table="t.claims",
                 row=dict(common, type="fixture", period="P", id=2, h7="甲", d7="甲，乙；甲", t7="tag",
                          h21=None, d21="", t21="-")),
            dict(input="sku_attributes", table="t.attributes", row=dict(common, value=0, switch="否", missing=None))]
        self.nodes, self.edges = [], []

        def node(kind, tail, evidence, **values):
            key = ["project", "fixture"] + tail
            uid = kind + "-" + hashed(key)
            self.nodes.append(dict(id=uid, key=key, kind=kind, data=dict(model_code="S", **values), evidence=evidence))
            if kind != "sku":
                self.edges.append({"from": self.nodes[0]["id"], "to": uid, "kind": kind, "evidence": [evidence]})

        node("sku", ["S"], dict(row_ids=[2], table="t.claims"), model_name="M", registered_brand={"brand_name":"B"})
        node("selling_point", ["t.claims", 2, 7], dict(source_table="t.claims", row_id=2, slot=7),
             title="甲", description="甲，乙；甲", tag="tag", source_table="t.claims", source_brand="B",
             source_category="fixture", row_id=2, slot=7, source_time="T", period="P", role="other")
        for key, value in (("value", 0), ("switch", "否")):
            node("parameter", ["S", key], dict(table="t.attributes", model_code="S", source_time="T"),
                 field=key, raw=value)
        item = dict(kind="selling_point", role="other", row_id=2, slot=7, title="甲", description="甲，乙；甲")
        self.product = dict(model="M", brand="B", statements=[item], parameters=dict(value=0, switch="否"))
        self.put("inventory.json", dict(snapshot="sample", products={"S": self.product}))
        self.seal()

    def put(self, file, obj):
        (self.run_dir / file).write_text(packed(obj))

    def seal(self):
        def lines(file, rows):
            raw = "".join(packed(r) + "\n" for r in rows).encode()
            (self.run_dir / file).write_bytes(raw)
            return digest(raw)

        self.manifest.update(source_sha256=lines("core.jsonl", self.rows),
                             output_sha256=dict(nodes=lines("facts/nodes.jsonl", self.nodes),
                                                edges=lines("facts/edges.jsonl", self.edges)))
        self.put("facts/manifest.json", self.manifest)
        self.args.manifest = hashed(self.manifest)
        self.put("facts-verify.json", dict(status="verified", brain_id="test", source="default",
                                           manifest_sha256=self.args.manifest))

    def test_missing_negative_and_repeated_quotes(self):
        src = load_material(self.args)
        generated = generate(src)
        result = inspect_candidate(src, generated)
        self.assertEqual(result["status"], "verified")
        self.assertEqual(set(result["unknown"]), {"P.missing", "E21"})
        self.assertEqual(result["explicit_negative"], ["P.switch"])
        self.assertEqual(result["definition_pending"], ["P.switch"])
        self.assertEqual(generated["origins"]["P.value"]["unit"], "u")
        self.assertIsNone(generated["origins"]["P.switch"]["unit"])
        self.assertEqual(generated["origins"]["E7"]["anchors"],
                         [["title", 0, 1, "甲"], ["description", 0, 1, "甲"], ["description", 2, 3, "乙"],
                          ["description", 4, 5, "甲"]])

    def test_label_only_is_traceable_but_cannot_supply_evidence(self):
        src = load_material(self.args)
        node = src.nodes["E7"]
        for title, body in (("", ""), (" - ", None), ("", "甲"), ("甲", "")):
            with self.subTest(title=title, body=body):
                src.statements.update(h7=title, d7=body)
                node["data"].update(title=title, description=body)
                src.product["statements"][0].update(title=title, description=body)
                result = generate(src)
                self.assertEqual(inspect_candidate(src, result)["status"], "verified")
                if "甲" in (title, body):
                    self.assertNotIn("E7", result["unknown"])
                    self.assertTrue(result["origins"]["E7"]["anchors"])
                    continue
                self.assertNotIn("E7", result["source_slots"])
                self.assertNotIn("E7", result["origins"])
                gap = result["unknown"]["E7"]
                self.assertEqual((gap["node"], gap["row"], gap["raw"]["tag"]), (node["id"], 2, "tag"))
                bad = deepcopy(result)
                bad["source_slots"]["E7"] = dict(src.product["statements"][0])
                self.assertEqual(repair(src, bad), result)
        src.statements.update(h7="", d7="")
        with self.assertRaisesRegex(ValueError, "冲突"):
            inspect_candidate(src, result)

    def test_bad_inventory_does_not_poison_checker(self):
        src = load_material(self.args)
        baseline = generate(src)
        src.product["parameters"].pop("value")
        src.product["statements"][0]["description"] = "甲"
        damaged = generate(src)
        original = deepcopy(damaged)
        report = inspect_candidate(src, damaged)
        self.assertEqual({c["ref"] for c in report["changes"]}, {"E7", "P.value"})
        fixed = repair(src, damaged)
        self.assertEqual(fixed, baseline)
        self.assertEqual(damaged, original)
        self.assertEqual(repair(src, fixed), fixed)

    def test_spurious_record_wrong_link_and_false_instead_of_zero(self):
        src = load_material(self.args)
        expected = generate(src)
        bad = deepcopy(expected)
        bad["parameters"]["P.value"]["raw"] = False
        bad["parameters"]["P.extra"] = dict(raw="x")
        bad["origins"]["E7"]["node"] = "wrong"
        self.assertEqual(len(inspect_candidate(src, bad)["changes"]), 3)
        self.assertEqual(packed(repair(src, bad)), packed(expected))

    def test_conflicting_source_cannot_repair(self):
        src = load_material(self.args)
        draft = generate(src)
        src.attributes["value"] = 8
        with self.assertRaisesRegex(ValueError, "冲突"):
            repair(src, draft)
        with patch("evidence_check.inspect_candidate", return_value=dict(changes=[1])):
            src.attributes["value"] = 0
            with self.assertRaisesRegex(ValueError, "撤回"):
                repair(src, draft)

    def test_registered_sub_brand_is_row_scoped(self):
        cfg = json.loads((self.run_dir / "base.json").read_text())
        cfg["inputs"]["sku_attributes"]["brand_columns"]["sub_brand_name"] = "label"
        self.put("base.json", cfg)
        self.manifest["config_sha256"] = hashed([cfg, json.loads((self.run_dir / "model.json").read_text())])
        self.rows[1]["row"].update(brand="GROUP", label="b")
        self.nodes[0]["data"]["registered_brand"] = dict(brand_name="GROUP", sub_brand_name="b")
        self.put("inventory.json", dict(snapshot="sample", products={"S": dict(self.product, brand="GROUP",
                                                                              sub_brand="b")}))
        self.seal()
        self.assertEqual(load_material(self.args).identity["brand"], "B")
        with patch.object(self.args, "brand", "GROUP"), self.assertRaises(ValueError):
            load_material(self.args)
        self.rows[1]["row"]["model"] = "M-PRO"
        self.seal()
        with self.assertRaisesRegex(ValueError, "完整型号"):
            load_material(self.args)

    def test_identity_and_input_integrity(self):
        for name in ("sku", "model", "category", "brand", "dictionary", "brain", "source", "manifest"):
            with self.subTest(name=name), patch.object(self.args, name, "other"), self.assertRaises(ValueError):
                load_material(self.args)
        src = load_material(self.args)
        draft = generate(src)
        draft["identity"]["version"] = "older"
        with self.assertRaises(ValueError):
            repair(src, draft)
        (self.run_dir / "core.jsonl").write_text("")
        with self.assertRaisesRegex(ValueError, "摘要"):
            load_material(self.args)

    def test_same_row_repeat_or_other_version(self):
        self.rows.reverse()
        self.rows.append(deepcopy(self.rows[0]))
        self.seal()
        src = load_material(self.args)
        self.assertEqual(src.duplicates["sku_attributes"], 1)
        same = generate(src)
        src.product["statements"] *= 2
        self.assertEqual(generate(src), same)
        self.rows[-1]["row"]["model"] = "M2"
        self.seal()
        with self.assertRaisesRegex(ValueError, "多个版本"):
            load_material(self.args)

    def test_cross_sku_link_blocked(self):
        self.edges[0]["from"] = "sku-wrong"
        self.seal()
        with self.assertRaisesRegex(ValueError, "错款"):
            load_material(self.args)

    def test_openclaw_request_is_one_scoped_trigger(self):
        a = self.args
        a.request, a.output, a.action = self.run_dir / "order", self.run_dir / "run.json", "generate"
        with self.assertRaises(TimeoutError):
            _await_order(a, 0)
        order = dict(action="generate_sku_evidence", run_id="run", sku="S", model="M", brand="B",
                     category_code=a.category, brain=a.brain, source=a.source, manifest=a.manifest,
                     dictionary=a.dictionary, program_sha256="pinned")
        with patch("sku_evidence.digest", return_value="pinned"):
            self.put("order", order)
            self.assertEqual(_await_order(a)["run_id"], "run")
            for delta in (dict(sku="other"), dict(program_sha256="old"), dict(argv=["untrusted"])):
                self.put("order", dict(order, **delta))
                with self.assertRaises(ValueError):
                    _await_order(a)
        a.action = "repair"
        with self.assertRaises(ValueError):
            _await_order(a)

    def test_cli_never_overwrites_and_refuses_stale_patch(self):
        def invoke(action, outfile, *extra):
            argv = ["test", action, str(self.run_dir), "--output", str(outfile), *extra]
            for name in ("sku", "model", "category", "brand", "manifest", "source", "brain", "dictionary"):
                argv.extend(["--" + name, getattr(self.args, name)])
            with patch.object(sys, "argv", argv), patch("builtins.print"):
                main()

        candidate = self.run_dir / "candidate.json"
        report = self.run_dir / "report.json"
        invoke("generate", candidate)
        with self.assertRaises(FileExistsError):
            invoke("generate", candidate)
        flags = ["--input", str(candidate), "--expected-sha256"]
        with self.assertRaisesRegex(ValueError, "旧版"):
            invoke("repair", report, *flags, "stale")
        self.assertFalse(report.exists())
        invoke("verify", report, *flags, digest(candidate.read_bytes()))
        self.assertEqual(json.loads(report.read_text())["status"], "verified")
