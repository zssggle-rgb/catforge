import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from semantic import analyze, canonical_evidence, catalogues, dimension_catalogue


class SemanticTests(unittest.TestCase):
    def test_core_standard_sample_keeps_cited_claim_and_counts_distinct_skus(self):
        standard = {"关注点":"C1","选择标准":"分开洗","直接回应":["S1"]}
        q = {"本款角色":"核心选购因素","购买问题":"内衣如何单独洗","选择标准":[standard,standard]}
        point = dict(id="S1",name="独立筒",dimension="卖点",statement="分开洗",evidence=[dict(excerpt="独立小筒洗")])
        data = {"sku":"A","购买决策因素画像":{"购买问题":[q]},"items":[point,
                dict(id="C1",name="分类能力",dimension="关注点",statement="独立洗涤")]}
        with TemporaryDirectory() as folder, patch("semantic.dimension_catalogue",return_value=[]) as propose:
            root = Path(folder)
            raw = root/"sample.json"
            raw.write_text(json.dumps(data))
            (root/"research.json").write_text(json.dumps(dict(market_segments=[],knowledge=[],decisions=[])))
            catalogues(root,dict(research="research.json",scheduling={"max_workers":1}),[raw],{},
                       dict(categories=[dict(name="分区洗",definition="衣物分开清洗",boundary="独立筒")]))
            context = next(c.args[3] for c in propose.call_args_list if c.args[1]=="criteria")
            self.assertEqual(context["core_standards"][0]["skus"], 1)
            self.assertEqual(context["core_standards"][0]["example"]["source"], "独立小筒洗")
            self.assertEqual(context["approved_benefits"][0]["name"], "分区洗")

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
