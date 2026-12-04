import csv
import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

MODULES = Path(__file__).resolve().parents[1] / "category_graph"
sys.path.insert(0, str(MODULES))
from category_link_views import write_table
from competitor_graph import build as project_pairs
from graph_material import prepare, records, save_batch, sha, write_lines
from market_profiles import build, match, validate
from verify_graph_links import verify
from refrigerator_comparisons import build as compare_batch
from refrigerator_comparisons import channel_prices, compare, entry, installation_evidence, volume_evidence


class ResearchMarketTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.cfg = MODULES / "configs" / "refrigerator_market.json"
        self.config = json.loads(self.cfg.read_text())
        self.scope = dict(project_id="catforge", category_code="REFRIGERATOR",period="2026-10")

    def test_full_run_direction_and_targeting(self):
        root = self.root
        f, pr = root/"facts", root/"prices"
        title = "总容积520L大容量满足集中采购后一周食材囤货"
        facts = []
        for n in (1,2,3):
            sku = f"R{n}"
            position = "集中采购大量囤货的家庭" if n < 3 else "宿舍学生及租房族"
            facts.append(dict(**self.scope, sku=sku, brand=f"B{n}", model=sku, source="points", raw_row_id=n,
                              slots=[dict(slot=k,title=t,tag=t,description=t) for k,t in ((1,title),(3,position))],
                              parameters=dict(b15="520",door_diverse="十字4门"),
                              trades=[dict(channel="线上",amount=n+4000,quantity=1,raw_rows=1,raw_row_ids=[n])]))
        write_lines(f,facts)
        write_lines(pr,[])
        mat, sold, prof, pairs, graph = [root/x for x in ("material","sold","profiles","pairs","graph")]
        prepare(f,pr,mat)
        def make_sold(stage):
            write_table(stage/"通用项覆盖.tsv", ["编码","通用项","不同型号数"],
                        [["storage_capacity","大容量储藏",3]])
            write_table(stage/"通用项反查型号.tsv", ["SKU","编码","来源编号"],
                        ([f"R{n}","storage_capacity",f"points:{n}:slot1"] for n in (1,2,3)))
            write_table(stage/"逐条关联依据.tsv", ["SKU","来源编号","字段","引文","编码"],
                        ([f"R{n}",f"points:{n}:slot1","title",title,"storage_capacity"] for n in (1,2,3)))
            return dict(**self.scope,dimension="sellpoint",material_sha256=sha(mat/"manifest.json"))
        save_batch(sold,make_sold)
        receipt = build(mat,sold,self.cfg,prof)
        self.assertEqual(receipt,build(mat,sold,self.cfg,prof))
        self.assertEqual(receipt["dimensions"]["audience"]["covered_skus"],2)
        with (prof/"概念反查型号.tsv").open(encoding="utf-8-sig") as stream:
            market_only = {r["编码"]: r["去重型号数"] for r in csv.DictReader(stream, delimiter="\t")}
        self.assertTrue(all(int(n) > 0 for n in market_only.values()))
        self.assertNotIn("quiet", market_only)
        books = {p["sku"]:p for p in records(prof/"profiles.jsonl")}
        self.assertIn("storage_capacity",books["R1"]["audience_support"]["bulk"])
        self.assertFalse(books["R3"]["audience"])
        comparison = compare_batch(mat,prof,self.cfg,pairs)
        self.assertEqual(comparison["unique_passed"],2)
        self.assertEqual(comparison["memberships"],{"bulk":2})
        self.assertEqual(project_pairs(pairs,graph)["directed_pairs"],2)
        index = {r["sku"]:r for r in records(graph/"sku_competitors.jsonl")}
        self.assertEqual(index["R1"]["competitors"],["R2"])
        self.assertEqual(index["R2"]["competitor_of"],["R1"])
        self.assertNotIn("R3", index)
        audit = root/"audit"
        self.assertEqual(verify(mat,sold,prof,pairs,graph,audit,self.cfg)["checks"], "passed")
        # Inject an isolated node while keeping the file checksum valid.
        path = graph/"sku_competitors.jsonl"
        write_lines(path, [*index.values(),dict(sku="R3", competitors=[], competitor_of=[])])
        manifest = graph/"manifest.json"
        meta = json.loads(manifest.read_text())
        meta["files"][path.name] = sha(path)
        manifest.write_text(json.dumps(meta))
        with self.assertRaisesRegex(ValueError, "孤立节点"):
            verify(mat,sold,prof,pairs,graph,root/"bad-audit",self.cfg)

    def test_evidence_restrictions(self):
        def row(text):
            return dict(evidence_id="e",fields={"title":text})
        self.assertIsNone(match(row("不支持自动制冰"), {"terms":["自动制冰"]}))
        ice = next(i for i in self.config["dimensions"]["concern"] if i["code"] == "ice")
        self.assertIsNone(match(row("喜爱咖啡与冰饮"), ice))
        self.assertIsNotNone(match(row("有制冰需求"), ice))
        away = next(i for i in self.config["dimensions"]["scene"] if i["code"] == "away")
        self.assertIsNone(match(row("外出时保温更久"), away))
        self.assertIsNotNone(match(row("人不在家时的远程控制"), away))
        self.assertEqual(match(row("无法远程；更新后可远程"), {"terms":["远程"]})["term"],"远程")
        self.assertEqual(installation_evidence([row("60cm超薄机身；600mm纤薄机身")])["depth_mm"]["value"],"600")
        self.assertNotIn("width_mm",installation_evidence([row("70cm窄机身，另一版本79cm窄机身")]))
        fact = dict(parameters={"b15":"520"})
        self.assertIsNone(volume_evidence(fact,[row("冷冻室总容积520升")]))
        self.assertIsNone(volume_evidence(fact,[row("总容积520L，另一款总容积530L")]))
        self.assertEqual(volume_evidence(fact,[row("实测整机容量520升")])["litres"],520)

    def test_market_scope_and_invalid_config(self):
        self.config["research_cutoff"]="2026-11-01"
        with self.assertRaises(ValueError):
            validate(self.config,self.scope)
        self.config["research_cutoff"]="2026-10-31"
        self.config["dimensions"]["audience"][0]["source_ids"]=["missing"]
        with self.assertRaises(ValueError):
            validate(self.config,self.scope)

    def test_comparison_boundaries(self):
        def make(price, channel="线上"):
            return dict(volume={"litres":520}, door="法式四门", ice="内嵌式", dimensions={},fit_type="平嵌",
                        prices={channel:{"avg":Decimal(str(price))}})
        a,b=make(2000),make(2000.01)
        cfg=self.config["comparison"]
        self.assertEqual(compare(a,b,"volume",cfg)[0],"同场观察")
        self.assertEqual(compare(a,make(1999,"线下"),"volume",cfg)[0],"待核")
        self.assertEqual(compare(a,a,"built_in",cfg)[0],"待核")
        a["dimensions"]={"depth_mm":{"value":"600"}}
        self.assertEqual(compare(a,a,"built_in",cfg)[0],"通过")
        self.assertEqual(compare(a,dict(a,volume=None),"volume",cfg)[0],"待核")
        self.assertEqual(compare(a,dict(a,ice="外置式"),"ice",cfg)[0],"同场观察")
        source=dict(sku="R",trades=[dict(channel="A",amount=1,quantity=0,raw_row_ids=[])])
        self.assertFalse(channel_prices(source))
        source["trades"]=[dict(channel="A",amount=9,quantity=2,raw_row_ids=[1])]*2
        with self.assertRaises(ValueError):
            channel_prices(source)

    def test_membership_requires_joint_claim_and_params(self):
        b=next(x for x in self.config["battlefields"] if x["code"]=="ice")
        ref=dict(evidence_id="e",quote="冰饮自动制冰")
        p=dict(audience={"ice":[ref]},scene={"drink":[ref]},task={"ice":[ref]},concern={"ice":[ref]},
               audience_support={"ice":{"ice_making":[ref]}})
        self.assertIn("待核",entry(b,p,{"ice_maker":"无"},None,{})[0])
        p["task"]["ice"]=[dict(ref,evidence_id="other")]
        self.assertIn("同一原文",entry(b,p,{},None,{})[0])
