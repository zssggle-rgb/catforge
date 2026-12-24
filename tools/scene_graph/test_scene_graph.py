import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import scene_graph as sg
import scene_model as sm
from common import Facts, Graph, freeze_graph
from publish import canonical, hash_of, load_config


class ScenePublicationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        fc = sg.ROOT / "configs/fact-graph/refrigerator.json"
        self.cfg, _ = load_config(fc)
        self.scope = dict(project_id=self.cfg["project_id"], category_code=self.cfg["category"]["code"], snapshot="facts1")
        self.category = dict(scope=dict(self.scope, category_name="冰箱"), fact_config=str(fc))
        def node(kind, key, **data):
            return dict(kind=kind, key=[key], id=kind+"-"+hash_of([key]), title=key, data=data)
        nodes = [node("category","冰箱")] + [node("sku", s, model_code=s,model_name=s) for s in ("X", "Y", "Z")]
        self.fm = dict(batch_key="facts1", category=self.scope["category_code"])
        self.facts = Facts(self.cfg, self.fm, nodes)
        self.skus = {s:dict(sku_node=n["id"], result_sha256="r"+s) for s,n in self.facts.skus.items()}
        def external(uid):
            return uid,"notes/"+uid,["note",uid,uid,"digest"]
        self.points = {("X","S1"):("p1","保鲜","引文1",external("p1")), ("X","S2"):("p2","分区","引文2",external("p2"))}
        self.index = sm.AudienceIndex(dict(F=external("a1")), dict(F="鲜食家庭"), {("X","A1","F")},
                                      {("X","A1","F","Q1","C1","S1")})
        groups = [dict(编码=c,通用场景=n,定义=n+"定义",易混反例="边界",场景数="1",SKU数="1",有直接卖点SKU数="1",有客群SKU数="1")
                  for c,n in (("A","周末备餐"),("B","餐前分装"))]
        members, paths = [], []
        for i,group in enumerate(groups,1):
            c = group["编码"]
            member = dict(SKU="X", 型号="X", 品牌="牌", 本款场景编号="U1", 本款场景="周末备餐并分装",
                          含义="准备下周餐食", 来源性质="厂家明示", 厂家场景引文="同款原文", 编码=c, 通用场景=group["通用场景"],
                          对应客群="鲜食家庭", 直接支撑卖点="S1 保鲜" if i==1 else "S2 分区", 处置说明="")
            members.append(member)
            paths.append(dict(member, 问题编号="Q"+str(i), 关注点编号="C"+str(i), 购买问题="如何备餐", 选择标准="新鲜",
                卖点编号="S"+str(i), 解析卖点="保鲜" if i==1 else "分区", 厂家卖点引文="引文"+str(i),
                解析客群依据=canonical({"A1":dict(members={"F":"鲜食家庭"},direct=["F"] if i==1 else [])}),
                直接客群编码="F" if i==1 else "", 语境客群编码="" if i==1 else "F", 客群筛选说明="",
                语境补充依据=canonical([] if i==1 else [dict(aid="A1",code="F",quote="家庭",reason="明示定位")])))
        members.append(dict(members[0],SKU="Y",型号="Y",编码="",通用场景="",对应客群="",直接支撑卖点="",处置说明="审阅未归类"))
        roster = [dict(SKU=s,型号=s,品牌="牌",解析场景数=int(s!="Z"),已归类场景数=int(s=="X"),
                       通用场景="周末备餐 ｜ 餐前分装" if s=="X" else "") for s in self.skus]
        self.rows = {sm.TABLE:groups,sm.MEMBERS:members,sm.PATHS:paths,sm.ROSTER:roster}
        self.review = dict(self.scope, groups=2,skus=3,scenes=2,with_scenes=2,classified_scenes=1,classified_skus=1,
            unassigned=1,direct_paths=2,scene_memberships=2,sku_group_memberships=2,approved_audiences_sha256="aud")
        self.opt = dict(graph_code="example-scenes",graph_name="冰箱通用场景",link_source="catforge-scenes",edition="v1",
                        packages=self.folder,approved_review_sha256="review", review=self.folder, facts=self.folder)
        self.opt.update(parsed_config=sg.ROOT/"configs/sku-profile/parsed-selling-points.json",
                        audience_config=sg.ROOT/"configs/sku-profile/audience-graph.json")
        pm = dict(scope=self.scope,graph="refrigerator-parsed-selling-points")
        self.deps = dict(parsed=(None,None,pm,Mock(root="root1"),None),
            audience=(None,None,dict(scope=self.scope,graph="refrigerator-target-audiences",parsed_manifest=pm,
                                    approved_review_sha256="aud"),Mock(root="root2"),self.folder))
        self.nodes = nodes

    def project(self):
        g = Graph(self.scope,"冰箱通用场景",self.facts,"v1")
        audit, counts = sm.project(g,self.rows,self.review,self.skus,self.points,self.index)
        _,_,m,p,_ = freeze_graph(g,self.opt,self.cfg,"v1",audit,counts)
        docs = {p.by_id[v["id"]]:v for v in g.nodes.values()}
        def neighbours(brain, projection, anchors, direction):
            result = {s:{} for s in anchors}
            for (a,b,_), edge in p.links.items():
                left,right = (a,b) if direction=="out" else (b,a)
                if left in result:
                    result[left][right] = json.loads(edge)
            return result
        self.enter_patch(sg,"adjacent",side_effect=neighbours)
        self.enter_patch(sg,"pages",side_effect=lambda brain,projection,keys:{s:docs[s] for s in keys})
        return audit,p

    def enter_patch(self, module, name, **args):
        mock = patch.object(module,name,**args)
        self.addCleanup(mock.stop)
        return mock.start()

    def test_roundtrip_and_reverse_queries(self):
        audit,p = self.project()
        rows = sg.query(None,p,audit,sku="X",scene="U1")
        self.assertEqual(len(rows[0]["memberships"]),2)
        matched = sg.query(None,p,audit,sku="X",code="A",point="S1")[0]
        self.assertEqual([v["point"] for v in matched["direct_support"]],["S1"])
        self.assertEqual(sg.query(None,p,audit,sku="X",code="A",point="S2"),[])
        self.assertEqual(sg.query(None,p,audit,code="B",audience="F")[0]["audiences"][0]["role"],"语境")
        self.assertEqual(sg.query(None,p,audit,sku="Z"),[])
        self.assertEqual(sg.query(None,p,audit,sku="Y",point="S1"),[])
        all_rows = rows + sg.query(None,p,audit,sku="Y")
        sku_ids = {s:p.by_id[u] for s,u in audit["skus"].items()}
        actual = sg.adjacent(None,p,sku_ids.values(),"out")
        result = sg.reconcile(self.rows, all_rows, sku_ids, actual)
        self.assertEqual((result["checked_skus"],result["differences"]),(3,0))
        actual[sku_ids["X"]] = {}
        with self.assertRaisesRegex(ValueError,"正向"):
            sg.reconcile(self.rows, all_rows, sku_ids, actual)
        all_rows[0]["audiences"].clear()
        with self.assertRaisesRegex(ValueError,"明细|获批"):
            sg.reconcile(self.rows, all_rows, sku_ids, actual)

    def test_reject_wrong_scope_evidence_and_duplicate_assignment(self):
        for field,value in (("SKU","Z"),("厂家卖点引文","其他款"),("直接客群编码","其他")):
            original = self.rows[sm.PATHS][0]
            self.rows[sm.PATHS][0] = dict(original, **{field:value})
            with self.assertRaises((KeyError,ValueError)):
                self.project()
            self.rows[sm.PATHS][0] = original
        self.index.support.clear()
        with self.assertRaisesRegex(ValueError,"同题依据"):
            self.project()
        self.rows[sm.MEMBERS].append(self.rows[sm.MEMBERS][0])
        with self.assertRaisesRegex(ValueError,"重复"):
            self.project()

    def test_prepare_immutable_package_and_upstream_guard(self):
        self.enter_patch(sm,"load_review",return_value=(self.review,self.rows))
        self.enter_patch(sm,"load_package",return_value=(self.cfg,self.fm,self.nodes,[]))
        self.enter_patch(sm,"dependency",side_effect=lambda cat,opt,fc,key:self.deps[key])
        self.enter_patch(sm,"parsed_index",return_value=(self.skus,self.points))
        self.enter_patch(sm,"audience_index",return_value=self.index)
        self.enter_patch(sg,"options",return_value=(self.category,self.opt))
        self.deps["parsed"][2]["graph"] = self.scope["category_code"].lower()+"-parsed-selling-points"
        self.deps["audience"][2]["graph"] = self.scope["category_code"].lower()+"-target-audiences"
        manifest = sg.execute("build",None,None)
        package = Path(manifest["package"])
        self.assertEqual(manifest,sg.execute("build",None,None,package))
        def deliver(action,cfg,m,p,target,after,before_verify):
            before_verify(None,None)
            return after(None,None,p)
        self.enter_patch(sg,"deliver",side_effect=deliver)
        current = self.enter_patch(sg,"activate",return_value={"is_current":True})
        self.assertTrue(sg.execute("publish",None,None,package)["is_current"])
        current.side_effect = [{"is_current":True},{"is_current":False}]
        with self.assertRaisesRegex(ValueError,"上游图谱"):
            sg.execute("publish",None,None,package)
        self.opt["approved_review_sha256"]="other"
        with self.assertRaisesRegex(ValueError,"归档"):
            sg.execute("verify",None,None,package)

    def test_audience_index_reads_immutable_nodes_and_semantic_edges(self):
        uid,slug,proof = self.index.refs["F"]
        node = dict(id=uid,kind="common_audience",data=dict(code="F",name="鲜食家庭"))
        (self.folder/"nodes.jsonl").write_text(canonical(node)+"\n")
        ev = dict(sku="X",code="F",audience_id="A1")
        edge = {"to":uid,"evidence":[dict(ev,relation=sm.AUDIENCE_MEMBER),
                    dict(ev,relation=sm.AUDIENCE_SUPPORT,question_id="Q1",criterion_id="C1",point_id="S1")]}
        (self.folder/"edges.jsonl").write_text(canonical(edge))
        dep = self.deps["audience"]
        index = sm.audience_index((*dep[:3],SimpleNamespace(by_id={uid:slug},proofs={slug:proof}),self.folder),
                                  self.deps["parsed"][2],self.review)
        self.assertEqual(index,self.index)
        with self.assertRaisesRegex(ValueError,"版本"):
            sm.audience_index(dep,self.deps["parsed"][2],dict(self.review,approved_audiences_sha256="old"))
