import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from market_coverage import balance_markets, choose_fields, portfolio_score, review_uncovered


def records(skus):
    return {(s, "Q1"): [dict(sku=s, qid="Q1", question="如何节省空间", core=True,
                            standard="尺寸", adopted=[dict(name="薄机身")])] for s in skus}


class CoverageTests(unittest.TestCase):
    def test_singles_recover_real_members_not_a_cross_question_conjunction(self):
        records_by_code = {"a":records(["1","2","3"]), "b":records(["1","4"])}
        groups = [dict(code=c,name=c,definition="有本市场直接依据") for c in records_by_code]
        out = choose_fields([dict(name="组合",needs=["a","b"])],groups,records_by_code,2)
        self.assertEqual([f["needs"] for f in out], [["a"],["b"]])
        self.assertIn(out[0]["evidence"]["sku"], ["1","2","3"])

    def test_shift_field_to_market_with_uncovered_skus(self):
        left = {"a":records(["1", "2"]), "b":records(["2"])}
        right = {"a":records(["3"]), "c":records(["4"])}
        groups = [dict(code=code, name=code, definition="市场有据可查") for code in ("a", "b", "c")]
        portfolios = balance_markets([([], left, 2), ([], right, 1)], groups, 3)
        self.assertEqual([len(fields) for fields in portfolios], [1, 2])
        self.assertEqual([portfolio_score(fields, pool)[0] for fields, pool in zip(portfolios, (left, right))], [2, 2])

    def test_exchange_overlapping_theme_to_recover_coverage(self):
        pool = {"a":records(range(1, 7)), "b":records((1, 2, 3, 7, 8)),
                "c":records((4, 5, 6, 9, 10))}
        groups = [dict(code=code, name=code, definition="市场有据可查") for code in pool]
        fields, = balance_markets([([], pool, 2)], groups, 2)
        self.assertEqual(portfolio_score(fields, pool)[0], 10)

    def test_feedback_gives_priority_to_a_previously_uncovered_sku(self):
        pool = {"a":records(["common-1","common-2"]), "b":records(["missed"])}
        groups = [dict(code=code, name=code, definition="原文直接支撑") for code in pool]
        fields, = balance_markets([([], pool, 1)], groups, 1, {"missed"})
        self.assertEqual(fields[0]["needs"], ["b"])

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
            ask.side_effect = [dict(paths=[dict(ref="1",field="F",reason="原文说明可平嵌")]), dict(accepted=["1"])]
            result = review_uncovered([row],fields,doc,{},ask,Path(folder))
            self.assertTrue(all("JSON" in call.args[0] for call in ask.call_args_list[1:]))
            self.assertEqual((result[0]["evidence_id"], result[0]["point"]), ("line1","S1"))
            self.assertEqual(review_uncovered([dict(row,条件归属="F")],fields,doc,{},ask,Path(folder)), [])
