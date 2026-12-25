"""Anonymous decisions; a single weak opinion cannot veto a supported benefit."""
from unittest import TestCase
from unittest.mock import Mock

import purpose_use as subject


class UseTests(TestCase):
    def setUp(self):
        self.items = {str(i): dict(topic="T", packet=dict(原栏={"E2": "选配后扩展"}, 引文=["扩展"],
                                                        目的="扩展", 理由="动手组合"))
                      for i in range(6)}

    def test_review_and_local_failures(self):
        def ask(stage, instruction, data):
            if stage == "purpose_fit":
                return dict(different=[1])
            return dict(rows=[
                [1, "同", "配", "E2", "需要配套", ""], [2, "同", "单", "其他", "无效引用"],
                [3, "同", "单", "E2", "重复"], [3, "偏", "单", "E2", "重复"],
                [4, "偏", "单", "E2", "不同"], [5, "缺", "单", "E2", "部分"],
                [6, "同", "单", "E2", "适用"]])

        votes = subject.decide(self.items, ask, 1, {})
        self.assertEqual([row["status"] for row in votes.values()],
                         ["条件", "待核", "待核", "异用", "直接", "直接"])
        self.assertEqual(subject.decide(self.items, None, 1, votes), votes)

    def test_omissions_timeout_and_oversized_context(self):
        for response in [Mock(return_value=None), Mock(side_effect=TimeoutError)]:
            results = subject.decide(self.items, response, 2, {})
            self.assertEqual({v["status"] for v in results.values()}, {"待核"})
        self.items["0"]["packet"]["理由"] = "长" * 32000
        self.assertEqual(len(list(subject.batches(self.items))), 2)
        self.assertEqual(subject.decide({"0": self.items["0"]}, None, 1, {})["0"]["status"], "待核")
