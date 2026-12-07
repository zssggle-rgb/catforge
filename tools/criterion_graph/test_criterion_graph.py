import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch

import criterion_graph as cli
import criterion_lookup as lookup
import criterion_model as model
from common import Facts, Graph, freeze_graph, options
from publish import canonical, hash_of, load_config


class CriterionGraphTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        config = model.ROOT/"configs/fact-graph/refrigerator.json"
        self.fc,_ = load_config(config)
        self.scope = dict(project_id=self.fc["project_id"],category_code=self.fc["category"]["code"],snapshot="snap")
        self.category = dict(scope=dict(self.scope,category_name="冰箱"),fact_config=str(config))
        def node(kind,key,**data):
            return dict(kind=kind,key=[key],id=kind+"-"+hash_of([key]),title=key,data=data)
        nodes = [node("category","冰箱"),node("sku","X",model_code="X",model_name="X")]
        self.fm = dict(category=self.scope["category_code"],batch_key="snap")
        self.facts = Facts(self.fc,self.fm,nodes)
        def ref(k):
            return k,"notes/"+k,["note",k,k,"proof"]
        a = model.tasks.scene.AudienceIndex({"F":ref("a")},{"F":"家庭"},{("X","A","F")},{("X","A","F","Q","C","S")})
        sc = model.tasks.SceneIndex({("X","U"):("备餐",ref("u"))},{"W":("备餐时",ref("w"))},{("X","U","W")},
                    {("X","U","W","Q","C","S")},{("X","U","W","Q","C","S","A","F")})
        t = model.TaskIndex({("X","T"):("保存食物",ref("t"))},{"V":("保鲜",ref("v"))},{("X","T","V","S")})
        self.sources = model.Sources({"X":dict(sku_node=nodes[1]["id"],result_sha256="orig")},
            {("X","S"):("p","保鲜七天","原句一",ref("p")),("X","B"):("b","抽屉50升","原句二",ref("b"))},a,sc,t)
        self.path = dict(kind="任务",local="T",code="V",name="保鲜")
        self.paths = [self.path,dict(kind="场景",local="U",code="W",name="备餐时"),
                      dict(kind="直接客群",local="A",code="F",name="家庭"),
                      dict(kind="语境客群",local="A",code="F",name="家庭",scene="U",scene_code="W",basis=dict(aid="A",code="F"))]
        base = dict(SKU="X",型号="X",品牌="牌",购买问题编号="Q",关注点编号="C",本款关注点="储藏表现",含义="保鲜与容量",
                    来源性质="厂家",厂家引文="本款原句",购买问题="装多少，能保鲜多久",支持范围="同温度",
                    本款客群=canonical({"A":"家庭"}),本款场景=canonical({"U":"备餐"}),本款任务=canonical({"T":"保存食物"}))
        def member(seq,code,name,standard,direct,keep,conditions,reason=""):
            return dict(base,题内序号=str(seq),编码=code,通用关注点=name,选择标准=standard,直接回应=canonical(direct),
                        本次采用卖点=canonical(keep),原比较前提=canonical(conditions),对应客群="",对应场景="",对应任务="",
                        审阅说明=reason,证据可信度="本款直接依据" if keep else "缺直接依据")
        cond=[dict(卖点="B",目标="T",名称="抽屉50升")]
        m1=member(1,"D","保鲜时长","装够食物后比较保鲜时长",{"S":"保鲜七天"},["S"],cond)
        m1.update(对应客群="家庭",对应场景="备餐时",对应任务="保鲜")
        m2=member(2,"CAP","容积","比较容量",{"B":"抽屉50升"},["B"],[])
        m3=member(3,"","", "保温耗电",{},[],[],"原题没有依据且未归入候选")
        m4=member(2,"D","保鲜时长","比较容量",{"B":"抽屉50升"},[],[],"本款给了容量，未给这一工况的保鲜时长")
        members=[m1,m2,m3,m4]
        def point(row,role,sid,paths=(),target=""):
            uid,name,quote,_=self.sources.points["X",sid]
            return dict({f:row[f] for f in ("SKU","购买问题编号","关注点编号","题内序号","编码")},作用=role,卖点编号=sid,
                        解析卖点=name,厂家引文=quote,本款已关联参数="[]",前提目标=target,同题已核路径=canonical(paths),待核上游路径="[]")
        ps=[point(m1,model.DIRECT,"S",self.paths),point(m1,model.CONDITION,"B",target="T 保存食物"),
            point(m2,model.DIRECT,"B"),point(m4,model.UNUSED,"B")]
        def group(c,n,count):
            return dict(编码=c,通用关注点=n,定义=n,易混反例="区别",SKU数="1",原关注点数="1",选择标准数=str(count),有直接回应SKU数="1")
        gaps=[dict({k:r[k] for k in ("SKU","型号","购买问题编号","关注点编号","题内序号","本款关注点","选择标准","编码")},
                   类型=reason,原因=r["审阅说明"]) for r,reason in [(m3,"未归通用项 ｜ 原标准无直接回应"),(m4,"原卖点未直接回答本项")]]
        empty=[{k:m3[k] for k in ("SKU","品牌","型号","购买问题编号","关注点编号","题内序号","本款关注点","选择标准","支持范围","原比较前提")}]
        cover=[dict(SKU="X",品牌="牌",型号="X",原关注点数="1",选择标准数="3",已归属标准数="2",未归属标准数="1",
                    独立原关注点数="0",未归属独立原关注点数="0",通用关注点="容积 ｜ 保鲜时长")]
        self.rows=dict(zip(model.TABLES,([group("D","保鲜时长",2),group("CAP","容积",1)],members,ps,cover,gaps,empty)))
        self.review=dict(self.scope,groups=2,skus=1,raw_criteria=1,standards=3,standalone=0,without_direct=1,unassigned=1,
                         approved_tasks_sha256="tasks")
        self.opt=dict(graph_code="ref-criteria",graph_name="冰箱关注点",link_source="cf-criteria",edition="v1",packages=self.folder,
                      approved_review_sha256="digest",facts=self.folder,review=self.folder)
        for key,file in (("parsed","parsed-selling-points"),("audience","audience-graph"),("scene","scene-graph"),("task","task-graph")):
            self.opt[key+"_config"]=model.ROOT/("configs/sku-profile/"+file+".json")

    def mock(self,module,attr,**kw):
        item=patch.object(module,attr,**kw)
        self.addCleanup(item.stop)
        return item.start()

    def built(self):
        g=Graph(self.scope,"冰箱关注点",self.facts,"v1")
        a,counts=model.project(g,self.review,self.rows,self.sources)
        _,_,_,p,_=freeze_graph(g,self.opt,self.fc,"v1",a,counts)
        docs={p.by_id[k]:v for k,v in g.nodes.items()}
        self.mock(lookup,"pages",side_effect=lambda brain,p,keys:{s:docs[s] for s in keys})
        def adjacent(brain,p,anchors,direction):
            result={s:{} for s in anchors}
            for (left,right,_),context in p.links.items():
                x,y=(left,right) if direction=="out" else (right,left)
                if x in result:
                    result[x][y]=json.loads(context)
            return result
        self.mock(lookup,"adjacent",side_effect=adjacent)
        return p,a

    def test_two_directions_and_membership_specific_evidence(self):
        p,a=self.built()
        receipt=lookup.reconcile(None,p,a,self.rows)
        self.assertEqual(receipt["directions"],dict(out=len(p.links),**{"in":len(p.links)}))
        self.assertEqual(receipt["per_sku"]["X"]["without_direct"],1)
        query=lambda **filters:lookup.query(None,p,a,**filters)
        self.assertEqual(len(query(sku="X",question="Q",criterion="C")),3)
        self.assertEqual(len(query(task="V",code="D")),1)
        self.assertEqual(len(query(audience="F")),1)
        self.assertEqual(query(scene="W",code="CAP"),[])
        self.assertEqual(query(sku="X",point="B",role=model.DIRECT,code="D"),[])
        self.assertEqual(query(sku="X",point="B",role=model.CONDITION)[0]["standard"]["key"][-1],1)
        self.assertEqual(len(query(sku="X",code="D",point="B",role=model.UNUSED)),1)
        self.assertEqual(query(sku="X",sequence=3)[0]["standard"]["unassigned"]["审阅说明"],self.rows[model.MEMBERS][2]["审阅说明"])
        self.rows[model.POINTS][0]["厂家引文"]="替换引文"
        with self.assertRaisesRegex(ValueError,"回读"):
            lookup.reconcile(None,p,a,self.rows)

    def test_reject_cross_scope_missing_or_misclassified_rows(self):
        for table,index,field,value in ((model.POINTS,0,"厂家引文","他款"),(model.POINTS,1,"作用",model.DIRECT),
                (model.POINTS,0,"同题已核路径",canonical([dict(self.path,local="T2")])),(model.MEMBERS,2,"题内序号","1"),
                (model.POINTS,1,"前提目标","T 其他任务"),(model.COVER,0,"选择标准数","2"),(model.GROUPS,0,"SKU数","4")):
            rows=copy.deepcopy(self.rows)
            rows[table][index][field]=value
            with self.subTest(field=field), self.assertRaises((KeyError,ValueError)):
                model.project(Graph(self.scope,"图",self.facts,"v1"),self.review,rows,self.sources)
        self.rows[model.EMPTY].clear()
        with self.assertRaisesRegex(ValueError,"无直接回应"):
            model.project(Graph(self.scope,"图",self.facts,"v1"),self.review,self.rows,self.sources)

    def test_task_dependency_and_review_hash(self):
        deps={k:(None,None,dict(graph=k)) for k in ("parsed","audience","scene")}
        m=dict(approved_review_sha256="tasks",upstream={k:dict(manifest=v[2]) for k,v in deps.items()})
        ns=[dict(id="t",kind="sku_parsed_task",data=dict(sku="X",task_id="T",本款任务="保存食物")),
            dict(id="v",kind="common_task",data=dict(code="V",name="保鲜"))]
        (self.folder/"nodes.jsonl").write_text("\n".join(map(canonical,ns)))
        (self.folder/"edges.jsonl").write_text(canonical(dict(evidence=[dict(relation=model.tasks.DIRECT,sku="X",task_id="T",code="V",detail={"卖点编号":"S"})])))
        refs={r[1][0]:r[1] for r in [*self.sources.tasks.local.values(),*self.sources.tasks.common.values()]}
        p=NS(by_id={u:r[1] for u,r in refs.items()},proofs={r[1]:r[2] for r in refs.values()})
        self.assertEqual(model.task_index((None,None,m,p,self.folder),deps,self.review),self.sources.tasks)
        with self.assertRaisesRegex(ValueError,"上游"):
            model.task_index((None,None,m,p,self.folder),deps,dict(self.review,approved_tasks_sha256="changed"))

    def test_build_replay_activation_and_target_guards(self):
        s=self.sources
        deps={}
        for k in ("parsed","audience","scene","task"):
            code=model.tasks.read(self.opt[k+"_config"])["graph_code"].format(**self.category["scope"],scope_suffix="").lower()
            deps[k]=(None,None,dict(graph=code),NS(root=k),self.folder)
        self.mock(model,"load_review",return_value=(self.review,self.rows))
        self.mock(model,"load_package",return_value=(self.fc,self.fm,list(self.facts.by_id.values()),[]))
        self.mock(model,"dependency",side_effect=lambda c,o,f,k:deps[k])
        self.mock(model.tasks.scene,"parsed_index",return_value=(s.skus,s.points))
        self.mock(model.tasks.scene,"audience_index",return_value=s.audiences)
        self.mock(model.tasks,"scene_index",return_value=s.scenes)
        self.mock(model,"task_index",return_value=s.tasks)
        self.mock(cli,"options",return_value=(self.category,self.opt))
        build=cli.execute("build",None,None)
        package=Path(build["package"])
        self.assertEqual(cli.execute("build",None,None,package),build)
        def deliver(action,cfg,m,p,target,after,before_verify):
            before_verify(None,None)
            return after(None,None,p)
        self.mock(cli,"deliver",side_effect=deliver)
        activate=self.mock(cli,"activate",return_value={"is_current":True})
        self.assertTrue(cli.execute("publish",None,None,package)["is_current"])
        self.mock(cli,"load_review",return_value=(self.review,self.rows))
        self.mock(cli,"reconcile",return_value={"differences":0})
        self.assertEqual(cli.execute("verify",None,None,package)["differences"],0)
        activate.return_value={"is_current":False}
        with self.assertRaisesRegex(ValueError,"上游"):
            cli.execute("publish",None,None,package)
        self.opt["approved_review_sha256"]="other"
        with self.assertRaisesRegex(ValueError,"获批"):
            cli.execute("verify",None,None,package)

    def test_configurable_input_and_role_arguments(self):
        config=model.ROOT/"configs/sku-profile/air-conditioner.json"
        example=Path(__file__).with_name("bindings.example.json")
        _,opt=options(config,example,"criterion_graph")
        self.assertEqual(opt["task_package"],example.parent/"releases/tasks/<batch>")
        with self.assertRaises(ValueError):
            lookup.query(None,None,{},point="P")
        with self.assertRaises(ValueError):
            cli.execute("delete",None,None)
