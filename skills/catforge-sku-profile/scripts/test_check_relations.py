"""通用品类关系和两步交接的回归用例。"""

import contextlib
import copy
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from check_relations import check, main


class RelationChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.detail = self.root / "detail.json"
        self.profile = self.root / "profile.json"
        ids = {"criterion": "关注点", "other": "关注点", "one": "卖点", "two": "卖点",
               "base": "卖点", "task": "任务", "place": "场景"}
        self.data = {
            "sku": "sample", "model": "model", "category_code": "sample", "project_id": "unit",
            "fact_snapshot": "snap", "parameters": {},
            "source_slots": {"raw": {"title": "", "description": "原句"}},
            "items": [{"id": key, "dimension": kind, "evidence": [{"ref": "raw", "excerpt": "原句"}]}
                      for key, kind in ids.items()],
            "relations": [{"from": start, "to": end, "relation": rel, "scope": "原文描述的适用范围",
                           "evidence": ["raw"]} for start, rel, end in [
                               ("criterion", "由卖点回应", "one"), ("criterion", "由卖点回应", "two"),
                               ("other", "由卖点回应", "base"), ("place", "对应关注点", "criterion")]]}
        self.c = {"原生关注点": "criterion", "改变取舍的场景": ["place"], "回应": [
            {"编号": "offer", "依据作用": "直接回应", "卖点明细": ["one", "two"]},
            {"编号": "offer", "依据作用": "比较条件", "卖点明细": ["base"], "条件依据": ["raw"]}]}
        self.output = {"SKU": "sample", "category_code": "sample", "project_id": "unit",
                       "审阅依据": {"事实快照": "snap"}, "明细": {},
                       "产品定义画像": {"本款价值主张": [{"编号": "offer", "卖点明细": ["one", "two", "base"]}],
                                    "支撑与配套卖点": []},
                       "购买决策因素画像": {"客户需求": [{"编号": "need", "使用场景": ["place"],
                                                 "用户任务": ["task"], "购买选择标准": [self.c]}]}}

    def save(self):
        self.detail.write_text(json.dumps(self.data))
        self.output["明细"]["SHA256"] = hashlib.sha256(self.detail.read_bytes()).hexdigest()
        self.profile.write_text(json.dumps(self.output))

    def test_two_stages_and_cli(self):
        self.save()
        self.assertEqual(check(self.detail)["已直连关注点"], 2)
        with contextlib.redirect_stdout(io.StringIO()) as result:
            main([str(self.detail), "--profile", str(self.profile)])
        self.assertTrue(json.loads(result.getvalue())["已核对画像"])

    def test_partial_direct_loss_even_if_criterion_still_has_an_answer(self):
        del self.data["relations"][1]
        self.save()
        with self.assertRaisesRegex(ValueError, "criterion → two"):
            check(self.detail, self.profile)

    def test_premise_cannot_substitute_for_direct_evidence(self):
        self.c["回应"][1]["依据作用"] = "直接回应"
        self.save()
        with self.assertRaisesRegex(ValueError, "criterion → base"):
            check(self.detail, self.profile)

    def test_missing_evidence_and_scope(self):
        for field in ("evidence", "scope"):
            with self.subTest(field=field):
                data = self.data["relations"][0]
                previous = data[field]
                data[field] = [] if field == "evidence" else ""
                self.save()
                with self.assertRaises(ValueError):
                    check(self.detail)
                data[field] = previous
        self.c["回应"][1]["条件依据"] = ["unknown"]
        self.save()
        with self.assertRaisesRegex(ValueError, "比较条件"):
            check(self.detail, self.profile)

    def test_context_needs_its_own_direct_reference(self):
        self.data["relations"].pop()
        self.save()
        with self.assertRaisesRegex(ValueError, "场景直连"):
            check(self.detail, self.profile)

    def test_unanswered_requires_attributed_gap(self):
        self.data["relations"].pop(2)
        self.save()
        with self.assertRaisesRegex(ValueError, "other"):
            check(self.detail)
        self.data["items"][1]["未关联原因"] = "人群原文明确提及，整款卖点未说明如何回应。"
        self.save()
        self.assertEqual(check(self.detail)["只有原文关切而缺本款回应"], ["other"])

    def test_previous_pair_may_change_with_evidence(self):
        old = self.root / "old.json"
        old.write_text(json.dumps(self.data))
        self.data["relations"].pop(1)
        self.save()
        with self.assertRaisesRegex(ValueError, "旧直连 criterion → two"):
            check(self.detail, previous_path=old)
        self.data["relation_changes"] = [{"from": "criterion", "to": "two", "reason": "依据归属修订",
                                          "evidence": ["raw"]}]
        self.save()
        self.assertEqual(check(self.detail, previous_path=old)["对照版本中有据撤销的直连"], 1)

    def test_wrong_input_or_reference(self):
        self.save()
        self.detail.write_bytes(self.detail.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "摘要"):
            check(self.detail, self.profile)
        self.output["SKU"] = "unrelated"
        self.save()
        with self.assertRaisesRegex(ValueError, "SKU"):
            check(self.detail, self.profile)
        self.data["items"].append(copy.deepcopy(self.data["items"][0]))
        self.save()
        with self.assertRaisesRegex(ValueError, "重复编号"):
            check(self.detail)

    def test_wrong_type_or_broken_excerpt(self):
        self.data["relations"][0]["to"] = "task"
        self.save()
        with self.assertRaisesRegex(ValueError, "类型"):
            check(self.detail)
        self.data["items"][0]["evidence"][0]["excerpt"] = "找不到"
        self.save()
        with self.assertRaisesRegex(ValueError, "引文"):
            check(self.detail)
