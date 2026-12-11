import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from battlefields import battlefield_catalogue, digest, run, validate
from markets import band_name, compatible, cutpoints, positive
from propositions import analyse
from audiences import evidence, hash_of


RULE = dict(version="test", spec_fields=["door", "litres"], capacity_field="rated", broad_values=["大容量"],
    period="W1", channels=["线上"], median_min=3, quartile_min=5, round_steps=[[0, 10]], price_gap=.25,
    boundary_gap=.05, capacity_gap=.15, research_segments=["R"],
    themes=[dict(code="KEEP", name="买菜后保持新鲜", outcome="减缓蔬菜失水", criteria=["FRESH"],
                 question_pattern="保鲜", focus_pattern="蔬菜", point_pattern="保湿", exclude_example="只报容积")],
    alternative_forms={"双门":"十字门"})


def encoded(value):
    return json.dumps(value, ensure_ascii=False).encode()


def sku_doc(s, brand):
    standard = dict(关注点="C1", 选择标准="对比十字门蔬菜失水率", 直接回应=["S1"], 比较前提=["S2"])
    question = dict(编号="Q1", 本款角色="核心选购因素", 因素名称="食材保鲜", 购买问题="如何给蔬菜保鲜", 选择标准=[standard])
    return dict(sku=s, brand=brand, model="冰箱-"+s, project_id="P", category_code="REF", skill_sha256="abc",
        fact_snapshot="snap", source_slots={"slot":dict(title="保湿抽屉", description="", evidence_id="E"+s)},
        items=[dict(id="S1", name="保湿抽屉", evidence=[dict(ref="slot", excerpt="保湿抽屉")])],
        产品定义画像=dict(产品分组=[dict(编号="M1", 角色="本款价值主张", 顾客利益="蔬菜保湿少失水", 卖点明细=["S1"])]),
        购买决策因素画像=dict(购买问题=[question]))


class MarketsTest(unittest.TestCase):
    def test_prices_and_caps(self):
        for value in ("", "-", 0, "-10", "NaN"):
            self.assertIsNone(positive(value))
        self.assertEqual(cutpoints([[100,120,130,140,160]], RULE), [120,130,140])
        self.assertEqual(cutpoints([[100,120,140],[]], RULE), [120])
        self.assertEqual(cutpoints([[100,150]], RULE), [])
        self.assertEqual(band_name([], 0), "按实价比较")
        self.assertEqual(band_name([100,150], 1), "100至低于150")
        self.assertEqual(band_name([100], 1), "100及以上")
        a=(100,100,"A")
        self.assertEqual(compatible(a,(125,115,"B"),[],RULE,True), "同带")
        self.assertEqual(compatible(a,(105,100,"B"),[104],RULE,True), "相邻带")
        for b, cuts in [((106,100,"B"),[104]), ((105,100,"B"),[101,102]), ((101,116,"B"),[]),
                        ((101,None,"B"),[]), ((126,100,"B"),[]), ((100,100,""),[]), ((100,100,"A"),[])]:
            self.assertFalse(compatible(a,b,cuts,RULE,True))

    def test_primary_proof(self):
        d = sku_doc("one","A")
        q = d["购买决策因素画像"]["购买问题"][0]
        links = {("one","Q1","C1",1):[dict(编码="FRESH", 本次采用卖点='["S2"]')]}
        with self.assertRaisesRegex(ValueError,"直接卖点"):
            analyse(d,links,RULE["themes"],None)
        q["本款角色"] = "辅助考虑因素"
        paths, gaps, _ = analyse(d,links,RULE["themes"],None)
        self.assertEqual((paths, gaps[0]["编号"]), ([], "M1"))
        q["本款角色"] = "核心选购因素"
        d["产品定义画像"]["产品分组"][0]["卖点明细"] = ["S3"]
        links[("one","Q1","C1",1)][0]["本次采用卖点"] = '["S1"]'
        paths, gaps, _ = analyse(d,links,RULE["themes"],None)
        self.assertFalse(paths)
        self.assertEqual({g["编号"] for g in gaps}, {"Q1","M1"})

    def test_empty_semantic_rule(self):
        with self.assertRaises(ValueError):
            validate(dict(RULE, themes=[dict(RULE["themes"][0], question_pattern=".*")]))

    def test_category_limit_and_duplicate_names(self):
        themes = [dict(RULE["themes"][0], code=f"T{i}", name=f"购买目的{i}") for i in range(21)]
        validate(dict(RULE, themes=themes[:20]))
        with self.assertRaisesRegex(ValueError, "最多 20"):
            validate(dict(RULE, themes=themes))
        with self.assertRaisesRegex(ValueError, "唯一"):
            validate(dict(RULE, themes=[themes[0], dict(themes[0], code="DUP")]))

    def test_pending_theme_with_boundary_evidence_only(self):
        overview = [dict(主题="T", 同带可比SKU数=0)]
        rows = [dict(主题="T", SKU="A", 归属="仅相邻带有可比款")]
        self.assertEqual(battlefield_catalogue(overview, rows, []), ([], []))

    def test_explicit_promise_with_no_decision_edge(self):
        d = sku_doc("one", "A")
        paths, gaps, _ = analyse(d, {}, RULE["themes"], evidence, {"KEEP": ["蔬菜", "保湿"]})
        self.assertEqual([(p["主题"], p["直接卖点编号"], p["标准编号"]) for p in paths], [("KEEP","S1","")])
        self.assertEqual([g["编号"] for g in gaps], ["Q1"])
        paths, _, _ = analyse(d, {}, RULE["themes"], evidence, {"KEEP": ["蔬菜", "快速冷冻"]})
        self.assertEqual(paths, [])

    def fixture(self,p):
        def put(name,obj):
            path=p/name
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(encoded(obj))
        scope=dict(project_id="P",category_code="REF")
        roster=["A","B","C"]
        put("conf.json",dict(scope,market_battlefields="rules.json",expected_count=3))
        put("rules.json",RULE)
        put("p/运行清单.json",dict(scope,sku_order=roster,snapshot="snap",skill_sha256="abc"))
        put("research.json",dict(scope=scope,market_segments=[dict(id="R")]))
        nodes,hashes,criteria=[],[],[]
        def node(kind,data):
            nodes.append(dict(kind=kind,data=data,id="fact-"+str(len(nodes))))
        for i,s in enumerate(roster):
            d=sku_doc(s,s)
            put("p/"+s+"/五维分析.json",d)
            h=digest(encoded(d))
            hashes.append([s,h])
            put("p/"+s+"/执行记录.json",dict(sku=s,state="已校验",original_sha256=h))
            node("sku",dict(model_code=s,registered_brand=dict(brand_name=s)))
            for field,value in [("door","双门"),("litres","大容量"),("rated",500+i)]:
                node("parameter",dict(model_code=s,field=field,raw=value))
            if s!="C":
                node("weekly_retail",dict(model_code=s,period_label="W1",channel="线上",quantity_units=2,amount_cny=200+i*4))
            criteria.append(dict(SKU=s,购买问题编号="Q1",关注点编号="C1",题内序号=1,编码="FRESH",本次采用卖点='["S1"]',
                                 对应客群="",对应任务="延缓失水",对应场景=""))
        raw=b"\n".join(encoded(n) for n in nodes)
        put("f/manifest.json",dict(category="REF",batch_key="snap",output_sha256=dict(nodes=digest(raw))))
        (p/"f/nodes.jsonl").write_bytes(raw)
        buf=io.StringIO()
        writer=csv.DictWriter(buf,fieldnames=list(criteria[0]))
        writer.writeheader()
        writer.writerows(criteria)
        rows=buf.getvalue().encode("utf-8-sig")
        receipt=dict(scope,snapshot="snap",source_sha256=hash_of(hashes),files={"逐款归属.csv":digest(rows)})
        put("c/核对.json",receipt)
        (p/"c/逐款归属.csv").write_bytes(rows)
        put("bind.json",dict(facts="f",criteria="c",research="research.json",profiles="p",edition="v1",output="out",
                             approved_criteria_sha256=digest(encoded(receipt))))

    def test_second_category_and_replay(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)
            self.fixture(p)
            config,bind=p/"conf.json",p/"bind.json"
            result=run(config,bind)
            self.assertEqual((result["same_band"],result["missing_price"],result["comparisons"]),(2,1,1))
            self.assertEqual(result,run(config,bind))
            with (p/"out/v1/主张证据.csv").open(encoding="utf-8-sig") as f:
                self.assertEqual({r["直接卖点编号"] for r in csv.DictReader(f)},{"S1"})
            with (p/"out/v1/跨规格待核.csv").open(encoding="utf-8-sig") as f:
                self.assertEqual(len(list(csv.DictReader(f))),3)
            (p/"f/nodes.jsonl").write_bytes(b"")
            with self.assertRaisesRegex(ValueError,"事实文件摘要"):
                run(config,bind)

    def test_criteria_receipt_drift(self):
        with tempfile.TemporaryDirectory() as directory:
            p=Path(directory)
            self.fixture(p)
            (p/"c/核对.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"关注点批次"):
                run(p/"conf.json",p/"bind.json")

    def test_multiple_markets_share_one_battlefield(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory)
            self.fixture(p)
            channels = [f"渠道{i}" for i in range(21)]
            (p/"rules.json").write_bytes(encoded(dict(RULE, channels=channels)))
            nodes = [json.loads(line) for line in (p/"f/nodes.jsonl").read_bytes().splitlines()]
            weekly = [n for n in nodes if n["kind"] == "weekly_retail"]
            raw_nodes = [n for n in nodes if n["kind"] != "weekly_retail"]
            for ch in channels:
                raw_nodes.extend(dict(n, id=n["id"]+ch, data=dict(n["data"], channel=ch)) for n in weekly)
            raw = b"\n".join(encoded(n) for n in raw_nodes)
            (p/"f/nodes.jsonl").write_bytes(raw)
            facts = json.loads((p/"f/manifest.json").read_bytes())
            facts["output_sha256"]["nodes"] = digest(raw)
            (p/"f/manifest.json").write_bytes(encoded(facts))
            audit = run(p/"conf.json", p/"bind.json")
            self.assertEqual((audit["battlefields"], audit["cells"], audit["battlefield_memberships"]), (1, 21, 2))
            with (p/"out/v1/战场成员.csv").open(encoding="utf-8-sig") as f:
                members = list(csv.DictReader(f))
            self.assertEqual([(r["战场编码"], r["SKU"]) for r in members], [("KEEP", "A"), ("KEEP", "B")])
            self.assertTrue(all(len(r["同带比较记录"].split(" ｜ ")) == 21 for r in members))
