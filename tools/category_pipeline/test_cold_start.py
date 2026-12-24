import json
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from claim_catalogue import REVIEW_FILES, accepted, adjudicate, approve, consolidate_overflow, evidenced_terms
from claim_source import freeze
from approved_links import reviewed_assignments, workbook_brand_pairs
from prepare_plan import coarse_runtime, prepare
from run import digest, fingerprint, Pipeline, write_state


class ColdStartTests(unittest.TestCase):
    def test_catalogue_overflow_retries_and_keeps_the_evidence_of_each_merge(self):
        draft = [dict(name=s, definition="缩短程序时间", boundary="同类衣物", phrases=[s])
                 for s in ("快速洗涤", "短时快洗", "加速洗程")]
        merge = dict(ids=["1", "2"], name="缩短洗涤时间", definition="更快洗完衣物", boundary="可比负载")
        invalid = dict(groups=[merge], pending=[dict(id="2", reason="待核")])
        valid = dict(groups=[merge], pending=[dict(id="3", reason="只有单款特殊用法")])
        replies = iter([invalid, valid])
        final = consolidate_overflow(draft, 2, lambda *_: next(replies))
        self.assertEqual(final[0]["phrases"], ["快速洗涤", "短时快洗"])
        self.assertEqual(len(final), 1)
        with self.assertRaisesRegex(ValueError, "遗漏、重复或额外编号"):
            consolidate_overflow(draft, 2, lambda *_: invalid)

    def test_quote_adjudication_requires_disjoint_and_complete_decisions(self):
        group = dict(name="售后换新",definition="约定条件下换新",boundary="包修单列")
        quotes = ["支持以换代修","电机包修十年"]
        self.assertEqual(adjudicate(quotes,group,lambda *_:{"direct":["1"],"pending":["2"]}),{quotes[0]})
        for incomplete in ({"direct":["1","1"]},{"direct":["1"],"pending":["1"]},{}):
            self.assertEqual(adjudicate(quotes,group,lambda *_:incomplete),set())

    def test_publish_reuses_reviewed_subset_and_rejects_changed_original(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            review = work / "claim-catalogue-review"
            review.mkdir()
            slot = dict(SKU="a",条目="E1",原表证据="source:7:1",品牌="A",型号="model",原文标题="快速洗",原文说明="十五分钟")
            other = dict(slot,SKU="b",原表证据="source:8:1")
            link = lambda r:dict(SKU=r["SKU"],原表证据=r["原表证据"],原文编号="E1",编码="B1",字段="原文标题",证据原句="快速洗",判据="节省时间")
            files = {}
            for name, data in [("逐栏核对.csv",[slot,other]),("原文关联.csv",[link(slot),link(other)])]:
                with (review/name).open("w",newline="") as f:
                    writer = csv.DictWriter(f,list(data[0]))
                    writer.writeheader()
                    writer.writerows(data)
                files[name] = digest(review/name)
            scope = dict(project_id="p",category_code="W",snapshot="s")
            write_state(review/"核对.json",dict(scope,files=files))
            seed = dict(scope,review_sha256=digest(review/"核对.json"))
            members, edits = reviewed_assignments(seed,work/"seed",[slot])
            self.assertEqual(members,{"B1":{"a/E1"}})
            self.assertEqual([e["quote"] for e in edits],["快速洗"])
            with self.assertRaisesRegex(ValueError,"原文发生变化"):
                reviewed_assignments(seed,work/"seed",[dict(slot,原文标题="改变")])
            products = {"a":dict(model="model",sub_brand="A",brand="Group")}
            scope_rows = dict(anchors=["a"],candidates=[],source_rows={"home":{"a":dict(model="model",brand="A")}})
            pairs = workbook_brand_pairs(scope_rows, products)
            self.assertEqual(pairs,{"a":("A","Group")})
            self.assertEqual(reviewed_assignments(seed,work/"seed",[dict(slot,品牌="Group")],pairs),(members,edits))
            with self.assertRaisesRegex(ValueError,"品牌"):
                reviewed_assignments(seed,work/"seed",[dict(slot,品牌="another")],pairs)
            with self.assertRaisesRegex(ValueError,"原文发生变化"):
                reviewed_assignments(seed,work/"seed",[dict(slot,品牌="Group",原文标题="新版措辞")],pairs)
            self.assertEqual(workbook_brand_pairs(scope_rows,{"a": dict(products["a"],sub_brand="another")}),{})

    def test_confirmation_binds_every_reviewed_file_and_source(self):
        with TemporaryDirectory() as folder:
            work = Path(folder)
            review = work / "claim-catalogue-review"
            review.mkdir()
            files = {}
            for name in REVIEW_FILES - {"核对.json"}:
                (review/name).write_text("checked")
                files[name] = digest(review/name)
            scope = dict(project_id="catforge",category_code="WASHER",snapshot="original")
            write_state(review/"核对.json",dict(scope,files=files))
            candidate, receipt, seed = (work/name for name in ("candidate","decision","seed"))
            hierarchy = work/"claim-hierarchy.json"
            write_state(hierarchy,dict(scope,scope_snapshot="s",primary=["benefit"]))
            write_state(candidate,dict(scope,scope_snapshot="s",categories=["benefit"],level="primary",hierarchy_sha256=digest(hierarchy),review_status="candidate",review_sha256=digest(review/"核对.json")))
            with self.assertRaises(ValueError):
                approve(candidate,"previous-version",receipt)
            approve(candidate,digest(candidate),receipt)
            accepted(candidate,receipt,seed)
            self.assertEqual(json.loads(seed.read_bytes())["review_status"],"approved")
            fine = work/"fine.json"
            write_state(fine,dict(scope,level="detail",review_status="candidate",review_sha256=digest(review/"核对.json")))
            with self.assertRaisesRegex(ValueError,"一级"):
                approve(fine,digest(fine),work/"unapproved")
            (review/"原文关联.csv").write_text("changed after approval")
            with self.assertRaisesRegex(ValueError,"依据"):
                accepted(candidate,receipt,seed)

    def test_review_plan_waits_without_write_or_graph_target(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            repo = Path(__file__).resolve().parents[2]
            example = repo/"configs/category-pipeline/washer-review-deployment.example.json"
            settings = json.loads(example.read_bytes())
            settings.update(workspace=str(root),category_options=str(example.with_name("washer-research.json")),
                            fact_config=str(repo/"configs/fact-graph/washer.json"))
            deployment = root/"settings.json"
            write_state(deployment,settings)
            path = prepare(deployment,review_only=True)
            plan = json.loads(path.read_bytes())
            self.assertEqual(json.loads((root/"claim-source-config.json").read_bytes())["required_parameters"],["prod_class","conpacity"])
            self.assertEqual([s["name"] for s in plan["stages"]],["claim-source","claim-details","claim-catalogue","claim-approval"])
            self.assertEqual(plan["stages"][-1]["approval_receipt"],"claim-approval.json")
            plan["stages"] = [dict(name="gate",argv=["false"],approval_receipt="consent",outputs=["seed"])]
            write_state(path,plan)
            self.assertEqual(Pipeline(path).run()["stages"]["gate"]["status"],"awaiting_confirmation")
            self.assertFalse((root/"seed").exists())

    def test_venv_interpreter_preserves_symlink(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/"venv").symlink_to("/usr/bin/python3")
            self.assertEqual(coarse_runtime(root/"deploy",{"python":"venv"})["python"],str(root/"venv"))

    def test_new_category_builds_facts_and_profiles_before_catalogue_confirmation(self):
        repo = Path(__file__).resolve().parents[2]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            target = root/"brain.json"
            write_state(target,dict(name="test",expected_brain_id="test-id"))
            settings = json.loads((repo/"configs/category-pipeline/refrigerator-deployment.example.json").read_bytes())
            settings.pop("claim_seed")
            settings.update(workspace=str(root),target=str(target),category_options=str(repo/"configs/category-pipeline/washer-research.json"),
                            fact_config=str(repo/"configs/fact-graph/washer.json"))
            deployment = root/"settings.json"
            write_state(deployment,settings)
            plan = Pipeline(prepare(deployment))
            names = [s["name"] for s in plan.stages]
            steps = ["scope","fact-graph","research","industry-graph","profiles","parsed-graph","claim-source",
                     "claim-approval","common-claims","semantic","audiences","scenes","tasks","criteria","battle","competitors"]
            self.assertEqual([s for s in names if s in steps], steps)
            self.assertNotIn("claim-approval",plan.stages[0].get("depends_on",[]))
            self.assertIn("claim-approval",next(s for s in plan.stages if s["name"]=="common-claims")["depends_on"])
            self.assertEqual(json.loads((root/"claim-source-config.json").read_bytes())["inventory"],str(root/"inventory.json"))

    def test_from_facts_preserves_original_evidence_and_rejects_mismatched_scope(self):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            scope=dict(anchors=["A"],candidates=[],category="洗衣机",gaps={},workbook_sha256="book")
            write_state(root/"scope",scope)
            statement=dict(kind="selling_point",slot=4,role="主推",row_id=9,title="快洗",description=None)
            write_state(root/"inventory",dict(snapshot="f",products={"A":dict(brand="B",model="M",statements=[statement])}))
            opts=dict(scope=str(root/"scope"),inventory=str(root/"inventory"),fact_config="unused")
            facts=dict(project_id="p",category=dict(code="W",name="洗衣机"),inputs=dict(sku_selling_points=dict(table="public.raw")))
            with patch("claim_source.load_config",return_value=(facts,{})), patch("claim_source.source_rows",side_effect=AssertionError):
                freeze(opts,root/"out")
                slot=json.loads((root/"out").read_bytes())["products"]["A"]["source_slots"]["E4"]
                self.assertEqual((slot["evidence_id"],slot["title"],slot["description"]),("raw:9:4","快洗",""))
                write_state(root/"scope",dict(scope,candidates=["B"]))
                with self.assertRaisesRegex(ValueError,"名单"):
                    freeze(opts,root/"out")

    def test_proposed_phrases_must_occur_literally_in_source(self):
        item = dict(name="快速洗净", definition="少量衣物快速洗净",boundary="区别于高速脱水",phrases=["快洗","虚构利益"])
        found = evidenced_terms([item],{"10分钟快洗"})
        self.assertEqual(found[0]["pattern"],"快洗")
        with self.assertRaises(ValueError):
            evidenced_terms([item,item],{"快洗"})

    def test_freeze_selects_latest_identity_matched_slot_from_excel(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            book = root/"workbook"
            book.write_bytes(b"test input")
            options = dict(workbook=str(book),fact_config="unused",home_sheet="H",pool_sheet="P")
            product = lambda brand, model: dict(brand=brand,model=model,rows=[2])
            rosters = dict(H={"A":product("own","a")},P={"B":product("other","b"),"C":product("own","c")})
            sp = dict(table="public.claims",model_field="model",brand_field="brand",row_id="id",
                      period_filter={"field":"period"},slot_columns={"title":"t{slot}","description":"d{slot}"},
                      slot_groups=[dict(output_kind="selling_point",slots=[1],role="main")])
            cfg = dict(project_id="p",category=dict(name="洗衣机",code="WASHER"),inputs=dict(sku_selling_points=sp))
            data = {"A":[dict(brand=b,model="a",id=i,period=p,t1=t,d1=None) for b,i,p,t in
                         [("own",1,"2025-01","速洗"),("own",2,"2026-10","-"),("another",3,"2026-11","强洗")]],"B":[]}
            with patch("claim_source.load_config",return_value=(cfg,{})), patch("claim_source.read_rosters",return_value=rosters), patch("claim_source.source_rows",return_value=data):
                dest = root/"frozen"
                freeze(options,dest)
            frozen=json.loads(dest.read_bytes())
            self.assertEqual(frozen["snapshot"],fingerprint({k:v for k,v in frozen.items() if k!="snapshot"}))
            self.assertEqual(frozen["external_count"],1)
            self.assertEqual(set(frozen["gaps"]),{"B"})
            self.assertEqual(frozen["products"]["A"]["source_slots"]["E1"]["evidence_id"],"claims:1:1")
