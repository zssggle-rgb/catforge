import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tools.sku_competition import competition as job
from tools.sku_competition import matching as rules
from tools.sku_competition.references import collect, norm


class TestBrandRun(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = self.root / "category.json"
        self.bind = self.root / "bindings.json"
        self.market = dict(period="W", channels=["甲", "乙"], median_min=2, quartile_min=4,
                           round_steps=[[0, 10]], price_gap=.25, boundary_gap=.05, capacity_gap=.15,
                           broad_values=["宽"])
        self.config = dict(project_id="unit", category_code="TEST", version="1", brand_groups=[["本", "内"]],
                           size_ladders=[[["小"], ["中"], ["大"]]], market_config="market.json", criteria_config="criteria.json")
        self.write(self.cfg, self.config)
        self.write(self.root / "market.json", self.market)
        self.write(self.root / "criteria.json", dict(category_code="TEST", project_id="unit",
                                                     groups=[{"code": "E", "name": "用电"}, {"code": "F", "name": "速度"}]))
        self.write(self.bind, {"brand": "本", "roster": "roster.csv", "reasons": "reasons.csv",
                              "scenes": "scenes.csv", "tasks": "tasks.csv", "audiences": "audiences.csv",
                              "facts": "facts", "profiles": "profiles", "output": "results"})
        rows, reasons, graph, nodes = [], [], [], []
        for sku, brand, market, price in [("a","本","小",100), ("b","外","小",90), ("c","外","中",100),
                                          ("d","内","小",90), ("h","本","大",None)]:
            rows.append({"SKU": sku, "品牌": brand, "型号": sku, "基础市场": market, "原始规格": market,
                         "额定能力原值": "1", "W甲均价（元）": price or "", "W乙均价（元）": ""})
            reasons.append(dict(SKU=sku, 问题编号="Q1", 角色="核心选购因素", 因素名称="节约电费",
                                购买问题="运行费高吗", 题内序号="1", 通用关注点="E", 卖点编号="S1",
                                直接卖点="节约用电", 厂家引文="省电", 原文依据=sku+"/原文", 战场编码="F01",
                                用户任务="T1", 去向="有据归属"))
            graph.append(dict(SKU=sku, 问题编号="Q1", 卖点编号="S1", 任务编号="T1", 本归属直接卖点="S1 节能",
                              编码="POWER", 客群编码="A"))
            doc = dict(sku=sku, brand=brand, model=sku, category_code="TEST", project_id="unit", fact_snapshot="snap",
                       parameters={}, 产品定义画像={"产品分组": [{"角色": "本款价值主张", "顾客利益": "节能"}]},
                       购买决策因素画像={"购买问题": [{"编号": "Q1", "本款角色": "核心选购因素"}]})
            self.write(self.root/"profiles"/sku/"五维分析.json", doc)
            nodes.append(dict(kind="sku", id=sku, data=dict(model_code=sku, registered_brand=dict(brand_name=brand))))
            if price:
                nodes.append(dict(kind="weekly_retail", id=sku+"-W", data=dict(model_code=sku, period_label="W",
                                  channel="甲", amount_cny=price*3, quantity_units=3)))
        for name, data in (("roster",rows),("reasons",reasons),("tasks",graph),("scenes",graph),("audiences",graph)):
            job.export_csv(self.root/(name+".csv"), data, data[0])
        folder = self.root / "facts"
        folder.mkdir()
        blob = "\n".join(map(json.dumps,nodes)).encode()
        (folder/"nodes.jsonl").write_bytes(blob)
        self.write(folder/"manifest.json", dict(category="TEST", batch_key="snap", output_sha256={"nodes":hashlib.sha256(blob).hexdigest()}))

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(content))

    def test_end_to_end(self):
        first = job.run(self.cfg, self.bind)
        self.assertEqual(first["uncovered"], ["h"])
        self.assertEqual(first["minimum_competitors"], 3)
        self.assertEqual(first["below_minimum"], {"a":1,"h":0})
        self.assertEqual((first["anchors"], first["candidates"], first["statuses"]), (2, 3, {"认定": 1, "待核": 2}))
        path = self.root/"results"/"逐对候选核验.csv"
        sig = job.digest(path)
        job.run(self.cfg, self.bind)
        self.assertEqual(job.digest(path), sig)
        result = job.read_csv(path)[0]
        self.assertEqual((result["本品SKU"], result["候选SKU"], result["综合分"]), ("a", "b", "0.00"))
        self.assertIn("b/原文", result["候选直接依据"])
        self.assertIn("用电", result["逐题已证取舍"])
        self.assertEqual(result["共同客群"], "A")

    def test_invalid_snapshot(self):
        (self.root/"facts"/"nodes.jsonl").write_text("{}")
        with self.assertRaisesRegex(ValueError,"摘要"):
            job.run(self.cfg, self.bind)

    def test_missing_proof(self):
        path = self.root/"reasons.csv"
        rows = job.read_csv(path)
        rows[1]["原文依据"] = ""
        job.export_csv(path, rows, rows[0])
        self.assertFalse(job.run(self.cfg, self.bind)["statuses"].get("认定"))

    def test_optional_evidence_is_not_admission(self):
        binding = json.loads(self.bind.read_bytes())
        binding.update(references="refs.csv", price_checks="monitor.csv")
        self.write(self.bind,binding)
        refs = [dict(anchor="a",peer="c",kind="原声型号共现",evidence_id="W/8")]
        job.export_csv(self.root/"refs.csv", refs, refs[0])
        records = [dict(SKU=i["SKU"],型号=i["型号"],W有监测报价="是") for i in job.read_csv(self.root/"roster.csv")]
        job.export_csv(self.root/"monitor.csv",records,records[0])
        job.run(self.cfg,self.bind)
        selected = next(r for r in job.read_csv(self.root/"results"/"逐对候选核验.csv") if r["本品SKU"]=="a" and r["候选SKU"]=="c")
        self.assertEqual(selected["结论"], "待核")
        self.assertIn("W/8",selected["历史对照或原声共现"])
        self.assertEqual(selected["候选当周有监测报价"],"是")

    def test_budget_bounds_and_scope(self):
        cfg = self.market
        for a,b,cuts,ok in [(100,90,[95],True), (100,125,[],True), (100,126,[],False),
                            (100,105,[104],True), (100,106,[104],False), (None,90,[],None), (100,None,[],None)]:
            self.assertIs(rules.budget(a,b,cuts,cfg)[0],ok)
        r = {"原始规格": "柜 · 宽", "基础市场": "大", "额定能力原值": "1000"}
        self.assertIn("待核",rules.size_scope(r, {**r,"额定能力原值":"1200"}, {}, cfg))
        self.assertEqual(rules.size_scope(r, {**r,"额定能力原值":"1100"}, {}, cfg),"同基础市场")

    def test_tied_ranking(self):
        def candidate(features, price):
            return dict(channels=["甲"], budgets={"甲":(True,price,"")}, features=set(features))
        results = [candidate("AB",0),candidate("AB",0),candidate("A",1)]
        rules.rank(results, {"甲":3})
        self.assertEqual([r["rank"] for r in results],[1,1,3])
        self.assertEqual([r["score"] for r in results],[50,50,0])
        rules.rank(results, {"甲":0})
        self.assertEqual([r["score"] for r in results], [50,50,0])
        self.assertTrue(all(not r["scores"] for r in results))

    def test_partial_channel_coverage(self):
        products = job.load(self.cfg, self.bind)[4]
        a,b = products["a"], products["b"]
        matched,_ = rules.matches(a,b,self.config,False)
        def decision(p, q):
            budgets = {"甲": (p,None,"甲"), "乙": (q,None,"乙")}
            return rules.classify(a,b,"同基础市场",budgets,matched,[],[],self.config)
        self.assertEqual(decision(None,None)[0], "认定")
        self.assertEqual(decision(True,None)[2], ["甲"])
        self.assertEqual(decision(False,None)[0], "待核")
        self.assertEqual(decision(False,True)[2], ["乙"])
        peers = [dict(features=set("AB"), budgets={"甲":(None,None,"")}),
                 dict(features=set("AB"), budgets={"甲":(True,2,"")}),
                 dict(features=set("A"), budgets={"甲":(True,0,"")})]
        rules.rank(peers, {"甲":10})
        self.assertEqual([r["score"] for r in peers], [50,0,0])
        self.assertEqual(peers[0]["scores"], {})
        self.assertEqual(peers[1]["scores"]["甲"], 0)

    def test_review_and_conditional_scope(self):
        from tools.sku_competition.reviewed_evidence import apply_reviews
        data = job.load(self.cfg, self.bind)
        cfg, products, sizes = data[2], data[4], data[10]
        a,c = products["a"],products["c"]
        review = {"project_id":"unit","category_code":"TEST","snapshot":"snap","models":[
            {"sku":"a","brand":"本","model":"a","area":{"min_m2":10,"max_m2":16,"source":"doc-A"},
             "replacement":{"previous_core":["节约电费"],"source":"doc-A","proposal":"快速响应",
                            "reasons":[{"question":"R1","name":"快速响应","text":"多久能降温","claim":"快速降温",
                                        "quote":"快速","source":"doc-A","point":"R1P1","criterion":"F",
                                        "standard":"降温时间","tasks":["FAST"]}]}},
            {"sku":"c","brand":"外","model":"c","area":{"min_m2":14,"max_m2":22,"source":"doc-C"}}]}
        with self.assertRaisesRegex(ValueError,"快照"):
            apply_reviews(review, products, cfg, "other")
        apply_reviews(review, products, cfg, "snap")
        self.assertEqual(set(a.by_code), {"F"})
        with self.assertRaisesRegex(ValueError,"原画像"):
            apply_reviews(review, products, cfg, "snap")
        scope, note = rules.comparison_scope(a,c,sizes,self.market,cfg,False)
        self.assertEqual(scope,rules.ADJACENT)
        self.assertIn("14–16",note)
        c.area = (17,22,"doc-C")
        self.assertIn("待核",rules.comparison_scope(a,c,sizes,self.market,cfg,False)[0])
        a.row.update(原始规格="挂式 · 大", 基础市场="A", 额定能力原值="9000")
        c.row.update(原始规格="柜式 · 大", 基础市场="C", 额定能力原值="8800")
        sizes = {"挂式 · 大":(0,1), "柜式 · 大":(1,1)}
        cfg["different_form"] = dict(forms=["挂式","柜式"],markets=["A","C"],fixed_installation="必须壁挂",criteria=["F"])
        self.assertEqual(rules.comparison_scope(a,c,sizes,self.market,cfg,True)[0],rules.CROSS_FORM)
        self.assertEqual(rules.comparison_scope(a,c,sizes,self.market,cfg,False)[0],"")
        a.by_code["F"] = [replace(a.by_code["F"][0],text="必须壁挂")]
        self.assertEqual(rules.comparison_scope(a,c,sizes,self.market,cfg,True)[0],"")

    def test_two_competitors_fail_three_sku_gate_without_promotion(self):
        path = self.root / "roster.csv"
        rows = job.read_csv(path)
        for row in rows:
            row.update(基础市场="小", 原始规格="小")
        job.export_csv(path, rows, rows[0])
        args = [sys.executable, "-B", "-m", "tools.sku_competition.competition",
                "--config", str(self.cfg), "--bindings", str(self.bind)]
        result = subprocess.run(args, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 2)
        out = self.root / "results"
        summary = json.loads((out / "运行摘要.json").read_bytes())
        self.assertEqual(summary["uncovered"], [])
        self.assertEqual(summary["below_minimum"], {"a":2, "h":2})
        roster_before = (out / "逐款竞品全榜.csv").read_bytes()
        self.write(self.cfg, {**self.config, "minimum_competitors":2})
        self.assertEqual(job.run(self.cfg,self.bind)["below_minimum"], {})
        self.assertEqual((out / "逐款竞品全榜.csv").read_bytes(), roster_before)

    def test_broad_market_requires_capacities_and_supported_area_overlap(self):
        products = job.load(self.cfg,self.bind)[4]
        a,b = products["a"],products["b"]
        for p, capacity, area in [(a,"7200",(30,50,"A")), (b,"5000",(22,33,"B"))]:
            p.row.update(原始规格="柜 · 宽",基础市场="柜",额定能力原值=capacity)
            p.area = area
        sizes = {"柜 · 宽":(0,0)}
        cfg = {"area_comparison_max_capacity_ratio":1.5}
        def scope():
            return rules.comparison_scope(a,b,sizes,self.market,cfg,False)
        self.assertEqual(scope()[0], rules.BROAD_AREA)
        self.assertIn("30–33", scope()[1])
        b.area = (18,25,"B")
        self.assertIn("待核",scope()[0])
        b.area = (22,33,"B")
        for capacity in ["4600", ""]:
            b.row["额定能力原值"] = capacity
            self.assertIn("待核",scope()[0])

    def test_cross_form_requires_same_core_criterion_scene_and_audience(self):
        a = job.load(self.cfg,self.bind)[4]["a"]
        r = replace(a.by_code["E"][0], tasks=frozenset(), fields=frozenset(),
                    scenes=frozenset(["shop"]), audiences=frozenset(["operator"]))
        a = replace(a, by_code={"E":[r]})
        def matched(peer, cross=True):
            return rules.matches(a,replace(a,by_code={"E":[peer]}),self.config,False,cross_form=cross)[0]
        self.assertTrue(matched(r))
        self.assertFalse(matched(r,False))
        for other in [replace(r,priority=1),replace(r,scenes=frozenset()),replace(r,audiences=frozenset(["other"]))]:
            self.assertFalse(matched(other))

    def test_one_benefit_in_three_roles(self):
        key = ("Q1","S7","FEEL")
        m = SimpleNamespace(features={"FEEL"}, benefit_sources={k:{key} for k in ("FEEL","同题/FEEL","配套/FEEL")})
        self.assertEqual(rules.scoring_facts([m]),{"FEEL"})
        m.benefit_sources["配套/FEEL"].add(("Q2","S8","FEEL"))
        self.assertEqual(rules.scoring_facts([m]),{"FEEL","配套/FEEL"})

    def test_condition_specific_routes(self):
        sp = {"air":"AIR","vent":"VENT","sound":"SOUND","vent_attr":"fresh","air_attr":"clean",
              "room_air":"室内空气","air_task":"AIR","sleep_benefits":["LIGHT"],"vent_sound":"新风低噪",
              "vent_condition":"换气","score_secondary_overlap":[]}
        cfg = {"special":sp}
        initial = job.load(self.cfg,self.bind)[4]["a"]
        base = initial.by_code["E"][0]
        night = replace(base,criterion="SOUND",night=True,text="夜间换气",claim="新风低噪")
        vent = replace(base,criterion="VENT")
        air = replace(base,criterion="AIR",tasks=frozenset(["AIR"]),claim="处理室内空气")
        by = {"VENT":[vent],"AIR":[air],"SOUND":[night],"LIGHT":[replace(base,criterion="LIGHT")]}
        a = replace(initial,by_code=by, support={"E"})
        b = replace(a,attributes={"P.fresh":{"raw":"是"},"P.clean":{"raw":"是"}})
        matches, conflicts = rules.matches(a,b,cfg,False)
        self.assertFalse(conflicts)
        outcomes = {m.outcome:m for m in matches}
        self.assertTrue({"VENT","AIR","卧室整晚安静冷暖"} <= outcomes.keys())
        self.assertIn("新风开启时低噪",outcomes["卧室整晚安静冷暖"].features)
        b.attributes["P.fresh"] = {"raw":"否"}
        changed, conflicts = rules.matches(a,b,cfg,False)
        self.assertTrue(conflicts)
        self.assertNotIn("VENT",{m.outcome for m in changed})
        self.assertEqual(rules.classify(a,b,"同基础市场",{"甲":(True,0,"")},changed,conflicts,[],cfg)[0],"待核")
        b.attributes["P.clean"] = {"raw":"否"}
        b.by_code = {"SOUND":[replace(night,night=False)]}
        changed, conflicts = rules.matches(a,b,cfg,False)
        self.assertFalse(changed)
        self.assertEqual(rules.classify(a,b,"同基础市场",{"甲":(False,2,"超预算")},changed,conflicts,[],cfg)[0],"排除")

    def test_reference_pairs(self):
        def fake(sheet, rows):
            return type("Book", (), {"close": lambda self:None, "__getitem__":lambda self,k: {sheet:SimpleNamespace(values=rows)}[k]})()
        book = fake("sheet", [("n","home","p"),(1,"本a","外b","外b")])
        voc = fake("原声索引", [("CSV原行","SKU编码","评论或帖子原文"),(42,"a","也看过 b 款"),(43,"a","系列B9")])
        with patch.dict(sys.modules,{"openpyxl":SimpleNamespace(load_workbook=lambda p,**kw:book if p.name=="biz" else voc)}):
            rows=collect(self.root/"roster.csv","本",Path("biz"),"sheet",Path("voc"))
        self.assertEqual([(r["anchor"],r["peer"],r["kind"]) for r in rows],[("a","b","业务对照"),("a","b","原声型号共现")])
        self.assertEqual(norm(" ａ "),"A")


if __name__ == "__main__":
    unittest.main()
