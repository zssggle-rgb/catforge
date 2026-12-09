import unittest

from parameter_edges import check_parameter_edges
from repair_candidates import retain_supported_candidates


class ParameterEdgeTests(unittest.TestCase):
    def test_repair_retains_audit_gap_without_assigning_a_different_selling_point(self):
        answer=dict(items=[["S1","卖点","原文","明","主","E1.1",""],["C1","标准","原文","明","主","E1.1",""]],
                    relations=[["C1","关联本款参数","P.capacity","E1.1 P.capacity"],
                               ["S1","S→P.字段","P.capacity","E1.1 P.capacity"],
                               ["C1","由卖点回应","S1","E1.1"]],questions=[],drivers=[])
        checked=retain_supported_candidates(answer,'\n本款输入：\n{"参数":{"P.capacity":10}}')
        self.assertEqual(checked["relations"],[["S1","关联本款参数","P.capacity","E1.1 P.capacity"],
                                               ["C1","由卖点回应","S1","E1.1"]])
        self.assertIn("E1.1 P.capacity",checked["notes"]["参数引用待核 C1/P.capacity"])

    def test_only_evidenced_selling_point_can_bind_a_parameter(self):
        valid=dict(relation="关联本款参数", **{"from":"S1","to":"P.capacity","evidence":["E1","P.capacity"]})
        base=dict(items=[dict(id="S1",dimension="卖点"),dict(id="C1",dimension="关注点")],
                  parameters={"P.capacity":{}},source_slots={"E1":{}})
        check_parameter_edges(dict(base,relations=[valid,{"from":"C1","to":"S1","relation":"由卖点回应"}]))
        for change in ({"from":"C1"},{"to":"P.wrong"},{"evidence":["E1"]},
                       {"evidence":["P.capacity","E2"]},{"relation":"S→P.字段"}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError,"参数关系"):
                check_parameter_edges(dict(base,relations=[dict(valid,**change)]))
