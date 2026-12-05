import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import industry
from publish import canonical, hash_of
from review import load_config


class KnowledgeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = self.root / "category.json"
        self.config.write_text(
            json.dumps(
                dict(
                    scope=dict(
                        project_id="project", category_code="OTHER", category_name="测试品类", version="v1"
                    ),
                    fact_config="configs/fact-graph/air-conditioner.json",
                    industry_graph="common.json",
                )
            )
        )
        common = industry.ROOT / "configs/category-research/industry-graph.json"
        (self.root / "common.json").write_bytes(common.read_bytes())
        self.bindings = self.root / "bindings.json"
        self.bindings.write_text(
            json.dumps(
                dict(
                    research="report",
                    interpretation="review",
                    facts="facts",
                    sku_index="index",
                    packages="packages",
                    target="registered-target",
                )
            )
        )
        self.cfg = load_config(industry.ROOT / "configs/fact-graph/air-conditioner.json")[0]
        self.cfg["project_id"] = "project"
        self.nodes = []

        def node(kind, key, **data):
            self.nodes.append(
                dict(kind=kind, id=kind + "-" + hash_of(key), key=key, title=kind + str(key), data=data)
            )

        node("batch", ["snapshot"])
        node("category", ["OTHER"], category_name="测试品类")
        index = []
        for i, brand in enumerate(("甲", "乙"), 1):
            sku = str(i)
            node("brand", [brand], brand_name=brand)
            node("sku", [sku], model_code=sku, model_name=brand, registered_brand={"brand_name": brand})
            node("parameter", [sku, "feature"], model_code=sku, field="feature", raw="否")
            node(
                "selling_point",
                [sku, i, 4],
                model_code=sku,
                row_id=i,
                slot=4,
                title="原话",
                description=brand + "的部件",
            )
            index.append(
                canonical(
                    dict(
                        sku=sku,
                        model=brand,
                        claims=[dict(row_id=i, slot=4, title="原话", description=brand + "的部件")],
                    )
                )
            )
        (self.root / "index").write_text("\n".join(index))
        self.scope = dict(
            project_id="project", category_code="OTHER", category_name="测试品类", version="v1", snapshot="snap"
        )
        self.report = {
            k: []
            for k in (
                "knowledge",
                "market_segments",
                "observations",
                "brand_assessments",
                "brand_classifications",
                "decisions",
                "sku_examples",
                "competitive_references",
                "sample_comparisons",
                "field_review",
                "sample_checks",
                "open_questions",
            )
        }
        self.report.update(
            schema_version=2,
            scope=self.scope,
            review_status="candidate",
            run_id="run",
            sources=[
                dict(id="a", location="https://example.test", title="资料"),
                dict(id="b", location="fact-pack:snap", title="原表"),
            ],
        )
        record = dict(
            category_code="OTHER",
            confidence="有出处",
            review_status="candidate",
            kind="研究",
            use="比较",
            result="按用途解释",
            evidence_refs=[dict(source_id=s, locator="第1页") for s in ("a", "b")],
        )
        models = [
            dict(
                sku=str(i),
                model=b,
                brand=b,
                row_id=i,
                slot=4,
                quote=b + "的部件",
                feature_specs=["部件"],
                attributes={"feature": "否"},
                match_status="本批已匹配",
            )
            for i, b in enumerate(("甲", "乙"), 1)
        ]
        self.report["knowledge"] = [
            dict(
                record,
                id="term1",
                section="knowledge",
                title="词",
                brands=["甲"],
                benchmark=dict(axis="功能", basis="比较原话", samples=models),
            )
        ]
        self.report["competitive_references"] = [
            dict(
                record,
                id="pair",
                title="两款",
                section="competitive_references",
                compared_by="测评作者",
                purchase_question="怎样选",
                models=models,
            )
        ]
        self.report["field_review"] = [dict(id="f1", field="feature", knowledge_ids=["term1"])]
        self.report["sample_checks"] = [dict(id="audit")]
        band = dict(
            id="group",
            edges=[10],
            source_id="a",
            filters={},
            period="W1",
            sku_count=2,
            amounts_cny=["20", "80"],
            shares_pct=["20", "80"],
            total_cny="100",
        )
        self.report["sample_comparisons"] = [
            dict(
                record,
                id="p",
                title="两档",
                section="sample_comparisons",
                sample=band,
                external_basis="行业全年",
                external_shares_pct=[30, 70],
                scope_difference="不同范围",
            )
        ]
        st = dict(key="main", origin="external", sources=["a"])
        self.mapping = dict(
            run_id="run",
            records=dict(
                term1=dict(statements=[st], technologies=["部件甲", "部件乙"], concepts=[["indicator", "指标"]]),
                pair=dict(statements=[st], external_statement="main"),
                p={},
            ),
            mentions=[dict(term="term1", sku="1", row_id=1, slot=4, excerpt="甲的部件")],
        )
        self.save_inputs()
        self.facts = dict(batch_key="snap", category="OTHER")
        p = patch.object(industry, "load_package", return_value=(self.cfg, self.facts, self.nodes, []))
        p.start()
        self.addCleanup(p.stop)

    def save_inputs(self):
        self.mapping["research_sha256"] = hash_of(self.report)
        for name, value in (("report", self.report), ("review", self.mapping)):
            (self.root / name).write_text(canonical(value))

    def test_build_replay_scope_ownership_and_conflicts(self):
        opt, cfg, manifest, p, package = industry.prepare(self.config, self.bindings)
        self.assertEqual(cfg["publish"]["graph_code"], "other-industry-knowledge")
        self.assertEqual(opt["target"], self.root / "registered-target")
        self.assertEqual(manifest["nodes"]["assertion"], 6)
        self.assertGreater(len(p.required), 4)
        self.assertFalse(p.required & p.pages.keys())
        self.assertEqual(
            industry.execute("build", self.config, self.bindings)["batch_key"], manifest["batch_key"]
        )
        self.assertEqual(
            industry.execute("build", self.config, self.bindings, package)["nodes"], manifest["nodes"]
        )
        with patch.object(industry, "deliver", return_value={"status": "verified"}) as deliver:
            result = industry.execute("verify", self.config, self.bindings, package)
            self.assertEqual(deliver.call_args.args[4], self.root / "registered-target")
            self.assertEqual(result["fact_references_verified"], len(p.required))
        with self.assertRaisesRegex(ValueError, "Referenced fact page missing"):
            brain = Mock()
            brain.sql.return_value = ""
            p.missing(brain)
        self.mapping["records"]["term1"]["technologies"][0] = "新解释"
        self.save_inputs()
        with self.assertRaisesRegex(ValueError, "different contents"):
            industry.prepare(self.config, self.bindings)
        (package / "edges.jsonl").write_text("")
        with self.assertRaisesRegex(ValueError, "Damaged"):
            industry.replay_package(self.config, self.bindings, package)

    def test_reject_wrong_evidence_scope_and_incomplete_index(self):
        self.mapping["records"]["pair"]["statements"][0]["sources"] = ["b"]
        self.save_inputs()
        with self.assertRaisesRegex(ValueError, "attribution"):
            industry.prepare(self.config, self.bindings)
        self.mapping["records"]["pair"]["statements"][0]["sources"] = ["a"]
        self.report["knowledge"][0]["benchmark"]["samples"][0]["quote"] = "错"
        self.save_inputs()
        with self.assertRaisesRegex(ValueError, "quotation"):
            industry.prepare(self.config, self.bindings)
        self.report["knowledge"][0]["benchmark"]["samples"][0]["quote"] = "甲的部件"
        self.report["sample_comparisons"][0]["sample"]["shares_pct"][0] = "99"
        self.save_inputs()
        with self.assertRaisesRegex(ValueError, "share"):
            industry.prepare(self.config, self.bindings)
        (self.root / "index").write_text("")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            industry.prepare(self.config, self.bindings)

    def test_current_only_changes_after_readback_and_predecessor(self):
        _, cfg, m, p, _ = industry.prepare(self.config, self.bindings)
        brain, client = Mock(), Mock()
        brain.sql.return_value = ""
        data = {}

        def call(method, **kwargs):
            if method == "put_page":
                data["body"] = kwargs["content"].split("---\n\n", 1)[1]
            else:
                return {"source_id": "default", "slug": kwargs["slug"], "compiled_truth": data["body"]}

        client.call.side_effect = call
        self.assertTrue(industry.activate(brain, client, p, cfg, m)["current_changed"])
        brain.sql.return_value = canonical([m["graph"], data["body"], None])
        self.assertFalse(industry.activate(brain, client, p, cfg, m)["current_changed"])
        newer = dict(m, version="next", batch_key="new", previous="incorrect")
        with self.assertRaisesRegex(ValueError, "Current version changed"):
            industry.activate(brain, client, p, cfg, newer)
        self.assertFalse(industry.activate(brain, client, p, cfg, newer, False)["is_current"])
        newer["previous"] = m["batch_key"]
        self.assertTrue(industry.activate(brain, client, p, cfg, newer)["is_current"])

    def test_paths_and_replay_inputs(self):
        self.bindings.write_text('{"unknown":1}')
        with self.assertRaisesRegex(ValueError, "Unrecognized"):
            industry.paths(self.config, self.bindings)
        with patch.dict("os.environ", {}, clear=True), self.assertRaisesRegex(ValueError, "Unresolved"):
            industry.paths(self.config, None)

    def test_new_category_review_template_requires_semantic_review(self):
        draft = industry.execute("review-template", self.config, self.bindings)
        self.assertEqual(draft["research_sha256"], hash_of(self.report))
        self.assertEqual(set(draft["records"]), {"term1", "pair", "p"})
        (self.root / "review").write_text(canonical(draft))
        with self.assertRaisesRegex(ValueError, "needs interpretation"):
            industry.prepare(self.config, self.bindings)

    def test_changes_tracks_skus_and_keeps_previous_edition_readable(self):
        _, _, first, _, old = industry.prepare(self.config, self.bindings)
        self.mapping.update(edition="v2", previous=first["batch_key"])
        self.mapping["records"]["term1"]["technologies"][0] = "修订解释"
        self.save_inputs()
        *_, new = industry.prepare(self.config, self.bindings)
        diff = industry.changes(self.config, self.bindings, new, old)
        self.assertTrue(diff["added"] and diff["removed"])
        self.assertEqual(diff["research_records"], ["term1"])
        self.assertEqual(diff["directly_referenced_skus"], ["1", "2"])
        self.assertEqual(industry.changes(self.config, self.bindings, old, old)["modified"], [])
