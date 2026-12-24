import unittest

from criterion_binding import catalogue_binding, check_binding


class CriterionBindingTests(unittest.TestCase):
    def setUp(self):
        self.rows = [dict(code="C1",name="去污",definition="洗后洁净",boundary="衣物"),
                     dict(code="C2",name="脱水",definition="脱去水分",boundary="脱水阶段")]
        self.catalogue = dict(project_id="p",category_code="WASHER",groups=self.rows)
        self.config = dict(criterion_rules={"C1":{}},criterion_binding=catalogue_binding(self.catalogue))

    def test_order_independent_but_meaning_and_scope_bound(self):
        check_binding(self.config,dict(self.catalogue,groups=self.rows[::-1]))
        for changed in (dict(self.catalogue,category_code="OTHER"),
                        dict(self.catalogue,groups=[dict(self.rows[0],name="脱水"),self.rows[1]])):
            with self.assertRaisesRegex(ValueError,"含义"):
                check_binding(self.config,changed)

    def test_unknown_code_missing_pin_and_unbound_generic(self):
        with self.assertRaisesRegex(ValueError,"不存在"):
            check_binding(dict(self.config,criterion_rules={"C9":{}}),self.catalogue)
        with self.assertRaisesRegex(ValueError,"版本"):
            check_binding(dict(decision_portfolio={"criterion_contexts":{"C1":{}}}),self.catalogue)
        check_binding({},self.catalogue)
        with self.assertRaisesRegex(ValueError,"唯一编码"):
            catalogue_binding(dict(self.catalogue,groups=self.rows*2))
