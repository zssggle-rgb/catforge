import unittest

from business_names import repair_names, validate_names


class NameTests(unittest.TestCase):
    def test_label_repair_requires_the_original_evidence_and_preserves_question(self):
        q={"编号":"Q1","因素名称":"Q1","购买问题":"是否能将衣物分开洗","本款角色":"核心选购因素",
           "角色依据":[{"原文":"独立双筒，衣物分开洗"}],"选择标准":[{"选择标准":"能否分区"}]}
        doc={"category_code":"any","model":"a","items":[],"购买决策因素画像":{"购买问题":[q]}}
        with self.assertRaisesRegex(ValueError,"可核对的引文"):
            repair_names(doc,[],lambda _:{"Q1":["分区能力","品牌市占率"]})
        self.assertEqual(q["因素名称"],"Q1")
        change=repair_names(doc,[],lambda _:{"Q1":["衣物分区洗","衣物分开洗"]})
        self.assertEqual(q["购买问题"],"是否能将衣物分开洗")
        self.assertEqual((change["Q1"]["before"],q["因素名称"]),("Q1","衣物分区洗"))
        self.assertEqual(repair_names(doc,[],lambda _:self.fail("重复调用")), {})
    def test_display_label_is_not_a_question_id(self):
        q = {"编号": "Q1", "因素名称": "Q2"}
        doc = {"购买决策因素画像": {"购买问题": [q]}, "items": []}
        with self.assertRaisesRegex(ValueError, "业务名称"):
            validate_names(doc)
        q["因素名称"] = "分类洗护"
        validate_names(doc)

    def test_term_must_refer_to_its_object_in_the_actual_source(self):
        item = dict(id="T2", name="使房间通风", evidence=[dict(excerpt="机内循环")])
        bounds = [dict(names=["使房间通风"], source_pattern="(房间|室内)通风")]
        with self.assertRaisesRegex(ValueError, "原文依据"):
            validate_names({"items": [item]}, bounds)
        item["evidence"][0]["excerpt"] = "改善室内通风"
        validate_names({"items": [item]}, bounds)
