import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from semantic import analyze, canonical_evidence, dimension_catalogue


class SemanticTests(unittest.TestCase):
    def test_each_dimension_retries_truncation_and_keeps_its_own_checkpoint(self):
        group = dict(name="洁净度",definition="洗净污渍",boundary="分开判断护理")
        response = dict(groups=[group,dict(group,name="护理效果")])
        with TemporaryDirectory() as folder, patch("semantic.deepseek",side_effect=[ValueError("truncated"),response,response]) as model:
            root = Path(folder)
            args = (root,"criteria",[["污渍",[2,"去污"]]],{},"规则",{})
            result = dimension_catalogue(*args)
            self.assertEqual(result[0]["code"],"CR01")
            self.assertEqual(dimension_catalogue(*args),result)
            self.assertEqual(model.call_count,2)
            other = dimension_catalogue(root,"tasks",args[2],{},"规则",{})
            self.assertEqual(other[0]["code"],"TA01")
            self.assertEqual(model.call_count,3)

    def test_only_a_unique_direct_evidence_identifier_can_be_normalized(self):
        self.assertEqual(canonical_evidence("Q1/C2/S8",{"S8":None}),"S8")
        self.assertEqual(canonical_evidence("S4",{"Q1/C1/S4":None}),"Q1/C1/S4")
        self.assertIsNone(canonical_evidence("S4",{"Q1/C1/S4":None,"Q2/C3/S4":None}))

    def test_partial_results_are_retained_and_outside_evidence_is_retried(self):
        sections = {"criteria": {
            "Q1/C1/1": ["分类", "分开存放", ["可拆格"], [], {"S1":"可拆格"}],
            "Q1/C2/2": ["温度", "保持稳定", ["智能控温"], [], {"S2":"智能控温"}],
        }}
        catalog = {"criteria":[{"code":"CR01"},{"code":"CR02"}]}
        with patch("semantic.deepseek",side_effect=[
            {"assignments":[["R001",{"CR01":["S1"]},"支持分区"],["R002",{"CR02":["S9"]},"错误引用"]]},
            {"assignments":[["R002",{"CR02":["S2"]},"直接控温"]]},
        ]) as provider:
            output = analyze(sections,{},catalog,{})
        self.assertEqual(output["criteria"]["Q1/C1/1"],[{"CR01":["S1"]},"支持分区"])
        self.assertEqual(output["criteria"]["Q1/C2/2"],[{"CR02":["S2"]},"直接控温"])
        self.assertIn('"id":"R002"',provider.call_args.args[0])
        self.assertNotIn('"id":"R001"',provider.call_args.args[0])

    def test_unlinked_task_can_retain_a_classification_without_inventing_a_link(self):
        source = {"tasks":{"T1":["分区保存","分开存放",["分区"],[],{}]}}
        with patch("semantic.deepseek",return_value={"assignments":[["R001",{"TA01":["S1"]},"任务内容一致"]]}):
            result = analyze(source,{}, {"tasks":[{"code":"TA01"}]},{})
        self.assertEqual(result["tasks"]["T1"][0],{"TA01":[]})
