import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import common as c
import lookup
from publish import canonical, hash_of


class CommonGraphTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config, self.binding = self.root / "profile.json", self.root / "binding.json"
        fc = c.ROOT / "configs/fact-graph/refrigerator.json"
        self.cfg, _ = c.load_config(fc)
        self.scope = dict(project_id=self.cfg["project_id"], category_code=self.cfg["category"]["code"],
                          category_name="冰箱")
        category = dict(scope=self.scope, fact_config=str(fc), industry_graph="industry.json")
        (self.root / "category.json").write_text(canonical(category))
        (self.root / "industry.json").write_text(canonical(dict(graph_code="{category_code}-industry",
            graph_name="{category_name}知识", link_source="industry")))
        self.config.write_text(canonical(dict(self.scope, category_research_config=str(self.root/"category.json"),
            common_claim_graph=str(c.ROOT/"configs/sku-profile/common-claim-graph.json"), parsed_graph="parsed.json")))
        self.fm = dict(category=self.scope["category_code"], batch_key="facts-v1")
        self.nodes = []

        def node(kind, key, **data):
            self.nodes.append(dict(id=kind+"-"+hash_of(key), key=key, kind=kind, data=data, title=kind))

        node("category", ["cat"])
        node("sku", ["X"], model_code="X", model_name="XY")
        self.table = [dict(编码="K", 通用卖点="保鲜", 定义="延长保鲜时间", 代表例子="保持新鲜", 易混反例="大容量",
                           反例所属="容量", 关联原文数="2", SKU数="1")]
        self.slots, self.links = [], []
        for slot in (4, 5, 6):
            raw = "保持新鲜" if slot != 6 else "认证"
            node("selling_point", ["X", slot], model_code="X", row_id=7, slot=slot,
                 source_table="p.claim", title="栏目", description=" " + raw)
            source = dict(SKU="X", 型号="XY", 品牌="牌", 原文标题="栏目", 原JSON摘要="sha", 原表证据=f"claim:7:{slot}", 粗组="G")
            self.slots.append(dict(source, 条目=f"E{slot}", 原文说明=raw, 槽位=str(slot), 归入项数=int(slot!=6),
                                   候选编码="K" if slot!=6 else "", 状态="有原文关联" if slot!=6 else "品牌或认证背景"))
            if slot != 6:
                self.links.append(dict(source, 原文编号=f"E{slot}", 字段="原文说明", 起点=0, 证据原句=raw,
                                  编码="K", 通用卖点="保鲜", 判据="承诺保持新鲜", 判定方式="逐条复核", 证据等级="原文"))
        self.receipt = dict(self.scope, snapshot="facts-v1", version="review-v1", categories=1, slots=3, skus=1,
                            links=2, unlinked=1, statuses={"有原文关联":2, "品牌或认证背景":1})
        self.local = dict(review=".", packages="packages", facts="facts", edition="edition", target="target")
        self.save()
        fake = patch.object(c, "load_package", return_value=(self.cfg,self.fm,self.nodes,[]))
        fake.start()
        self.addCleanup(fake.stop)

    def save(self):
        self.receipt["files"] = {}
        for name, rows in ((c.TABLE,self.table), (c.LINKS,self.links), (c.SLOTS,self.slots), ("粗组去向.csv",[{"组":"G"}])):
            path = self.root/name
            with path.open("w", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=rows[0].keys())
                writer.writeheader()
                writer.writerows(rows)
            self.receipt["files"][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        path = self.root/"核对.json"
        path.write_text(canonical(self.receipt))
        self.local["approved_review_sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        self.binding.write_text(canonical(self.local))

    def build(self):
        return c.execute("build", self.config, self.binding)

    def test_replay_and_sku_dedup(self):
        m = self.build()
        self.assertEqual(m["relation_counts"][c.EXPRESSES], 2)
        self.assertEqual(m["relation_counts"][c.HAS], 1)
        self.assertEqual(self.build(), m)
        path = Path(m["package"])
        self.assertEqual(c.execute("build",self.config,self.binding,path), m)
        edges = [json.loads(line) for line in (path/"edges.jsonl").read_text().splitlines()]
        ev = next(e["evidence"][0] for e in edges if e["evidence"][0]["relation"] == c.EXPRESSES)
        self.assertEqual(ev["start"], 1)
        self.table[0]["定义"] += "修订"
        self.save()
        with self.assertRaisesRegex(ValueError,"Version already exists"):
            self.build()

    def test_reject_unapproved_and_damaged_inputs(self):
        self.binding.write_text(canonical(dict(self.local,approved_review_sha256="wrong")))
        with self.assertRaisesRegex(ValueError,"审定"):
            self.build()
        self.save()
        (self.root/c.LINKS).write_text("changed")
        with self.assertRaisesRegex(ValueError,"文件摘要"):
            self.build()

    def test_reject_bad_quote_scope_and_missing_slot(self):
        self.links[0]["起点"]=2
        self.save()
        with self.assertRaisesRegex(ValueError,"原句"):
            self.build()
        self.links[0]["起点"]=0
        self.receipt["snapshot"]="other"
        self.save()
        with self.assertRaisesRegex(ValueError,"快照"):
            self.build()
        self.receipt["snapshot"]="facts-v1"
        self.slots.pop()
        self.save()
        with self.assertRaisesRegex(ValueError,"覆盖"):
            self.build()

    def test_declared_counts_and_zero_status(self):
        self.table[0]["SKU数"]="2"
        self.save()
        with self.assertRaisesRegex(ValueError,"计数"):
            self.build()
        self.table[0]["SKU数"]="1"
        self.slots[-1]["候选编码"]="K"
        self.save()
        with self.assertRaisesRegex(ValueError,"处置"):
            self.build()

    def test_consecutive_release_changes(self):
        old=self.build()
        self.local.update(edition="v2", previous=old["batch_key"])
        self.links.pop()
        self.slots[1].update(候选编码="", 归入项数=0, 状态="购买利益待判")
        self.table[0]["关联原文数"]="1"
        self.receipt.update(links=1,unlinked=2,statuses={"有原文关联":1,"购买利益待判":1,"品牌或认证背景":1})
        self.save()
        changes=self.build()["changes"]
        self.assertEqual(changes, dict(added_codes=[],removed_codes=[],added_original_links=0,removed_original_links=1))

    def test_review_pin_archive(self):
        root = self.root/"packages"/"review-inputs"
        digest = self.local["approved_review_sha256"]
        target = c.pin_review(self.root, digest, root)
        self.build()
        self.assertEqual(target, root/digest)
        self.assertEqual({p.name for p in target.iterdir()},
                         {c.TABLE,c.LINKS,c.SLOTS,"粗组去向.csv","核对.json"})
        self.assertEqual(c.load_review(target,digest)[0]["version"],self.receipt["version"])
        self.table[0]["定义"] += "修订"
        self.save()
        self.assertEqual(c.pin_review(self.root, digest, root), target)
        self.assertEqual(c.load_review(target,digest)[0]["version"],"review-v1")
        with self.assertRaisesRegex(ValueError,"Version already exists"):
            self.build()
        (target/c.LINKS).write_text("changed")
        with self.assertRaisesRegex(ValueError,"文件摘要"):
            c.pin_review(self.root, digest, root)

    def test_real_page_reader_and_evidence_guard(self):
        _,_,_,p,_=c.prepare(*c.options(self.config,self.binding))
        node=c.read(Path(self.build()["package"])/"review.json")["codes"]["K"]
        slug=p.by_id[node]
        body=p.pages[slug]["content"].split("---\n\n")[-1]
        brain=Mock()
        brain.sql.return_value=canonical([slug,body])
        self.assertEqual(lookup.pages(brain,p,[slug])[slug]["data"]["code"],"K")
        brain.sql.return_value=canonical([slug,body+"different"])
        with self.assertRaisesRegex(ValueError,"摘要"):
            lookup.pages(brain,p,[slug])
        with patch.object(lookup,"neighbours",return_value={}):
            with self.assertRaisesRegex(ValueError,"关联数"):
                lookup.adjacent(brain,p,[slug],"in")

    def test_same_slot_retains_parameters_on_their_own_claim(self):
        original="source"
        incoming={original: {s:{"evidence":[{"relation":"提炼自","excerpt":s}]} for s in ("one","two")}}
        outgoing={s:{original:e} for s,e in incoming[original].items()}
        outgoing["one"]["param"]={"evidence":[{"relation":"关联本款参数","field":"function_enabled","raw":"是"}]}
        items={s:{"data":{"id":s,"name":s,"sku":"X"}} for s in outgoing}
        with patch.object(lookup,"adjacent",side_effect=[incoming,outgoing]), patch.object(lookup,"pages",return_value=items):
            result=lookup.same_slot(None,None,{original:{"sku":"X"}})[original]
        self.assertEqual([len(r["parameters"]) for r in result],[1,0])

    def test_industry_mapping(self):
        cat,opt = c.options(self.config,self.binding)
        facts=c.Facts(self.cfg,self.fm,self.nodes)
        g=c.Graph(dict(self.scope,snapshot="facts-v1"),"图",facts,"1")
        opt["knowledge"]=self.root/"mapping"
        opt["knowledge"].write_text(canonical(dict(self.scope,links={"K":[["function","控温","保鲜场景"]]})))
        directory=self.root/"industry"
        directory.mkdir()
        (directory/"nodes.jsonl").write_text(canonical(dict(id="kid",kind="function",title="控温")))
        manifest=dict(scope=g.scope,fact_manifest_hash="f",batch_key="i")
        proj=Mock(by_id={"kid":"notes/k"},proofs={"notes/k":["proof"]})
        with patch.object(c,"dependency",return_value=(None,None,manifest,proj,directory)):
            summary=c.attach_knowledge(g,{"K":"uid"},cat,opt,self.cfg,"f")
            self.assertIn("industry_manifest_hash",summary)
            self.assertIn(("uid","kid"),g.edges)
            with self.assertRaisesRegex(ValueError,"事实包"):
                c.attach_knowledge(g,{"K":"uid"},cat,opt,self.cfg,"other")

    def test_query_scope_and_full_bidirectional_check(self):
        cat,opt = c.options(self.config,self.binding)
        _,cfg,m,p,d = c.prepare(cat,opt)
        audit=c.read(d/"review.json")
        point=p.by_id[audit["codes"]["K"]]
        def neighbours(brain, projection, endpoints, direction):
            result={}
            for (a,b,_),v in projection.links.items():
                first,second=(a,b) if direction=="out" else (b,a)
                if first in endpoints:
                    result.setdefault(first,{})[second]=json.loads(v)
            return result
        with patch.object(lookup,"neighbours",side_effect=neighbours), patch.object(lookup,"pages",
                side_effect=lambda brain,proj,keys:{k:{"data":{"code":"K"} if k==point else {"model_code":"X"}} for k in keys}):
            self.assertEqual(lookup.check_directions(None,p),{"in":len(p.links),"out":len(p.links)})
            r=lookup.lookup(None,None,p,cat,opt,cfg,m,d,None,"K")
            self.assertEqual(r["skus"]["K"],["X"])
            self.assertEqual(len(r["originals"]),2)
            z=lookup.lookup(None,None,p,cat,opt,cfg,m,d,"X",None,"E6")
            self.assertEqual(z["originals"][0]["expressions"],{})
            self.assertIsNone(z["originals"][0]["same_slot_parsed"])
        with patch.object(lookup,"neighbours",return_value={}):
            with self.assertRaisesRegex(ValueError,"未覆盖"):
                lookup.check_directions(None,p)

    def test_label_does_not_imply_lower_consumption(self):
        import re
        rules=c.read(c.ROOT/"configs/sku-profile/common-selling-points/air-conditioner.json")
        pattern=next(d["pattern"] for d in rules["categories"] if d["code"]=="A18")
        self.assertIsNone(re.search(pattern,"搭配绿叶省电标，自然融入家居环境。"))
        self.assertIsNotNone(re.search(pattern,"搭配节能标志，运行时降低耗电量。"))
