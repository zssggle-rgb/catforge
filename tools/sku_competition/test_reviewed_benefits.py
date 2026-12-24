import unittest
from types import SimpleNamespace
from tools.sku_competition.matching import Reason
from tools.sku_competition.offers import attach_reviewed_benefits


class ReviewedBenefitTests(unittest.TestCase):
    def test_same_source_and_object_recover_priority_and_keep_support_separate(self):
        phrase = "衣物除螨"
        scope = {"衣物除菌或除螨":{"衣物除螨":"除螨","衣物除菌":"除菌"}}
        def point(sid, name):
            return dict(id=sid,dimension="卖点",name=name,evidence=[dict(ref="E1",excerpt=phrase)])
        doc = dict(source_slots={"E1":dict(evidence_id="row",title=phrase)},
                   items=[point("S1","除螨"),point("S2","衣物除菌")])
        row = dict(通用卖点="衣物除菌或除螨", 编码="B", 原文编号="E1",证据原句=phrase,
                   原表证据="row", 字段="原文标题",起点="0")
        labels = {}
        product = SimpleNamespace(by_code={"C":[Reason("Q2",1,"健康洗","如何洗净","C","S1","除螨",
            "row",phrase,"除螨",frozenset(),frozenset(),frozenset(),frozenset(),False)]})
        attach_reviewed_benefits(product,doc,[row],scope,labels)
        item, = product.by_code["C"]
        self.assertEqual((item.benefit_id,item.priority,item.question),("B/衣物除螨",1,"Q2"))
        self.assertEqual(labels, {"B/衣物除螨":"衣物除螨"})
        product.by_code.clear()
        attach_reviewed_benefits(product,doc,[row],scope,labels)
        extra, = product.by_code[""]
        self.assertEqual((extra.point,extra.priority,extra.from_claim_review),("S1",0,True))
        with self.assertRaises(ValueError):
            attach_reviewed_benefits(product,doc,[dict(row,起点=1)],scope,labels)
