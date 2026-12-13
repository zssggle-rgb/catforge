import csv
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import competitor_graph as cg
from ranking import FILES, inputs, select


class RankingTests(unittest.TestCase):
    def setUp(self):
        self.summary = dict(anchors=1, statuses={"认定": 4}, brand="甲", excluded_brand_group=["甲"])
        self.overview = [dict(本品SKU="A", 本品型号="A型", 认定="4")]
        self.rows = [dict(本品SKU="A", 本品型号="A型", 候选SKU=peer, 候选品牌="乙", 候选型号=peer+"型",
                          结论="认定", 名次=str(rank), 综合分=score, 认定或未认定原因="同一个购买问题",
                          本品直接依据="A 的卖点", 候选直接依据=peer+" 的卖点", 价格比较="跳过")
                     for peer, rank, score in (("B", 1, "92"), ("D", 2, "71"), ("C", 2, "71"), ("E", 4, "71"))]

    def test_pool_release_requires_exact_business_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            scope = dict(category_code="TEST", project_id="p")
            summary = dict(self.summary, **scope, coverage_rechecks={})
            decisions = root / "购买理由复核.json"
            decisions.write_text(json.dumps({"rank/A/0": {k:dict(status="pass") for k in "BCDE"}}))
            report = root / "发布前复核.json"
            reviewed = dict(status="passed", source_hashes={}, business_sha256=cg.hashlib.sha256(decisions.read_bytes()).hexdigest())
            report.write_text(json.dumps(reviewed))
            opt = dict(review=root, brand="甲", approved_review_sha256=cg.hash_of({}), top_n=10)
            with patch.object(cg, "inputs", return_value=(summary, self.overview, self.rows, {})):
                cg.source_rows(dict(scope=scope), opt)
                for change in (dict(status="pending_business_review"), dict(offer_unit_pending=["A"]),
                               dict(measurement_pending=["A"]), dict(business_sha256="wrong")):
                    report.write_text(json.dumps(dict(reviewed, **change)))
                    with self.assertRaises(ValueError):
                        cg.source_rows(dict(scope=scope), opt)

    def test_cutoff_keeps_entire_rank_and_does_not_infer_tie_from_rounded_score(self):
        rows = select(self.summary, self.overview, self.rows, 2)["A"]
        self.assertEqual([(i["detail"]["候选SKU"], i["rank"], i["tied"]) for i in rows],
                         [("B", 1, 1), ("C", 2, 2), ("D", 2, 2)])
        self.assertEqual(len(select(self.summary, self.overview, self.rows, 10)["A"]), 4)
        with self.assertRaisesRegex(ValueError, "发布门槛"):
            select(dict(self.summary, statuses={}), [dict(self.overview[0], 认定="0")], [], 10)

    def test_minimum_is_checked_again_on_distinct_accepted_peers_before_cutoff(self):
        for metadata in ({"minimum_competitors": 2}, {"minimum_competitors": 5},
                         {"below_minimum": {"A": 2}}, {"uncovered": ["A"]}):
            with self.subTest(metadata=metadata), self.assertRaises(ValueError):
                select(dict(self.summary, **metadata), self.overview, self.rows, 10)
        summary = dict(self.summary, minimum_competitors=3, statuses={"认定":2}, below_minimum={})
        with self.assertRaisesRegex(ValueError, "实际仅 2"):
            select(summary, [dict(self.overview[0], 认定="2")], self.rows[:2], 10)

    def test_invalid_ranking_rejected(self):
        for bad in (dict(候选SKU="A"), dict(候选SKU="B"), dict(结论="待核"), dict(候选品牌="甲"),
                    dict(名次="5"), dict(综合分="NaN"), dict(综合分="99"), dict(候选直接依据="")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                select(self.summary, self.overview, [self.rows[0], dict(self.rows[1], **bad), *self.rows[2:]], 10)
        for n in (0, -1, True, "10"):
            with self.subTest(n=n), self.assertRaises(ValueError):
                select(self.summary, self.overview, self.rows, n)
        with self.assertRaises(ValueError):
            select(self.summary, self.overview, self.rows[:-1], 10)

    def test_archive_graph_and_directional_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source_dir = folder / "ranking"
            source_dir.mkdir()
            fc_path = cg.ROOT / "configs/fact-graph/refrigerator.json"
            fc = cg.load_config(fc_path)[0]
            scope = dict(project_id=fc["project_id"], category_code=fc["category"]["code"], category_name="冰箱")
            summary = dict(self.summary, **{k: scope[k] for k in ("project_id", "category_code")},
                           period="W1", version="v1", snapshot="fact1", input_hashes={"fact_nodes":"nodes"},
                           review_status="算法认定")
            (source_dir / FILES[0]).write_text(json.dumps(summary))
            for name, rows in zip(FILES[1:], (self.overview, self.rows)):
                with (source_dir/name).open("w", encoding="utf-8-sig", newline="") as f:
                    writer = csv.DictWriter(f, list(rows[0]))
                    writer.writeheader()
                    writer.writerows(rows)
            category = folder / "category.json"
            category.write_text(cg.canonical(dict(scope=scope, fact_config=str(fc_path))))
            profile = folder / "profile.json"
            profile.write_text(cg.canonical(dict(scope, category_research_config=str(category),
                competitor_graph=str(cg.ROOT / "configs/sku-profile/competitor-graph.json"))))
            binding = folder / "binding.json"
            local = dict(brand="甲", edition="v1", top_n=2, review="ranking", facts="facts", packages="packages",
                         target="test", approved_review_sha256=cg.hash_of(inputs(source_dir)[3]))
            binding.write_text(cg.canonical(local))
            nodes = []
            def node(kind, code, **data):
                nodes.append(dict(id=kind+"-"+cg.hash_of([code]), kind=kind, key=[code], title=code, data=data))
            node("category", "冰箱")
            for code in "ABCDE":
                node("sku", code, model_code=code, model_name=code+"型",
                     registered_brand=dict(brand_name="甲" if code == "A" else "乙"))
            fm = dict(batch_key="fact1", output_sha256={"nodes":"nodes"})
            with patch.object(cg, "load_package", return_value=(fc, fm, nodes, [])):
                built = cg.execute("build", profile, binding)
                self.assertEqual(cg.execute("build", profile, binding), built)
                node("sku", "F", model_code="F", model_name="F型", registered_brand=dict(brand_name="甲"))
                with self.assertRaisesRegex(ValueError, "完整品牌名单"):
                    cg.execute("build", profile, binding)
                excel_scope = folder / "scope.json"
                excel_scope.write_text(json.dumps({"anchors": ["A"], "candidates": list("BCDEF")}))
                scoped = dict(summary, input_hashes={**summary["input_hashes"],
                                                    "excel_scope": cg.hashlib.sha256(excel_scope.read_bytes()).hexdigest()})
                (source_dir / FILES[0]).write_text(json.dumps(scoped))
                binding.write_text(cg.canonical(dict(local, edition="excel", excel_scope="scope.json",
                    approved_review_sha256=cg.hash_of(inputs(source_dir)[3]))))
                self.assertEqual(cg.execute("build", profile, binding)["counts"]["anchors"], 1)
                excel_scope.write_text('{}')
                with self.assertRaisesRegex(ValueError, "Excel 名单版本不符"):
                    cg.execute("build", profile, binding)
                (source_dir / FILES[0]).write_text(json.dumps(summary))
                binding.write_text(cg.canonical(local))
            self.assertEqual(built["counts"]["pairs"], 3)
            category, opt = cg.options(profile, binding, "competitor_graph")
            cfg = cg.projection_config(fc, opt)
            package = Path(built["package"])
            _, _, _, graph, _ = cg.read_archive(scope, opt, cfg, package)
            audit = cg.read(package/"review.json")
            def adjacent(brain, projection, slugs, direction):
                result = {}
                for (a,b,_), context in projection.links.items():
                    key, peer = (a,b) if direction == "out" else (b,a)
                    if key in slugs:
                        result.setdefault(key,{})[peer] = json.loads(context)
                return result
            def deliver(action, cfg, manifest, projection, path, callback):
                return callback(Mock(), Mock(), projection)
            with patch.object(cg, "adjacent", side_effect=adjacent), patch.object(cg,"deliver",side_effect=deliver), \
                 patch.object(cg,"activate",return_value={"is_current":True}):
                self.assertEqual(cg.execute("verify",profile,binding,package)["directions"], {"out":3,"in":3})
                self.assertEqual(cg.read_peers(None,graph,audit,["C"],"in")[0]["detail"]["本品SKU"],"A")
                self.assertEqual(cg.read_peers(None,graph,audit,["C"],"out"),[])
                target = SimpleNamespace(expected_brain_id="test-id", name=cfg["publish"]["expected_target_name"], source=graph.source)
                with patch.object(cg.Target, "load", return_value=target), patch.object(cg, "Brain") as brain, \
                     patch.object(cg, "connect_team"):
                    brain.return_value.preflight.return_value = {"action": "reuse"}
                    direct = cg.execute("query", profile, binding, package, "A")
                    reverse = cg.execute("query", profile, binding, package, "C", True)
                    self.assertEqual(direct["results"][1], reverse["results"][0])
                expected = cg.source_rows(category,opt)[2]
                expected["A"].pop()
                with self.assertRaises(ValueError):
                    cg.reconcile(None,graph,audit,expected)
            for key, value in (("brand","乙"), ("approved_review_sha256","wrong")):
                binding.write_text(cg.canonical(dict(local, **{key:value})))
                with self.assertRaises(ValueError):
                    cg.execute("build",profile,binding)
