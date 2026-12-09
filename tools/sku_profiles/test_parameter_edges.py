import unittest

from parameter_edges import check_parameter_edges


class ParameterEdgeTests(unittest.TestCase):
    def test_only_evidenced_selling_point_can_bind_a_parameter(self):
        valid=dict(relation="关联本款参数", **{"from":"S1","to":"P.capacity","evidence":["E1","P.capacity"]})
        base=dict(items=[dict(id="S1",dimension="卖点"),dict(id="C1",dimension="关注点")],
                  parameters={"P.capacity":{}},source_slots={"E1":{}})
        check_parameter_edges(dict(base,relations=[valid,{"from":"C1","to":"S1","relation":"由卖点回应"}]))
        for change in ({"from":"C1"},{"to":"P.wrong"},{"evidence":["E1"]},
                       {"evidence":["P.capacity","E2"]},{"relation":"S→P.字段"}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError,"参数关系"):
                check_parameter_edges(dict(base,relations=[dict(valid,**change)]))
