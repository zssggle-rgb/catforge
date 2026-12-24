import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import tasks
from task_evidence import SceneIndex, extract, load_scenes


class TaskReviewTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.scope = dict(project_id="example",category_code="WASHER")
        self.profile = self.root/"profile.json"
        self.binding = self.root/"binding.json"
        self.groups = [dict(code=c,name=n,definition=n+"定义",boundary="操作方式") for c,n in (("G","去除污渍"),("D","缩短晾干时间"))]
        self.save("groups.json",dict(self.scope,groups=self.groups))
        self.save("profile.json",dict(self.scope,common_tasks="groups.json"))
        folder = self.root/"profiles"/"X"
        folder.mkdir(parents=True)
        def item(i,n,kind):
            return dict(id=i,name=n,dimension=kind,statement=n,interpretation="厂家明示",evidence=[dict(ref="E1",excerpt="厂家承诺")])
        items=[item(*args) for args in (("T1","洗净衣物","任务"),("T2","尽快晾干","任务"),("U","阴雨天洗衣","场景"),
               ("S","除渍洗","卖点"),("S2","高速脱水","卖点"),("C","去渍率","关注点"),("A","家庭","客群"))]
        rels=[("U","对应任务","T1"),("T1","对应关注点","C"),("C","由卖点回应","S"),("T1","由卖点回应","S")]
        standard=dict(关注点="C",选择标准="去渍效果",直接回应=["S"],比较前提关联=[dict(目标="T2",卖点="S2")],支持范围="同面料")
        q=dict(编号="Q",购买问题="怎样去渍，能否缩短晾干时间",用户任务=["T1","T2"],选择标准=[standard],使用场景=["U"],目标客群=["A"])
        self.product=dict(self.scope,sku="X",brand="品牌",model="型号X",fact_snapshot="snap",skill_sha256="skill",items=items,
             source_slots={"E1":dict(title="厂家承诺",description="",evidence_id="row:1:1")},
             relations=[{"from":a,"relation":r,"to":b} for a,r,b in rels],购买决策因素画像=dict(购买问题=[q]))
        sha=self.save("profiles/X/五维分析.json",self.product)
        self.save("profiles/X/执行记录.json",dict(sku="X",original_sha256=sha,state="已校验"))
        self.save("profiles/运行清单.json",dict(self.scope,sku_order=["X"],skill_sha256="skill",snapshot="snap"))
        self.stamp=dict(self.scope,source_sha256=tasks.hash_of([["X",sha]]),snapshot="snap")
        def pack(name,stamp,tables):
            path=self.root/name
            path.mkdir()
            hashes={}
            for n,rows in tables.items():
                blob=tasks.csv_bytes(rows,list(rows[0]))
                (path/n).write_bytes(blob)
                hashes[n]=hashlib.sha256(blob).hexdigest()
            return self.save(name+"/核对.json",dict(stamp,files=hashes))
        ar=dict(SKU="X",解析客群编号="A",客群编码="F",厂家客群原文="家庭")
        ah=pack("audience",self.stamp,{"通用客群候选.csv":[dict(编码="F",通用客群="家庭")],
            "逐款客群归属.csv":[ar],"直接支撑卖点.csv":[dict(ar,问题编号="Q",关注点编号="C",卖点编号="S")]})
        sr=dict(SKU="X",本款场景编号="U",编码="R",通用场景="雨天洗衣",本款场景="阴雨天洗衣")
        sh=pack("scene",dict(self.stamp,approved_audiences_sha256=ah),{"逐款场景归属.csv":[sr],
            "购买问题与卖点证据.csv":[dict(sr,问题编号="Q",关注点编号="C",卖点编号="S",语境客群编码="",语境补充依据="[]")]})
        self.local=dict(edition="v1",profiles="profiles",audiences="audience",scenes="scene",decisions="work.json",output="out",
                      approved_audiences_sha256=ah,approved_scenes_sha256=sh)
        self.save("binding.json",self.local)
        prepared=tasks.execute("prepare",self.profile,self.binding)
        self.data=tasks.read(Path(prepared["directory"])/"逐款任务依据.json")["records"]
        self.work=tasks.read(Path(prepared["directory"])/"工作单模板.json")
        self.work.update(catalogue_sha256=tasks.hash_of(tasks.read(self.root/"groups.json")))
        self.work["decisions"]["X"]=dict(T1=dict(groups={"G":{"points":["S"]}}),T2=dict(groups={"D":{"points":[]}},gap="只有比较前提"))

    def save(self,name,value):
        blob=tasks.canonical(value).encode()
        (self.root/name).write_bytes(blob)
        return hashlib.sha256(blob).hexdigest()

    def render(self):
        self.save("work.json",self.work)
        return tasks.execute("review",self.profile,self.binding)

    def test_review_repeats_and_aligns_with_same_task(self):
        first=self.render()
        self.assertEqual(first,self.render())
        self.assertEqual((first["groups"],first["tasks"],first["missing_direct"]),(2,2,1))
        records=self.data["X"]["tasks"]
        self.assertEqual(records["T2"]["conditions"][0]["sid"],"S2")
        self.assertFalse(records["T2"]["questions"]["Q"]["standards"][0]["linked"])
        self.assertEqual(records["T1"]["conditions"],[])
        with (self.root/"out/v1/逐条关系依据.csv").open(encoding="utf-8-sig") as stream:
            rows=list(csv.DictReader(stream))
        self.assertEqual({r["关系"] for r in rows},{"任务直接卖点","同题直接客群","同题场景"})
        self.assertTrue(all(r["任务编号"]=="T1" for r in rows))

    def test_reject_scope_drift_and_bad_refs(self):
        sh=self.local["approved_scenes_sha256"]
        for scope,digest in ((dict(self.stamp,snapshot="old"),sh),(self.stamp,"old")):
            with self.assertRaises(ValueError):
                load_scenes(self.root/"scene",digest,scope,self.local["approved_audiences_sha256"])
        self.work["catalogue_sha256"]="old"
        with self.assertRaisesRegex(ValueError,"来源或定义"):
            self.render()
        with self.assertRaisesRegex(ValueError,"原场景"):
            extract(self.product,({}, {}, {}), SceneIndex({},{}))

    def test_reject_cross_task_and_unsubstantiated_composite(self):
        e=self.work["decisions"]["X"]["T1"]
        e["groups"]["G"]["points"]=["S2"]
        with self.assertRaisesRegex(ValueError,"其他任务"):
            self.render()
        e["groups"]={"G":dict(points=["S"],reason="去渍"),"D":dict(points=[],reason="同题")}
        with self.assertRaisesRegex(ValueError,"独立支撑"):
            self.render()

    def test_question_audience_does_not_require_direct_claim(self):
        choice=self.work["decisions"]["X"]["T2"]["groups"]["D"]
        choice["audiences"]=[dict(qid="Q",aid="A",code="F",quote="缩短晾干时间",reason="本题明确提到家庭需要缩短晾干时间")]
        self.assertEqual(self.render()["missing_direct"],1)
        with (self.root/"out/v1/逐条关系依据.csv").open(encoding="utf-8-sig") as stream:
            evidence=[r for r in csv.DictReader(stream) if r["任务编号"]=="T2"]
        self.assertEqual([(r["关系"],r["解析客群编号"]) for r in evidence],[("本题需求对应客群","A")])
        choice["audiences"][0]["quote"]="另一个问题"
        with self.assertRaisesRegex(ValueError,"购买问题原句"):
            self.render()

    def test_manual_scene_and_unassigned_with_gap(self):
        e=self.work["decisions"]["X"]["T1"]["groups"]["G"]
        e["scenes"]=[dict(uid="U",code="R",quote="阴雨天洗衣",reason="同一具体处境")]
        self.work["decisions"]["X"]["T2"]=dict(groups={},reason="未单列",gap="只有比较前提")
        self.groups.pop()
        self.save("groups.json",dict(self.scope,groups=self.groups))
        self.work["catalogue_sha256"]=tasks.hash_of(tasks.read(self.root/"groups.json"))
        self.assertEqual(self.render()["unassigned"],1)
        e["scenes"][0]["quote"]="无关引文"
        with self.assertRaisesRegex(ValueError,"另引场景"):
            self.render()
