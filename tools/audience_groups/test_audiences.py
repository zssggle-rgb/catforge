import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import audiences as a


class AudienceTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = self.put("profile", dict(project_id="p",category_code="FRIDGE",common_audiences="catalogue"))
        self.binding = self.put("binding", dict(profiles="batch",decisions="work",output="out",edition="v1"))
        self.batch = dict(project_id="p",category_code="FRIDGE",snapshot="snap",skill_sha256="skill",sku_order=["X"])
        self.put("batch/运行清单.json",self.batch)
        self.groups = dict(project_id="p",category_code="FRIDGE",groups=[
            dict(code="F",name="重视保鲜",definition="在意食材保鲜",boundary="机内容积另计",criterion="保鲜",point="保湿"),
            dict(code="N",name="重视安静",definition="在意运行噪声",boundary="普通厨房不足为据",criterion="声级",point="静音")])
        self.put("catalogue",self.groups)
        self.d = dict(project_id="p",category_code="FRIDGE",fact_snapshot="snap",skill_sha256="skill",sku="X",
                      brand="品牌",model="型号",source_slots={},items=[],购买决策因素画像={})
        for key, kind, text in (("E3","audience_text","看重安静和保鲜的家庭"), ("E5","selling_point","保湿抽屉"),
                                ("E6","selling_point","睡眠静音档"), ("E7","selling_point","儿童手柄")):
            self.d["source_slots"][key]=dict(kind=kind,title=text,description=text,evidence_id="table:12:"+key)
        for key,dim,text,ref in (("A1","客群","保鲜和安静家庭","E3"),("A2","客群","使用手柄的儿童","E7"),
                                  ("S1","卖点","保湿抽屉","E5"),("S2","卖点","静音档","E6"),
                                  ("C1","关注点","保鲜表现","E5"),("C2","关注点","夜间声级","E6")):
            self.d["items"].append(dict(id=key,dimension=dim,name=text,evidence=[dict(ref=ref,excerpt=self.d["source_slots"][ref]["title"])]))
        def question(q,ids,c,s,pre):
            return dict(编号=q,目标客群=ids,因素名称="本款因素",购买问题="家庭如何选择",选择标准=[
                dict(关注点=c,选择标准="购买标准",直接回应=s,比较前提=pre,支持范围="厂家标称")])
        self.d["购买决策因素画像"]=dict(目标客群原文={"E3":"看重安静和保鲜的家庭"},购买问题=[
            question("Q1",["A1"],"C1",["S1"],["S2"]),question("Q2",[],"C2",["S2"],[])])
        self.save_source()
        self.scope = a.execute("prepare",self.cfg,self.binding)
        self.work = {k:self.scope[k] for k in ("project_id","category_code","snapshot","source_sha256")}
        self.work.update(catalogue_sha256=a.hash_of(self.groups),members={"X":{"A1":["F","N"]}})
        self.put("work",self.work)

    def put(self, path, value):
        path=self.root/path
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(a.canonical(value))
        return path

    def save_source(self):
        file=self.put("batch/X/五维分析.json",self.d)
        self.put("batch/X/执行记录.json",dict(sku="X",state="已校验",original_sha256=hashlib.sha256(file.read_bytes()).hexdigest()))

    def run_review(self):
        return a.execute("review",self.cfg,self.binding)

    def test_full_review_deduplicated_support_and_reading_copy(self):
        m=self.run_review()
        self.assertEqual((m["audience_items"],m["sku_groups"],m["supported_sku_groups"],m["paths"]),(2,2,1,1))
        self.assertEqual(m,self.run_review())
        out=self.root/"out/v1"
        self.assertIn("保湿抽屉",(out/"客群与全部型号卖点.md").read_text())
        with (out/"解析客群处置.csv").open(encoding="utf-8-sig") as stream:
            self.assertEqual(list(csv.DictReader(stream))[1]["处置"],"功能文案等补充客群")
        self.work["examples"]={"F":["X","Q1","C1","S1"]}
        self.put("work",self.work)
        with self.assertRaisesRegex(ValueError,"Version already exists"):
            self.run_review()

    def test_scope_digest_and_evidence_conflicts(self):
        self.work["source_sha256"]="wrong"
        self.put("work",self.work)
        with self.assertRaisesRegex(ValueError,"摘要"):
            self.run_review()
        self.d["items"][0]["evidence"][0]["excerpt"]="不存在"
        self.save_source()
        with self.assertRaisesRegex(ValueError,"引文"):
            self.run_review()
        self.put("batch/X/五维分析.json",{})
        with self.assertRaises((KeyError,ValueError)):
            self.run_review()

    def test_only_direct_paths_eligible_for_semantic_review(self):
        self.work["path_reviews"]={"X/A1/F/Q1/C1/S2":{"include":True,"reason":"比较前提"}}
        self.put("work",self.work)
        with self.assertRaisesRegex(ValueError,"非本款直接"):
            self.run_review()
        self.work["path_reviews"]={"X/A1/F/Q1/C1/S1":{"include":False,"reason":"复核排除"}}
        self.put("work",self.work)
        self.assertEqual(self.run_review()["paths"],0)

    def test_rule_boundaries_and_assigned_roster(self):
        rule=dict(criterion="噪音",point="低噪",context="夜间",exclude="外机",exclude_criterion="楼下")
        path=dict(question="夜间睡觉",standard="声级",point="低噪运行",criterion="噪音")
        self.assertTrue(a.relevant(rule,path))
        for override in (dict(question="白天"),dict(point="外机低噪"),dict(criterion="楼下噪音")):
            self.assertFalse(a.relevant(rule,dict(path,**override)))
        self.work["members"]["X"]["A2"]=["N"]
        self.put("work",self.work)
        with self.assertRaisesRegex(ValueError,"目标客群"):
            self.run_review()

    def test_category_limit_and_empty_group(self):
        extra=dict(self.groups,groups=[dict(self.groups["groups"][0],code=str(i),name=str(i)) for i in range(21)])
        with self.assertRaisesRegex(ValueError,"数量"):
            a.catalogue(extra,self.scope)
        self.work["members"]["X"]["A1"]=["F"]
        self.put("work",self.work)
        with self.assertRaisesRegex(ValueError,"无实际 SKU"):
            self.run_review()
