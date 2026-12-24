import unittest

from repair_candidates import retain_supported_candidates


class RepairCandidatesTests(unittest.TestCase):
    def test_retains_evidence_and_only_keeps_context_within_its_question(self):
        answer = dict(items=[
            ["S1", "分区", "分开放置", "明", "主", "E1.1", "K1 UNKNOWN"],
            ["U1", "集中备餐", "需分类保存", "归", "主", "E2.1", ""],
            ["U2", "厨房", "未说明改变取舍", "归", "配", "E3.1", ""],
        ], groups=[["主", "分类", "S1"]], relations=[
            ["A1", "明确使用情境", "U1 U2", "E3.1"],
            ["U1", "对应任务", "T1", "E2.1"],
        ], questions=[["分类", "核心选购因素", "E1.1", "怎么分类", "A1", "U1 U2", "T1", [
            ["C1", "分区", "S1", "", "无附加条件"],
            ["C2", "温度", "", "", "暂缺依据"],
        ]]], drivers=[
            ["Q1", "C1", "M1", "A1 U2 T1", "差异", "指标", "选择条件", "E1.1", "E2.1"],
            ["Q1", "C2", "M1", "A1 T1", "差异", "指标", "选择条件", "E1.1", "E2.1"],
        ])
        retained = retain_supported_candidates(answer, '\n本款输入：\n{"行业知识":{"K1":[]}}')
        self.assertEqual(retained["items"][0][5:], ["E1.1", "K1"])
        self.assertEqual(retained["questions"][0][5], "U1")
        self.assertEqual(retained["relations"][0][2], "U1")
        self.assertEqual([d[3] for d in retained["drivers"]], ["A1 T1"])
        self.assertIn("场景证据待核 Q1/U2", retained["notes"])
        self.assertIn("候选价值驱动待核 Q1/C2", retained["notes"])

    def test_a_disputed_role_is_resolved_from_supplied_evidence(self):
        answer = dict(items=[
            ["S1", "塑料置物格", "按需隔离", "明", "主", "E1.1", ""],
            ["T1", "分类", "分开存放", "归", "主", "E1.1", ""],
        ], groups=[["主", "分类", "S1"]], relations=[],drivers=[],questions=[
            ["分类", "核心选购因素", "E1.1", "怎么分类", "", "", "T1", [["C1", "操作步骤", "S1", "S1@T1", "无附加条件"]]],
        ])
        def review(cases):
            self.assertEqual(cases["Q1/1/S1"]["evidence"],["置物格可拆卸"])
            return {"Q1/1/S1":"condition"}
        retained = retain_supported_candidates(answer,'\n本款输入：\n{"原句":{"E1.1":"置物格可拆卸"}}',review)
        self.assertEqual(retained["questions"][0][7][0][2:4],["","S1@T1"])
