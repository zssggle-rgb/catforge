import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import audience_graph as ag


class AudiencePublicationTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config, self.binding = self.root/"profile.json", self.root/"binding.json"
        fc = ag.ROOT/"configs/fact-graph/refrigerator.json"
        cfg, _ = ag.load_config(fc)
        self.scope = dict(project_id=cfg["project_id"], category_code=cfg["category"]["code"], snapshot="facts-v1")
        self.fm = dict(batch_key="facts-v1",category=self.scope["category_code"])
        cat = dict(scope=dict(self.scope, category_name="冰箱"), fact_config=str(fc))
        (self.root/"category.json").write_text(ag.canonical(cat))
        self.config.write_text(ag.canonical(dict(self.scope, category_research_config=str(self.root/"category.json"),
            audience_graph=str(ag.ROOT/"configs/sku-profile/audience-graph.json"),
            parsed_graph=str(ag.ROOT/"configs/sku-profile/parsed-selling-points.json"))))
        self.nodes = []
        def node(kind, key, **data):
            uid = kind+"-"+ag.hash_of(key)
            self.nodes.append(dict(kind=kind, key=key, id=uid, title=kind, data=data))
            return uid
        node("category", ["冰箱"])
        self.products = {s:node("sku",[s],model_code=s,model_name=s) for s in ("X","Y")}
        for s in self.products:
            node("audience_text",[s,3],model_code=s, row_id=1, slot=3, source_table="p.descriptions", title="鲜食家庭", description="鲜食家庭")
        self.groups = [dict(编码="F",通用客群="鲜食家庭",定义="重视生鲜保鲜",易混边界="购买预算",关联SKU数="2",
                        有直接卖点SKU数="1",仅定位SKU数="1",本款卖点数="1")]
        self.members = [dict(SKU=s,品牌="品牌",型号=s,客群编码="F",通用客群="鲜食家庭",解析客群编号="A1",
                        本款解析客群="鲜食家庭",厂家客群原文="鲜食家庭",客群原文依据="descriptions:1:3",
                        支撑状态="有直接卖点" if s=="X" else "仅有客群定位，直接支撑待核",本款支撑卖点="S1 独立控温" if s=="X" else "")
                        for s in self.products]
        self.paths = [dict(self.members[0],问题编号="Q1",购买问题="鲜食怎么保存",关注点编号="C1",关注点="温度",
                          选择标准="温度可调",卖点编号="S1",本款解析卖点="独立控温",厂家卖点引文="E4〔descriptions:1:4〕独立控温",
                          支持范围="分区保鲜",取用依据="直接回应")]
        self.batch = dict(self.scope,skus=2, groups=1, sku_groups=2, supported_sku_groups=1, paths=1, covered_skus=2,
                          source_sha256=ag.hash_of([["X","digest-X"],["Y","digest-Y"]]))
        self.local = dict(facts="facts",review=".",edition="v1",packages="packages",parsed_package="parsed",target="test-target")
        self.parsed = self.root/"parsed"
        self.parsed.mkdir()
        uid = "p1"
        (self.parsed/"review.json").write_text(ag.canonical(dict(skus={s:dict(sku_node=u, result_sha256="digest-"+s,
            items={"S1":uid} if s=="X" else {}) for s,u in self.products.items()})))
        n = dict(kind="sku_parsed_selling_point", id=uid,data=dict(sku="X",id="S1",name="独立控温",
                 result_sha256="digest-X",evidence=[dict(ref="E4",excerpt="独立控温")]))
        (self.parsed/"nodes.jsonl").write_text(ag.canonical(n))
        edge = dict(evidence=[dict(relation="提炼自",ref="E4",excerpt="独立控温",evidence_id="descriptions:1:4")],
                    **{"from":uid})
        (self.parsed/"edges.jsonl").write_text(ag.canonical(edge))
        m = dict(scope=self.scope,publication="category",fact_manifest_hash=ag.hash_of(self.fm),
                 graph=cat["scope"]["category_code"].lower()+"-parsed-selling-points")
        p = Mock(root="parsed-root",by_id={uid:"pages/point"},proofs={"pages/point":["proof"]})
        for name, val in (("load_package",(cfg,self.fm,self.nodes,[])), ("dependency",(None,None,m,p,self.parsed))):
            mock = patch.object(ag,name,return_value=val)
            mock.start()
            self.addCleanup(mock.stop)
        self.save()

    def save(self):
        self.batch["files"] = {}
        for name,rows in ((ag.TABLE,self.groups),(ag.MEMBERS,self.members),(ag.PATHS,self.paths),(ag.ROSTER,self.members)):
            fp = self.root/name
            with fp.open("w",newline="") as stream:
                wr=csv.DictWriter(stream,fieldnames=list(rows[0]))
                wr.writeheader()
                wr.writerows(rows)
            self.batch["files"][name]=hashlib.sha256(fp.read_bytes()).hexdigest()
        for name in ag.OTHERS:
            (self.root/name).write_text("sample")
            self.batch["files"][name]=hashlib.sha256(b"sample").hexdigest()
        receipt=self.root/"核对.json"
        receipt.write_text(ag.canonical(self.batch))
        self.local["approved_review_sha256"]=hashlib.sha256(receipt.read_bytes()).hexdigest()
        self.binding.write_text(ag.canonical(self.local))

    def build(self):
        return ag.execute("build",self.config,self.binding)

    def test_full_build_replay_and_positioning_only(self):
        m=self.build()
        self.assertEqual(m["relation_counts"][ag.RAW],2)
        self.assertEqual(m["relation_counts"][ag.SUPPORT],1)
        self.assertEqual(ag.execute("build",self.config,self.binding,Path(m["package"])),m)
        self.assertEqual(self.build(),m)
        self.assertEqual(m["supported_sku_groups"],1)
        self.assertNotIn("Y",ag.read(Path(m["package"])/"review.json")["points"])

    def test_scope_review_digest_and_source_quote(self):
        self.batch["source_sha256"]="changed"
        self.save()
        with self.assertRaisesRegex(ValueError,"逐款解析"):
            self.build()
        self.batch["source_sha256"]=ag.hash_of([["X","digest-X"],["Y","digest-Y"]])
        self.paths[0]["厂家卖点引文"]="其他句子"
        self.save()
        with self.assertRaisesRegex(ValueError,"卖点引文"):
            self.build()
        (self.root/ag.TABLE).write_text("changed")
        with self.assertRaisesRegex(ValueError,"文件摘要"):
            self.build()

    def test_reject_cross_sku_and_inferred_support(self):
        self.paths[0].update(self.members[1])
        self.save()
        with self.assertRaises(KeyError):
            self.build()
        self.paths[0].update(self.members[0])
        self.members[1]["支撑状态"]="有直接卖点"
        self.save()
        with self.assertRaisesRegex(ValueError,"直接支撑"):
            self.build()

    def test_wrong_raw_role_and_row(self):
        self.members[1]["厂家客群原文"]="购买人群"
        self.save()
        with self.assertRaisesRegex(ValueError,"原文"):
            self.build()
        self.members[1]["厂家客群原文"]="鲜食家庭"
        self.nodes[-1]["kind"]="selling_point"
        self.save()
        with self.assertRaisesRegex(ValueError,"原文"):
            self.build()

    def test_live_queries_and_prewrite_dependency_check(self):
        _,_,_,p,d=ag.prepare(*ag.options(self.config,self.binding,"audience_graph"))
        audit=ag.read(d/"review.json")
        def adjacent(brain, projection, sources, direction):
            result={s:{} for s in sources}
            for (a,b,_),v in p.links.items():
                left,right=(a,b) if direction=="out" else (b,a)
                if left in result:
                    result[left][right]=json.loads(v)
            return result
        def documents(brain,projection,keys):
            return {k:dict(data=dict(model_name="型号",name="鲜食家庭")) for k in keys}
        with patch.object(ag,"adjacent",side_effect=adjacent), patch.object(ag,"pages",side_effect=documents):
            groups=ag.query(None,p,audit,code="F")
            self.assertEqual([len(r["direct_support"]) for r in groups],[1,0])
            for filters in (dict(sku="X",point="S1"),dict(sku="X",original="descriptions:1:3")):
                self.assertEqual(ag.query(None,p,audit,**filters)[0]["code"],"F")
            self.assertEqual(ag.query(None,p,audit,sku="Y",point="S1"),[])
        def deliver(action,cfg,m,p,target,after,before_verify):
            before_verify(None,None)
            return after(None,None,p)
        with patch.object(ag,"deliver",side_effect=deliver), patch.object(ag,"activate",return_value={"is_current":False}):
            with self.assertRaisesRegex(ValueError,"换版"):
                ag.execute("publish",self.config,self.binding)
        with patch.object(ag,"deliver",side_effect=deliver), patch.object(ag,"activate",return_value={"is_current":True}), \
             patch.object(ag,"check_directions",return_value=dict(out=6,**{"in":6})):
            self.assertEqual(ag.execute("verify",self.config,self.binding)["directions"]["out"],6)
