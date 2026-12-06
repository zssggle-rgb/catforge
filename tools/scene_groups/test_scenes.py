import csv
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import scenes as s


class SceneReviewTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config, self.binding = self.root/"profile", self.root/"binding"
        self.scope = dict(project_id="demo",category_code="FRIDGE",snapshot="v1",source_sha256="digest")
        self.cats = dict(project_id="demo",category_code="FRIDGE",groups=[
            dict(code="PARTY",name="多人聚餐前",definition="聚餐前一次放入多份食材",boundary="日常少量补货另议")])
        self.save("classes",self.cats)
        self.save("profile",dict(self.scope,common_scenes="classes"))
        slot=dict(title="聚餐前，大量生鲜需要快冷",description="",evidence_id="raw:3")
        ev=[dict(ref="E3",excerpt=slot["title"])]
        def item(i,dim,name):
            return dict(id=i,dimension=dim,name=name,evidence=ev,statement=name,interpretation="语义归纳")
        self.detail=dict(sku="F1",brand="厂",model="A",source_slots={"E3":slot},items=[
            item("U1","场景","聚餐前"),item("U2","场景","普通家庭"),item("C1","关注点","降温速度"),
            item("S1","卖点","速冷"),item("S2","卖点","大容量"),item("A1","客群","聚餐采购家庭")],
            relations=[dict(relation="对应关注点",**{"from":"U1","to":"C1"}),dict(relation="由卖点回应",**{"from":"C1","to":"S1"})],
            购买决策因素画像=dict(购买问题=[dict(编号="Q1",购买问题="聚餐前怎样快冷？",目标客群=["A1"],使用场景=["U1"],
            选择标准=[dict(关注点="C1",选择标准="降温时间",直接回应=["S1"],比较前提=["S2"],支持范围="执行速冷模式时")])]))
        self.sources={"F1":self.detail,"F2":dict(self.detail,sku="F2",items=[],relations=[],购买决策因素画像=dict(购买问题=[]))}
        files={}
        for key,rows in (
            ("通用客群候选",[dict(编码=k,通用客群=k) for k in ("FAMILY","BULK")]),
            ("逐款客群归属",[dict(SKU="F1",解析客群编号="A1",客群编码=k,厂家客群原文="采购家庭") for k in ("FAMILY","BULK")]),
            ("直接支撑卖点",[dict(SKU="F1",解析客群编号="A1",问题编号="Q1",关注点编号="C1",卖点编号="S1",客群编码="FAMILY")])):
            name=key+".csv"
            raw=s.csv_bytes(rows,rows[0].keys())
            (self.root/name).write_bytes(raw)
            files[name]=hashlib.sha256(raw).hexdigest()
        self.save("核对.json",dict(self.scope,files=files))
        pin=hashlib.sha256((self.root/"核对.json").read_bytes()).hexdigest()
        self.local=dict(profiles="profiles",audiences=".",approved_audiences_sha256=pin,
                        decisions="work",output="out",edition="review-v1")
        self.save("binding",self.local)
        m=patch.object(s,"roster",return_value=(self.sources,self.scope))
        m.start()
        self.addCleanup(m.stop)
        self.pre=s.execute("prepare",self.config,self.binding)
        self.work=s.read(Path(self.pre["directory"])/"工作单模板.json")
        self.work["catalogue_sha256"]=s.hash_of(self.cats)
        self.choice=dict(paths=["Q1/C1/S1"])
        self.work["decisions"]["F1"]={"U1":dict(groups={"PARTY":self.choice}),"U2":dict(groups={},reason="只有身份")}

    def save(self,filename,data):
        (self.root/filename).write_text(s.canonical(data))

    def review(self):
        self.save("work",self.work)
        return s.execute("review",self.config,self.binding)

    def test_full_replay_and_unknown_skus(self):
        result=self.review()
        self.assertEqual((result["classified_scenes"],result["scenes"],result["unassigned"]),(1,2,1))
        self.assertEqual((result["skus"],result["with_scenes"],result["direct_paths"]),(2,1,1))
        self.assertEqual(result,self.review())
        with (self.root/"out/review-v1/购买问题与卖点证据.csv").open(encoding="utf-8-sig") as stream:
            row=next(csv.DictReader(stream))
        self.assertEqual((row["直接客群编码"],row["卖点编号"],row["比较前提编号"]),("FAMILY","S1","S2"))
        self.assertTrue((self.root/"out/review-v1/场景与逐款归属.md").is_file())

    def test_explicit_context_and_filters(self):
        self.choice["audience_filter"]={"Q1/C1/S1":dict(codes=[],reason="本次只审阅采购处境")}
        self.choice["context"]={"Q1/C1/S1":[dict(aid="A1",code="BULK",quote="聚餐前",reason="采购家庭在聚餐前集中备货")]}
        self.assertEqual(self.review()["groups"],1)
        self.choice["context"]["Q1/C1/S1"][0]["quote"]="陌生语句"
        with self.assertRaisesRegex(ValueError,"引文"):
            self.review()
        self.choice.pop("context")
        self.choice["audience_filter"]["Q1/C1/S1"]["codes"]=["BULK"]
        with self.assertRaisesRegex(ValueError,"越界"):
            self.review()

    def test_cross_links_and_incomplete_decisions(self):
        self.choice["paths"]=["Q1/C1/S2"]
        with self.assertRaisesRegex(ValueError,"路径不属于"):
            self.review()
        del self.work["decisions"]["F1"]["U2"]
        with self.assertRaisesRegex(ValueError,"不完整"):
            self.review()
        self.detail["relations"].pop()
        with self.assertRaisesRegex(ValueError,"直接卖点边"):
            self.review()

    def test_hashes_counts_and_scope(self):
        self.work["catalogue_sha256"]="wrong"
        with self.assertRaisesRegex(ValueError,"过期"):
            self.review()
        self.cats["groups"]=[dict(self.cats["groups"][0],code=str(i),name=str(i)) for i in range(21)]
        self.save("classes",self.cats)
        with self.assertRaisesRegex(ValueError,"分类"):
            self.review()
        (self.root/"逐款客群归属.csv").write_text("corrupt")
        with self.assertRaisesRegex(ValueError,"文件摘要"):
            self.review()
        self.local["approved_audiences_sha256"]="wrong"
        self.save("binding",self.local)
        with self.assertRaisesRegex(ValueError,"清单摘要"):
            self.review()

    def test_two_groups_on_one_scene_remain_separate(self):
        self.cats["groups"].append(dict(code="STOCK",name="大量补货",definition="集中补货时",boundary="逐日采购"))
        self.save("classes",self.cats)
        self.work["catalogue_sha256"]=s.hash_of(self.cats)
        self.work["decisions"]["F1"]["U1"]["groups"]["STOCK"]=dict(paths=[],reason="上下文明确，暂无直接卖点")
        out=self.review()
        self.assertEqual((out["scene_memberships"],out["classified_scenes"],out["direct_paths"]),(2,1,1))
        self.work["examples"]={"STOCK":[["F1","U1","Q1","C1","S1"]]}
        with self.assertRaisesRegex(ValueError,"代表"):
            self.review()
