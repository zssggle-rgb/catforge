import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODULES = Path(__file__).resolve().parents[1] / "category_graph"
sys.path.insert(0, str(MODULES))
from export_price_monitor import query
from graph_material import prepare, records, write_lines
from review_category_graph import examine, link, load, review


class CategoryGraphReviewTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.scope = dict(project_id="demo", category_code="REFRIGERATOR", period="2026-10")
        self.facts, self.prices, self.material = (self.root / n for n in ("facts", "prices", "material"))
        rows = [dict(**self.scope, sku=sku, brand="B", model=sku, source="claims", raw_row_id=i,
                     parameters=None, trades=[], slots=[
                        dict(slot=1, title=title, description=None, tag=None),
                        dict(slot=3, title="家庭", description=None, tag=None)])
                for i,(sku,title) in enumerate([("R1","分区冷藏与嵌入安装"),("R2","分区冷藏"),("R3","-")],1)]
        write_lines(self.facts, rows)
        write_lines(self.prices, [dict(source="t_goods_price_monitor", raw_row_id=n, day="2026-10-01",
                    model_code=sku, model=model, low_hand_price=0) for n,sku,model in
                    [(1,"R1","R1"),(2,"R2","other"),(3,"missing",None)]])
        self.snapshot = prepare(self.facts, self.prices, self.material)
        ref = dict(evidence_id="claims:1:slot1", field="title", quote="分区冷藏")
        self.item = dict(code="chill",name="分区冷藏",definition="独立冷藏分区",exclude="仅有搁架",
                         examples=[ref], rules=[dict(role="claim",field="title",all=["分区冷藏"])])
        self.c = dict(**self.scope,version="v1",dimension="sellpoint",items=[self.item])
        self.cp, self.cards, self.ap = (self.root / n for n in ("dict.json","cards","approval.json"))

    def review(self):
        self.cp.write_text(json.dumps(self.c))
        return review(self.cp,self.material,self.cards)

    def test_material_and_repeat(self):
        self.assertEqual(self.snapshot["source_slots"], {"claim":2,"positioning":3})
        self.assertEqual(self.snapshot["price_summary"]["t_goods_price_monitor"],{
            "rows":3,"matched_rows":1,"conflicting_rows":1,"unresolved_rows":1,"matched_skus":1})
        self.assertEqual(self.snapshot["price_summary"]["t_daily_checker_data"]["rows"],0)
        self.assertEqual(prepare(self.facts,self.prices,self.material),self.snapshot)
        self.assertEqual(next(records(self.material/"price_observations.jsonl"))["low_hand_price"],0)
        write_lines(self.prices,[dict(source="other",raw_row_id=1,day="2026-10-01",model_code="R1")])
        with self.assertRaises(ValueError):
            prepare(self.facts,self.prices,self.material)

    def test_approval_many_to_many_and_exception(self):
        second = {**self.item,"code":"fit","name":"嵌入安装","examples":[
            dict(evidence_id="claims:1:slot1",field="title",quote="嵌入安装")],"rules":[]}
        self.c["items"].append(second)
        m = self.review()
        approval = {k:m[k] for k in (*self.scope,"dimension","catalog_sha256","material_sha256")}
        self.ap.write_text(json.dumps(approval))
        with self.assertRaises(ValueError):
            link(self.cards,self.material,self.ap,self.root/"output")
        approval.update(decision="approved",confirmed_by="fixture",confirmation_ref="test-only")
        self.ap.write_text(json.dumps(approval))
        out = self.root/"output"
        linked = link(self.cards,self.material,self.ap,out)
        self.assertEqual(linked["sku_item_pairs"],3)
        self.assertEqual(load(out/"item_skus.json"),{"chill":["R1","R2"],"fit":["R1"]})
        self.assertEqual(load(out/"uncovered_skus.json"),["R3"])
        approval["catalog_sha256"]="old"
        self.ap.write_text(json.dumps(approval))
        with self.assertRaises(ValueError):
            link(self.cards,self.material,self.ap,out)

    def test_delegated_working_review(self):
        receipt = self.review()
        working = {k: receipt[k] for k in (*self.scope, "dimension", "catalog_sha256", "material_sha256")}
        working.update(decision="working_review", reviewed_by="category-analyst", review_ref="market-study-v1")
        self.ap.write_text(json.dumps(working))
        linked = link(self.cards, self.material, self.ap, self.root/"working")
        self.assertEqual(linked["review_status"], "working_candidate_links")
        self.assertEqual(linked["covered_skus"], 2)
        del working["review_ref"]
        self.ap.write_text(json.dumps(working))
        with self.assertRaises(ValueError):
            link(self.cards, self.material, self.ap, self.root/"invalid")

    def test_limit_scope_and_source_roles(self):
        for catalog in ({**self.c,"items":[self.item]*21},{**self.c,"category_code":"AC"},
                        {**self.c,"dimension":"audience"},{**self.c,"items":[self.item,self.item]},
                        {**self.c,"items":[{**self.item,"examples":[dict(
                            evidence_id="claims:1:slot1",field="title",quote="不存在")]}]}):
            with self.subTest(catalog=catalog), self.assertRaises(ValueError):
                examine(catalog,self.material)
        (self.material/"evidence.jsonl").write_text("{}")
        with self.assertRaises(ValueError):
            examine(self.c,self.material)

    def test_price_month_and_cli(self):
        self.assertIn("2027-01-01",query("2026-12","冰箱"))
        for period,category in (("2026-13","冰箱"),("2026-10","bad'")):
            with self.assertRaises(ValueError):
                query(period,category)
        self.cp.write_text(json.dumps(self.c))
        subprocess.run([sys.executable,MODULES/"review_category_graph.py","review","--catalog",self.cp,
                        "--material",self.material,"--out",self.cards],check=True,capture_output=True)


if __name__ == "__main__":
    unittest.main()
