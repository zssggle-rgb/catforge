import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from market_coverage import choose_fields, review_uncovered


class CoverageTests(unittest.TestCase):
    def test_singles_recover_real_members_not_a_cross_question_conjunction(self):
        def records(skus):
            return {(s, "Q1"): [dict(sku=s, qid="Q1", question="如何节省空间", core=True,
                    standard="尺寸", adopted=[dict(name="薄机身")])] for s in skus}
        records_by_code = {"a":records(["1","2","3"]), "b":records(["1","4"])}
        groups = [dict(code=c,name=c,definition="有本市场直接依据") for c in records_by_code]
        out = choose_fields([dict(name="组合",needs=["a","b"])],groups,records_by_code,2)
        self.assertEqual([f["needs"] for f in out], [["a"],["b"]])
        self.assertIn(out[0]["evidence"]["sku"], ["1","2","3"])

    def test_review_retains_actual_source_and_rejects_outside_field(self):
        row = {"问题编号":"Q1", "题内序号":1, "关注点编号":"C1", "卖点编号":"S1", "选择标准":"厚度",
               "直接卖点":"柜内安装", "角色":"核心选购因素", "购买问题":"能否平嵌", "原文依据":"line1",
               "条件归属":""}
        doc = dict(sku="x",items=[dict(id="S1",dimension="卖点",evidence=[dict(ref="E1",excerpt="可平嵌")])],
                   source_slots={"E1":dict(evidence_id="line1")})
        fields = [dict(code="F",name="嵌入",outcome="柜内安装")]
        with tempfile.TemporaryDirectory() as folder:
            ask = Mock(return_value=dict(paths=[dict(ref="1",field="other",reason="越界")]))
            with self.assertRaisesRegex(ValueError,"原文和市场"):
                review_uncovered([row],fields,doc,{},ask,Path(folder))
            ask.return_value = dict(paths=[dict(ref="1",field="F",reason="原文说明可平嵌")])
            result = review_uncovered([row],fields,doc,{},ask,Path(folder))
            self.assertIn("JSON", ask.call_args.args[0])
            self.assertEqual((result[0]["evidence_id"], result[0]["point"]), ("line1","S1"))
            self.assertEqual(review_uncovered([dict(row,条件归属="F")],fields,doc,{},ask,Path(folder)), [])
