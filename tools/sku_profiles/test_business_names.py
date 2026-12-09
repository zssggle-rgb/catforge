import unittest

from business_names import validate_names


class NameTests(unittest.TestCase):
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
