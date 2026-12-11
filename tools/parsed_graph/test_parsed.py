import csv
import json
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path
from unittest.mock import Mock, patch

import parsed
import queries
import batch_check
from analysis import facts as profile_facts
from graph import Facts
from publish import Projection, canonical, hash_of
from review import ReviewGraph, load_config
from test_review import sample


class ParsedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        config_dir = parsed.ROOT / "configs"
        fc = config_dir / "fact-graph/refrigerator.json"
        self.cfg, model = load_config(fc)
        fact_graph = ReviewGraph(self.cfg, model)
        data = sample(self.cfg)
        field = self.cfg["inputs"]["sku_attributes"]["parameter_fields"][0]
        data["sku_attributes"][0][field] = "否"
        data["sku_selling_points"][0].update(slot4_desc="保留两句，分别引用", slot9_title="另一项")
        fact_graph.build(data)
        self.field = field
        self.nodes = list(fact_graph.nodes.values())
        group = defaultdict(list)
        for n in self.nodes:
            group[n["kind"]].append(n["data"])
            if n["kind"] in ("positioning", "audience_text", "selling_point"):
                n["data"]["description"] = n["data"]["description"] or ""
        product = parsed.product_inputs(group)[0]["X01"]
        self.fact_manifest = dict(category=self.cfg["category"]["code"], batch_key=fact_graph.common["batch_key"])
        scope = dict(category_code=self.fact_manifest["category"], project_id=self.cfg["project_id"],
                     snapshot=self.fact_manifest["batch_key"], category_name="测试品类", version="r1")
        cat = dict(scope=scope, fact_config=str(fc), field_dictionary="dictionary")
        self.config = self.root / "profile"
        attributes = self.cfg["inputs"]["sku_attributes"]
        fields = attributes["parameter_fields"]
        profile = dict(project_id=scope["project_id"], category_code=scope["category_code"],
                       category_research_config=str(self.root / "cat"), skill_version="1.0.0", skill_sha256="abc",
                       parsed_graph=str(config_dir / "sku-profile/parsed-selling-points.json"),
                       parameter_source=attributes["table"], statement_source=self.cfg["inputs"]["sku_selling_points"]["table"],
                       output="profiles", research="report")
        dictionary = dict(project_id=scope["project_id"], category_code=scope["category_code"], source_table=attributes["table"],
                          version="1", basis="本期研究", missing_policy="缺值未知",
                          fields={k:dict(label=k, meaning="功能登记", boundary="效果另查", status="有据可释") for k in fields})
        report = dict(run_id="research1", scope=scope, knowledge=[], field_review=[dict(field=k, knowledge_ids=[]) for k in fields])
        for path, value in ((self.config, profile), (self.root/"cat", cat), (self.root/"report", report),
                            (self.root/"dictionary", dictionary)):
            path.write_text(canonical(value))
        self.folder = self.root / "profiles/X01"
        self.folder.mkdir(parents=True)
        self.run = dict(project_id=scope["project_id"], category_code=scope["category_code"], snapshot=scope["snapshot"],
                        field_dictionary=parsed.load_dictionary(self.root/"cat", report, self.cfg).stamp,
                        sku_order=["X01"], skill_version="1.0.0", skill_sha256="abc", research_sha256=hash_of(report),
                        source_tables=[profile["statement_source"], profile["parameter_source"]])
        self.save_run()
        self.binding = self.root / "bindings"
        self.binding.write_text(canonical(dict(publication="trial", skus=["X01"], edition="test", facts="facts", packages="packages")))
        self.result = dict(profile_facts(product, profile, "X01"), project_id=scope["project_id"], category_code=scope["category_code"],
                           sku="X01", model=product["model"], brand=product["brand"], fact_snapshot=scope["snapshot"],
                           skill_version="1.0.0", skill_sha256="abc", version="test", review_status="candidate",
                           industry_research_id="research1", industry_version="r1", industry_knowledge={},
                           产品定义画像={"产品分组":[]}, 购买决策因素画像={"购买问题":[]}, 候选价值驱动因素=[])
        self.result["items"] = [dict(id="S1", name="单项", statement="厂家表述", dimension="卖点", interpretation="厂家明示",
                                     prominence="主", knowledge=[], evidence=[dict(ref="E4", excerpt="保留两句"),
                                     dict(ref="E4", excerpt="分别引用"), dict(ref="E1", excerpt="产品定位"),
                                     dict(ref="E3", excerpt="目标人群")])]
        ref = "P." + field
        self.result["relations"] = [{"from":"S1", "relation":parsed.PARAM, "to":ref, "evidence":["E4", ref]}]
        self.save_result()
        mock = patch.object(parsed, "load_package", return_value=(self.cfg, self.fact_manifest, self.nodes, []))
        mock.start()
        self.addCleanup(mock.stop)

    def save_result(self):
        path = self.folder/"五维分析.json"
        path.write_text(canonical(self.result))
        import hashlib
        receipt = dict(sku="X01", skill_version="1.0.0", skill_sha256="abc", state="已校验", attempts=[dict(result="ok")],
                       original_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        (self.folder/"执行记录.json").write_text(canonical(receipt))

    def save_run(self):
        (self.folder.parent/"运行清单.json").write_text(canonical(self.run))

    def build(self):
        return parsed.execute("build", self.config, self.binding)

    def test_roundtrip_and_immutable_archive(self):
        m = self.build()
        self.assertEqual(m["coverage"], {parsed.HAS:1, parsed.FROM:3, parsed.PARAM:1})
        package = Path(m["package"])
        self.assertEqual(self.build(), m)
        details = parsed.read(package/"review.json")["skus"]["X01"]
        def rows(f):
            return [json.loads(line) for line in (package/f).read_text().splitlines()]
        refs = rows("fact-references.jsonl")
        edges = rows("edges.jsonl")
        original = next(e for e in edges if e["evidence"][0].get("slot")==4)
        self.assertEqual(len(original["evidence"]), 2)
        rel = next(e for e in edges if e["evidence"][0]["relation"]==parsed.PARAM)
        self.assertEqual(rel["evidence"][0]["raw"], "否")
        self.assertEqual(len(rel["evidence"][0]["references"]), 2)
        profile, rc, cat, opt = parsed.options(self.config,self.binding)
        cfg = parsed.projection_config(self.cfg,opt)
        p = Projection(cfg,m,rows("nodes.jsonl"),edges,refs)
        by_id = {n["id"]:n for n in self.nodes + rows("nodes.jsonl")}
        client = Mock()
        def page(method, slug, source_id):
            proof = p.proofs[slug]
            return dict(slug=slug, source_id=source_id, compiled_truth="# "+proof[1]+"\n\n"+canonical(by_id[proof[2]]))
        client.call.side_effect = page
        def links(brain, proj, slugs, direction):
            result = defaultdict(dict)
            for (a,b,_),v in p.links.items():
                start,end = (a,b) if direction=="out" else (b,a)
                if start in slugs:
                    result[start][end] = json.loads(v)
            return result
        real_target = Mock(name="target")
        real_target.name = cfg["publish"]["expected_target_name"]
        real_target.source = p.source
        with patch.object(queries.Target,"load",return_value=real_target), patch.object(queries,"Brain") as brain, \
             patch.object(queries,"connect_team",return_value=client), patch.object(queries,"neighbours",side_effect=links):
            brain.return_value.preflight.return_value={"action":"reuse"}
            current = "sources/"+cfg["project_id"]+"-"+m["graph"]+"-current"
            client.call.side_effect = lambda method,slug,source_id: (dict(compiled_truth="entry\n\n"+canonical({"batch":m["batch_key"]}))
                if slug==current else page(method,slug,source_id))
            opt["target"]="registered"
            answer=queries.inspect_sku(cfg,m,opt,p,package,"X01")
            self.assertTrue(answer["当前版本"])
            self.assertEqual(len(answer["原文与属性反查"]),4)
            self.assertEqual(answer["解析卖点"][0]["本款属性"][0]["原值"],"否")
        self.assertEqual(details["without_parameter"], [])
        self.result["relations"] = []
        self.save_result()
        with self.assertRaisesRegex(ValueError,"different contents"):
            self.build()
        self.assertEqual(parsed.execute("build",self.config,self.binding,package),m)
        (package/"edges.jsonl").write_text("")
        with self.assertRaisesRegex(ValueError,"Damaged package"):
            parsed.execute("build",self.config,self.binding,package)

    def test_bad_scope_and_evidence(self):
        self.result["items"][0]["evidence"][0]["excerpt"]="另一款"
        self.save_result()
        with self.assertRaisesRegex(ValueError,"X01.*原文"):
            self.build()
        self.result["items"][0]["evidence"][0]["excerpt"]="保留两句"
        self.result["relations"][0]["evidence"].append("E99")
        self.save_result()
        with self.assertRaisesRegex(ValueError,"X01.*依据"):
            self.build()
        self.run["snapshot"]="wrong"
        self.save_run()
        with self.assertRaisesRegex(ValueError,"快照"):
            self.build()
        self.run["snapshot"]=self.fact_manifest["batch_key"]
        self.run["field_dictionary"]["version"]="other"
        self.save_run()
        with self.assertRaisesRegex(ValueError,"字典"):
            self.build()

    def test_connect_saved_batch_without_dictionary_or_profile_views(self):
        del self.run["field_dictionary"]
        self.save_run()
        for name in ("dictionary", "report"):
            (self.root / name).unlink()
        profile = parsed.read(self.config)
        del profile["research"]
        profile["skill_version"] = "2.0.0"
        self.config.write_text(canonical(profile))
        for name in ("产品定义画像", "购买决策因素画像", "候选价值驱动因素"):
            del self.result[name]
        # These independent items cite the same original. Only S1 has a saved parameter edge.
        self.result["items"].append(dict(self.result["items"][0], id="S2", name="另一项"))
        self.save_result()
        file = self.folder / "五维分析.json"
        before = file.read_bytes()
        manifest = self.build()
        self.assertEqual(manifest["coverage"], {parsed.HAS: 2, parsed.FROM: 6, parsed.PARAM: 1})
        self.assertNotIn("field_dictionary", manifest)
        self.assertEqual(manifest["skill_version"], "1.0.0")
        package = Path(manifest["package"])
        record = parsed.read(package / "review.json")["skus"]["X01"]
        self.assertEqual(record["without_parameter"], ["S2"])
        edges = [json.loads(line) for line in (package / "edges.jsonl").read_text().splitlines()]
        edge = next(e for e in edges if e["evidence"][0]["relation"] == parsed.PARAM)
        self.assertEqual(edge["from"], record["items"]["S1"])
        self.assertEqual(edge["evidence"][0]["raw"], "否")
        self.assertNotIn("field_meaning", edge["evidence"][0])
        self.assertEqual(file.read_bytes(), before)

        file.write_bytes(before + b"\n")
        with self.assertRaisesRegex(ValueError, "摘要"):
            self.build()

    def test_explicit_selection_and_reverse_sql(self):
        facts = Facts(self.cfg,self.fact_manifest,self.nodes)
        with self.assertRaisesRegex(ValueError,"显式"):
            parsed.select_skus({"publication":"trial"},self.run,facts)
        with self.assertRaisesRegex(ValueError,"名单|清单"):
            parsed.select_skus({"publication":"trial","skus":["../other"]},self.run,facts)
        brain, p = Mock(), Mock()
        p.source,p.tag="default","sample-tag"
        brain.sql.return_value=canonical(["to","from",canonical({"kind":"relation"})])
        self.assertEqual(queries.neighbours(brain,p,["to"],"in")["to"]["from"]["kind"],"relation")
        self.assertIn("t.slug in ('to')",brain.sql.call_args.args[0])

    def test_native_batch_audit_against_saved_source(self):
        self.result["items"].append(dict(self.result["items"][0], id="S2", name="无参数关联"))
        self.save_result()
        m = self.build()
        path = Path(m["package"])
        _, _, cat, opt = parsed.options(self.config, self.binding)
        cfg = parsed.projection_config(self.cfg, opt)
        _, _, _, p, _ = parsed.read_archive(cat["scope"], opt, cfg, path)
        nodes = {n["id"]: n for n in self.nodes}
        nodes.update((n["id"], n) for n in map(json.loads, (path / "nodes.jsonl").read_text().splitlines()))
        brain, omit_backlink = Mock(), False

        def sql(query):
            if "compiled_truth" in query:
                return "\n".join(canonical([slug, "# " + title + "\n\n" + canonical(nodes[uid])])
                                 for slug, (_, title, uid, _) in p.proofs.items())
            backwards = "and t.slug in" in query
            links = []
            for (a, b, _), context in p.links.items():
                if backwards and omit_backlink and json.loads(context)["evidence"][0]["relation"] == parsed.FROM:
                    continue
                links.append(canonical([b, a, context] if backwards else [a, b, context]))
            return "\n".join(links)

        brain.sql.side_effect = sql
        out = self.root / "audit"
        def run():
            return batch_check.audit_release(brain, p, m, opt, path, out)

        summary = run()
        self.assertEqual((summary["一致"], summary["汇总"]["有参数的卖点"]), (1, 1))
        self.assertEqual([summary["汇总"][k] for k in ("反查所属SKU", "原文反查卖点", "参数反查卖点")], [2, 6, 1])
        self.assertTrue(any("and f.slug in" in call.args[0] for call in brain.sql.call_args_list))
        omit_backlink = True
        with self.assertRaisesRegex(ValueError, "1 款有差异"):
            run()
        omit_backlink = False
        # A consistent native package cannot mask a changed original quote or parameter relationship.
        actual = batch_check.compare_original
        for changed in ("quote", "parameter"):
            def different(result, sha, detail, fact):
                if changed == "quote":
                    result["items"][0]["evidence"][0]["excerpt"] = "错误引文"
                else:
                    result["relations"][0]["scope"] = "其他条件"
                return actual(result, sha, detail, fact)
            with self.subTest(changed=changed), patch.object(batch_check, "compare_original", side_effect=different):
                with self.assertRaisesRegex(ValueError, "1 款有差异"):
                    run()
                with (out / "逐款核对.csv").open(encoding="utf-8-sig") as stream:
                    report = next(csv.DictReader(stream))
                self.assertEqual((report["SKU"], report["结果"]), ("X01", "差异"))
                self.assertTrue(report["说明"])
        (self.folder / "五维分析.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "1 款有差异"):
            run()

    def test_publish_one_command_with_optional_timings(self):
        def deliver(action, cfg, manifest, projection, target, callback, *, timings):
            self.assertEqual((action, manifest["scope"]["category_code"]), ("publish", self.result["category_code"]))
            if timings is not None:
                timings["native_write"] = 1.25
            return {"status": "verified"}

        with patch.object(parsed, "deliver", side_effect=deliver):
            plain = parsed.execute("publish", self.config, self.binding)
            self.assertNotIn("timings_seconds", plain)
            with patch.object(parsed, "perf_counter", side_effect=[100, 102, 106]):
                measured = parsed.execute("publish", self.config, self.binding, show_timings=True)
            self.assertEqual(measured.pop("timings_seconds"),
                             {"prepare": 2, "native_write": 1.25, "publish_other": 2.75, "total": 6})
            self.assertEqual(plain, measured)
        with self.assertRaisesRegex(ValueError, "publish"):
            parsed.execute("build", self.config, self.binding, show_timings=True)

    def test_audit_requires_current_published_package(self):
        out = self.root / "audit"
        with self.assertRaisesRegex(ValueError, "图包"):
            parsed.execute("audit", self.config, self.binding, report_dir=out)
        package = Path(self.build()["package"])
        def verify(action, cfg, manifest, p, target, callback):
            self.assertEqual(action, "verify")
            return callback(Mock(), Mock(), p)
        with patch.object(parsed, "deliver", side_effect=verify), \
             patch.object(parsed, "activate", return_value={"is_current": False}):
            with self.assertRaisesRegex(ValueError, "当前发布版本"):
                parsed.execute("audit", self.config, self.binding, package, report_dir=out)
        self.assertFalse(out.exists())
