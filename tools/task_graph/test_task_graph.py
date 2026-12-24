import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import task_graph as tg
import task_model as tm
from common import Facts, Graph, freeze_graph
from publish import canonical, hash_of, load_config


class TaskGraphTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        config = tm.ROOT / "configs/fact-graph/refrigerator.json"
        self.cfg, _ = load_config(config)
        self.scope = dict(project_id=self.cfg["project_id"], category_code=self.cfg["category"]["code"], snapshot="facts")
        self.cat = dict(scope=dict(self.scope, category_name="冰箱"), fact_config=str(config))
        def node(kind, key, **data):
            return dict(kind=kind, key=[key], id=kind+"-"+hash_of([key]), title=key, data=data)
        self.nodes = [node("category","冰箱")] + [node("sku", s,model_code=s,model_name=s) for s in ("X","Y","Z")]
        self.fm = dict(category=self.scope["category_code"],batch_key="facts")
        self.facts = Facts(self.cfg,self.fm,self.nodes)
        self.skus = {s:dict(sku_node=n["id"],result_sha256="hash"+s) for s,n in self.facts.skus.items()}
        def ref(k):
            return k,"notes/"+k,["note",k,k,"proof"]
        self.points = {("X","S1"):("p1","保鲜","原文一",ref("p1")), ("X","S2"):("p2","隔味","原文二",ref("p2"))}
        self.aud = tm.scene.AudienceIndex({"F":ref("f")},{"F":"家庭"},{("X","A1","F"),("Y","A1","F")},{("X","A1","F","Q1","C1","S1")})
        self.sc = tm.SceneIndex({("X","U1"):("备餐",ref("u"))},{"B":("备餐时",ref("b"))},{("X","U1","B")},
                                {("X","U1","B","Q1","C1","S1")},{("X","U1","B","Q1","C1","S1","A1","F")})
        groups = [dict(编码=c,通用任务=n,定义=n,易混反例="区别",SKU数=count,任务数=count)
                  for c,n,count in (("A","保持新鲜",2),("B","防串味",1))]
        base = dict(SKU="X",品牌="牌",型号="X",任务编号="T1",本款任务="鲜食保鲜及防串味",任务含义="保持新鲜和分区存放",
                    来源性质="本款解析",厂家任务引文="保鲜及隔味",原场景="U1 备餐",原直接卖点="S1 保鲜 ｜ S2 隔味",
                    本任务比较前提=canonical([dict(qid="Q2",cid="C2",sid="S1",name="保鲜",scope="同温度")]),归属说明="")
        members = [dict(base,编码="A",通用任务="保持新鲜",本归属直接卖点="S1 保鲜",对应场景="备餐时",对应客群="家庭"),
                   dict(base,编码="B",通用任务="防串味",本归属直接卖点="S2 隔味",对应场景="",对应客群=""),
                   dict(base,SKU="Y",型号="Y",编码="A",通用任务="保持新鲜",原场景="",原直接卖点="",本任务比较前提="[]",
                        本归属直接卖点="",对应场景="",对应客群="家庭"),
                   dict(base,任务编号="T2",编码="",通用任务="",归属说明="只保留本款",原场景="",本任务比较前提="[]",
                        本归属直接卖点="",对应场景="",对应客群="")]
        def evidence(code,kind,key,name,basis,**kw):
            return dict(dict(SKU="X",型号="X",品牌="牌",任务编号="T1",编码=code,关系=kind,对象编号=key,对象=name,
                        引文或依据=basis,问题编号="",关注点编号="",卖点编号="",场景编码="",解析场景编号="",解析客群编号=""),**kw)
        trail = dict(问题编号="Q1",关注点编号="C1",卖点编号="S1")
        sc = dict(场景编码="B",解析场景编号="U1")
        paths = [
            evidence("A",tm.DIRECT,"S1","保鲜","原文一",卖点编号="S1"), evidence("B",tm.DIRECT,"S2","隔味","原文二",卖点编号="S2"),
            evidence("A","同题直接客群","F","家庭","购买问题及标准",解析客群编号="A1",**trail),
            evidence("A","同题场景","B","备餐时","同题明示",**sc,**trail),
            evidence("A","本款场景明示","B","备餐时","原句依据",**sc),
            evidence("A","已核语境客群","F","家庭","语境证据",解析客群编号="A1",**sc,**trail),
            evidence("A","本题需求对应客群","F","家庭",canonical(dict(question_quote="需要保鲜",positioning="家庭",reason="原句需求")),
                     SKU="Y",型号="Y",问题编号="Q1",解析客群编号="A1")]
        roster = [dict(SKU=s,品牌="牌",型号=s,本款任务数=total,已归属任务数=yes,未归属任务数=total-yes,通用任务=names)
                  for s,total,yes,names in (("X",2,1,"保持新鲜 ｜ 防串味"),("Y",1,1,"保持新鲜"),("Z",0,0,""))]
        gaps = [dict(SKU="Y",型号="Y",品牌="牌",任务编号="T1",本款任务=base["本款任务"],厂家任务引文="保鲜及隔味",核对说明="只有定位")]
        self.rows = dict(zip(tm.TABLES,(groups,members,paths,roster,gaps)))
        self.review = dict(self.scope,groups=2,skus=3,tasks=3,memberships=3,sku_memberships=3,unassigned=1,
                           missing_direct=1,approved_scenes_sha256="sc",approved_audiences_sha256="au")
        self.opt = dict(graph_code="refrigerator-tasks",graph_name="冰箱任务",link_source="catforge-tasks",edition="v1",
                        packages=self.folder,approved_review_sha256="review",review=self.folder,facts=self.folder)
        for key,file in (("parsed","parsed-selling-points"),("scene","scene-graph"),("audience","audience-graph")):
            self.opt[key+"_config"] = tm.ROOT/("configs/sku-profile/"+file+".json")

    def project(self):
        g = Graph(self.scope,"冰箱任务",self.facts,"v1")
        audit, counts = tm.project(g,self.rows,self.review,self.skus,self.points,self.aud,self.sc)
        _,_,_,p,_ = freeze_graph(g,self.opt,self.cfg,"v1",audit,counts)
        docs = {p.by_id[n["id"]]:n for n in g.nodes.values()}
        def adjacent(brain,p,anchors,direction):
            hits = {k:{} for k in anchors}
            for (left,right,_),context in p.links.items():
                a,b = (left,right) if direction=="out" else (right,left)
                if a in hits:
                    hits[a][b] = json.loads(context)
            return hits
        self.mock(tg,"adjacent",side_effect=adjacent)
        self.mock(tg,"pages",side_effect=lambda brain,p,keys:{k:docs[k] for k in keys})
        return p,audit

    def mock(self,module,name,**kwargs):
        patcher = patch.object(module,name,**kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_forward_reverse_scoped_and_missing(self):
        p,a = self.project()
        query = lambda **kw:tg.query(None,p,a,**kw)
        self.assertEqual(len(query(code="A")),2)
        self.assertEqual(len(query(audience="F")),2)
        self.assertEqual(query(code="B",audience="F"),[])
        self.assertEqual(len(query(scene="B",code="A")),1)
        self.assertEqual(query(sku="X",code="B",point="S1"),[])
        self.assertEqual({v["relation"] for v in query(sku="X",task="T1",point="S1")[0]["links"]},
                         {tm.RAW_POINT,tm.DIRECT,tm.CONDITION})
        self.assertEqual(query(sku="X",task="T2")[0]["task"]["unassigned_reason"],"只保留本款")
        self.assertEqual(query(sku="Y",point="S1"),[])
        self.assertEqual(query(sku="Z"),[])
        with self.assertRaises(ValueError):
            query(task="T1")
        all_records=query(sku="X")+query(sku="Y")
        sku_pages={s:p.by_id[u] for s,u in a["skus"].items()}
        actual=tg.adjacent(None,p,sku_pages.values(),"out")
        self.assertEqual(tg.reconcile(self.rows,all_records,sku_pages,actual)["differences"],0)
        actual[sku_pages["X"]]={}
        with self.assertRaisesRegex(ValueError,"正向"):
            tg.reconcile(self.rows,all_records,sku_pages,actual)

    def test_invalid_input(self):
        for table, i, field, val in ((tm.PATHS,0,"引文或依据","他款原文"),(tm.PATHS,2,"关注点编号","其他标准"),
                                    (tm.PATHS,3,"场景编码","未知"),(tm.MEMBERS,0,"SKU","Y"),(tm.ROSTER,1,"已归属任务数",0)):
            with self.subTest(field=field):
                original=self.rows[table][i]
                self.rows[table][i]=dict(original,**{field:val})
                with self.assertRaises((ValueError,KeyError)):
                    self.project()
                self.rows[table][i]=original
        self.rows[tm.GAPS].clear()
        with self.assertRaisesRegex(ValueError,"缺直接卖点"):
            self.project()

    def test_scene_index_and_version(self):
        ref = lambda k: (k,"notes/"+k,["note",k,k,"proof"])
        nodes=[dict(kind="common_scene",id="b",data=dict(code="B",name="备餐时")),
               dict(kind="sku_parsed_scene",id="u",data=dict(sku="X",scene_id="U1",本款场景="备餐"))]
        key=dict(sku="X",scene_id="U1",code="B")
        trail=dict(question="Q1",criterion="C1",point="S1")
        edges=[dict(evidence=[dict(key,relation=tm.scene.MEMBER),dict(key,relation=tm.scene.SUPPORT,detail=dict(问题编号="Q1",关注点编号="C1",卖点编号="S1")),
                              dict(key,relation=tm.scene.AUDIENCE,role="语境",audience="F",local_audiences=["A1"],**trail)])]
        for name,rows in (("nodes",nodes),("edges",edges)):
            (self.folder/(name+".jsonl")).write_text("\n".join(map(canonical,rows)))
        p=SimpleNamespace(by_id={k:ref(k)[1] for k in ("b","u")},proofs={ref(k)[1]:ref(k)[2] for k in ("b","u")})
        deps={k:(None,None,{"batch_key":k}) for k in ("parsed","audience")}
        m=dict(approved_review_sha256="sc",upstream={k:dict(manifest=v[2]) for k,v in deps.items()})
        self.assertEqual(tm.scene_index((None,None,m,p,self.folder),deps,self.review),self.sc)
        with self.assertRaisesRegex(ValueError,"版本"):
            tm.scene_index((None,None,m,p,self.folder),deps,dict(self.review,approved_scenes_sha256="other"))

    def test_build_replay_publication_and_guards(self):
        deps={}
        for key in ("parsed","audience","scene"):
            template=tm.read(self.opt[key+"_config"])
            code=template["graph_code"].format(**self.cat["scope"],scope_suffix="").lower()
            deps[key]=(None,None,dict(graph=code),SimpleNamespace(root=key),None)
        self.mock(tm,"load_review",return_value=(self.review,self.rows))
        self.mock(tm,"load_package",return_value=(self.cfg,self.fm,self.nodes,[]))
        self.mock(tm,"dependency",side_effect=lambda c,o,f,k:deps[k])
        self.mock(tm.scene,"parsed_index",return_value=(self.skus,self.points))
        self.mock(tm.scene,"audience_index",return_value=self.aud)
        self.mock(tm,"scene_index",return_value=self.sc)
        self.mock(tg,"options",return_value=(self.cat,self.opt))
        manifest=tg.execute("build",None,None)
        package=Path(manifest["package"])
        self.assertEqual(tg.execute("build",None,None,package),manifest)
        def deliver(action,cfg,m,p,target,after,before_verify):
            before_verify(None,None)
            return after(None,None,p)
        self.mock(tg,"deliver",side_effect=deliver)
        activate=self.mock(tg,"activate",return_value={"is_current":True})
        self.assertTrue(tg.execute("publish",None,None,package)["is_current"])
        activate.side_effect=[{"is_current":True},{"is_current":False}]
        with self.assertRaisesRegex(ValueError,"上游"):
            tg.execute("publish",None,None,package)
        self.opt["approved_review_sha256"]="changed"
        with self.assertRaisesRegex(ValueError,"获批"):
            tg.execute("verify",None,None,package)
