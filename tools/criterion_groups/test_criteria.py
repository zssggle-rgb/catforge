import copy
import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import criteria
from criterion_evidence import collect, load_tasks, TaskIndex
from task_evidence import SceneIndex


class CriteriaReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config, self.bindings = self.root/"profile.json", self.root/"binding.json"
        scope = dict(category_code="REFRIGERATOR", project_id="test")
        def item(code, kind, name):
            return dict(id=code, dimension=kind, name=name, statement=name, interpretation="厂家明示",
                        evidence=[dict(ref="E", excerpt="厂家材料")])
        items = [item(*x) for x in (("C","关注点","保鲜表现"), ("O","关注点","独立项"), ("A","客群","囤货家庭"),
                                    ("T","任务","保存食物"), ("U","场景","周末采购"), ("F","卖点","保鲜七天"), ("G","卖点","抽屉容积"))]
        def standard(text, points, conditions):
            return dict(关注点="C", 选择标准=text, 直接回应=points, 比较前提关联=conditions, 支持范围="同温度")
        self.doc = dict(scope, sku="X", brand="示例", model="冷藏款", fact_snapshot="s", skill_sha256="h", items=items,
            parameters={"P.capacity":dict(name="容积",value="50 L")}, source_slots={"E":dict(title="厂家材料",description="",evidence_id="row.1")},
            relations=[{"from":a,"relation":b,"to":c,"evidence":[]} for a,b,c in
                (("T","对应关注点","C"),("U","对应关注点","C"),("A","关注","C"),("C","由卖点回应","F"),
                 ("C","由卖点回应","G"),("G","关联本款参数","P.capacity"))],
            购买决策因素画像=dict(购买问题=[dict(编号="Q",购买问题="能放多少，能保鲜多久",用户任务=["T"],使用场景=["U"],目标客群=["A"],
                                选择标准=[standard("保鲜时长",["F"],[dict(目标="T",卖点="G")]),
                                         standard("抽屉大小",["G"],[]),standard("控温精度",[],[])])]))
        original = self.save("profiles/X/五维分析.json",self.doc)
        self.save("profiles/X/执行记录.json",dict(sku="X",original_sha256=original,state="已校验"))
        self.save("profiles/运行清单.json",dict(scope,sku_order=["X"],skill_sha256="h",snapshot="s"))
        self.stamp=dict(scope,source_sha256=criteria.hash_of([["X",original]]),snapshot="s")
        a=dict(SKU="X",解析客群编号="A",客群编码="FAMILY",厂家客群原文="家庭")
        ah=self.pack("a",self.stamp,{"通用客群候选.csv":[dict(编码="FAMILY",通用客群="囤货家庭")],
              "逐款客群归属.csv":[a],"直接支撑卖点.csv":[dict(a,问题编号="Q",关注点编号="C",卖点编号="F")]})
        u=dict(SKU="X",本款场景编号="U",编码="WEEKEND",通用场景="集中采购",本款场景="周末采购")
        sh=self.pack("u",dict(self.stamp,approved_audiences_sha256=ah),{"逐款场景归属.csv":[u],
              "购买问题与卖点证据.csv":[dict(u,问题编号="Q",关注点编号="C",卖点编号="F",语境客群编码="FAMILY",
                                     语境补充依据=json.dumps([dict(aid="A",code="FAMILY")]))]})
        th=self.pack("t",dict(self.stamp,approved_audiences_sha256=ah,approved_scenes_sha256=sh),
                     {"通用任务候选.csv":[dict(编码="STORE",通用任务="储存食物")],
                      "逐款任务归属.csv":[dict(SKU="X",任务编号="T",编码="STORE",本归属直接卖点="F 保鲜七天")]})
        self.defs=dict(scope,groups=[dict(code=c,name=n,definition=n+"定义",boundary="易混反例") for c,n in [("TIME","保鲜时长"),("CAP","可用容积")]])
        self.save("groups.json",self.defs)
        self.save("profile.json",dict(scope,common_criteria="groups.json"))
        self.local=dict(profiles="profiles",audiences="a",scenes="u",tasks="t",approved_audiences_sha256=ah,
                        approved_scenes_sha256=sh,approved_tasks_sha256=th,output="out",edition="v1",decisions="work.json")
        self.save("binding.json",self.local)
        out=criteria.execute("prepare",self.config,self.bindings)
        self.directory=Path(out["directory"])
        self.records=criteria.read(self.directory/"逐款标准依据.json")["products"]
        self.work=criteria.read(self.directory/"工作单模板.json")
        self.work["catalogue_sha256"]=criteria.hash_of(self.defs)
        self.keys=[criteria.canonical(["Q","C",i]) for i in (1,2,3)]
        first,second,third=self.keys
        self.choices=self.work["decisions"]["X"]
        self.choices[first]=dict(groups={"TIME":["F"]})
        self.choices[second]=dict(groups={"CAP":["G"]})
        self.choices[third]=dict(groups={},reason="控温精度未纳入候选")
        self.choices[criteria.canonical(["","O",0])]=dict(groups={},reason="独立原项保留")

    def save(self,path,data):
        path=self.root/path
        path.parent.mkdir(exist_ok=True,parents=True)
        blob=criteria.canonical(data).encode()
        path.write_bytes(blob)
        return hashlib.sha256(blob).hexdigest()

    def pack(self,directory,stamp,tables):
        folder=self.root/directory
        folder.mkdir()
        files={}
        for name,rows in tables.items():
            blob=criteria.csv_bytes(rows,list(rows[0]))
            (folder/name).write_bytes(blob)
            files[name]=hashlib.sha256(blob).hexdigest()
        return self.save(directory+"/核对.json",dict(stamp,files=files))

    def review(self):
        self.save("work.json",self.work)
        return criteria.execute("review",self.config,self.bindings)

    def rows(self,name):
        with (self.root/"out"/"v1"/(name+".csv")).open(encoding="utf-8-sig",newline="") as f:
            return list(csv.DictReader(f))

    def test_occurrences_roles_scopes_and_repeatability(self):
        receipt=self.review()
        self.assertEqual(receipt,self.review())
        self.assertEqual([receipt[k] for k in ("raw_criteria","standards","standalone","without_direct","unassigned")],[2,3,1,1,1])
        rows=self.rows("逐项卖点依据")
        direct,condition=[r for r in rows if r["题内序号"]=="1"]
        self.assertEqual((direct["卖点编号"],condition["作用"],condition["前提目标"]),("F","比较前提","T 保存食物"))
        paths=json.loads(direct["同题已核路径"])
        self.assertEqual({r["kind"] for r in paths},{"任务","直接客群","场景","语境客群"})
        self.assertEqual(json.loads(condition["本款已关联参数"])[0]["value"],"50 L")
        self.assertEqual(len(self.rows("原标准无直接回应")),1)
        self.assertEqual(self.rows("逐款覆盖")[0]["未归属独立原关注点数"],"1")

    def test_split_or_exclude_paths_with_reasons(self):
        key=self.keys[0]
        path=self.records["X"]["records"][key]["direct"]["F"]["paths"][0]
        self.choices[key]=dict(groups={"TIME":["F"],"CAP":[]}, reasons={"TIME":"时长","CAP":"同题未提容积"},
                               exclude_paths={"TIME":[dict(sid="F",path=path,reason="适用范围待核")]})
        self.work["examples"]={"TIME":["X",key]}
        self.review()
        rows=self.rows("逐项卖点依据")
        pending=[r for r in rows if json.loads(r["待核上游路径"])]
        self.assertEqual(len(pending),1)
        self.assertNotIn(path,json.loads(pending[0]["同题已核路径"]))
        self.assertEqual(len([r for r in self.rows("缺口与待核") if r["类型"]=="原卖点未直接回答本项"]),1)
        self.assertEqual({r["证据可信度"] for r in self.rows("逐款归属")},{"本款直接依据","缺直接依据","未归属"})
        self.assertEqual({r["SKU数"] for r in self.rows("候选表")},{"1"})

    def test_invalid_work_and_mixed_versions(self):
        original=copy.deepcopy(self.work)
        key=self.keys[0]
        cases=[lambda w:w["decisions"]["X"].pop(key), lambda w:w.update(catalogue_sha256="changed"),
               lambda w:w["decisions"]["X"].update({key:dict(groups={"TIME":["G"]})}),
               lambda w:w["decisions"]["X"].update({key:dict(groups={"TIME":[]})}),
               lambda w:w["decisions"]["X"].update({key:dict(groups={"TIME":["F"]},exclude_paths={"TIME":[dict(sid="F",path={},reason="x")]})}),
               lambda w:w.update(examples={"TIME":["X",self.keys[1]]}), lambda w:w.update(category_code="OTHER")]
        for modify in cases:
            self.work=copy.deepcopy(original)
            modify(self.work)
            with self.assertRaises(ValueError):
                self.review()
        self.work=original
        self.defs["groups"]=[dict(self.defs["groups"][0],code=str(i),name=str(i)) for i in range(21)]
        self.save("groups.json",self.defs)
        with self.assertRaises(ValueError):
            self.review()

    def test_task_and_source_evidence_drift(self):
        self.local["approved_tasks_sha256"]="changed"
        self.save("binding.json",self.local)
        with self.assertRaises(ValueError):
            self.review()
        self.doc["items"][0]["evidence"][0]["excerpt"]="另一款的引文"
        with self.assertRaises(ValueError):
            collect(self.doc,({}, {}, {}),SceneIndex({},{}),TaskIndex({},{}))
        (self.root/"t"/"逐款任务归属.csv").write_text("changed")
        digest=hashlib.sha256((self.root/"t"/"核对.json").read_bytes()).hexdigest()
        with self.assertRaises(ValueError):
            load_tasks(self.root/"t",digest,self.stamp,self.local["approved_audiences_sha256"],self.local["approved_scenes_sha256"])


if __name__=="__main__":
    unittest.main()
