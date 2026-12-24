import unittest
from unittest.mock import Mock, patch

from semantic_repair import revise, targets
from profile_quality import generate_without_disputed_slots, include_repeated_slots, profile_targets


class SemanticRepairTests(unittest.TestCase):
    def test_new_evidence_cannot_cross_item_scope(self):
        sections = {"tasks":{"T1":["接收直播", "看直播", ["接收地面电视"], [], {"S1":"地面电视"}]}}
        catalog = {"tasks":[{"code":"TA01","name":"观看电视直播"}]}
        prior = {"tasks":{"T1":[{}, "原分类未完成"]}}
        model = Mock(side_effect=[
            ValueError("invalid structured response"),
            {"assignments":[["R001", {"TA01":["S2"]}, "引用其他证据"]]},
            {"assignments":[["R001", {"TA01":["S1"]}, "可接收地面电视直播"]]},
        ])
        result = revise(sections, catalog, prior, ["待核"], {}, model)
        self.assertEqual(result["tasks"]["T1"][0], {"TA01":["S1"]})
        self.assertEqual(model.call_count, 3)

    def test_targets_use_feedback_and_structural_gaps(self):
        feedback = {"business":{"flagged":[
            {"object":"sku/A","check":"维度与直接证据","reason":"场景与原文不符"},
            {"object":"sku/B","check":"战场归属","reason":"缺战场证据"},
        ]}, "dimension_gaps":{"unresolved":[{"sku":"C","dimension":"tasks","item":"T2"}]}}
        self.assertEqual(set(targets(feedback)), {"A", "C"})

    def test_only_source_profile_failures_trigger_regeneration(self):
        errors = [
            {"object":"sku/A","check":"产品主张","status":"fail","reason":"前代对比误作本款"},
            {"object":"sku/B","check":"维度与直接证据","status":"fail","reason":"通用项归类错误"},
            {"object":"sku/C","check":"维度与直接证据","status":"fail","reason":"原条目跨品类错配"},
            {"object":"sku/D","check":"产品主张","status":"unknown","reason":"待核"},
        ]
        self.assertEqual(set(profile_targets({"business":{"flagged":errors}})), {"A", "C"})

    def test_disputed_profile_source_is_auditable_but_not_used_to_generate_claims(self):
        original = '规则\n本款输入：\n{"原句":{"E1.1":"本款卖点","E4.1":"对比另一型号"}}\n重试说明'
        with patch("profile_quality.deepseek", return_value={"notes":{}}) as provider:
            output = generate_without_disputed_slots(original, {}, {"E4":"对比机型号不同"}, [])
        prompt = provider.call_args.args[0]
        self.assertIn("本款卖点", prompt)
        self.assertNotIn("对比另一型号", prompt)
        self.assertIn("重试说明", prompt)
        self.assertEqual(output["notes"], {"E4":"对比机型号不同"})

    def test_repeated_specific_title_does_not_resolve_model_scope(self):
        slots = {
            "E1":{"title":"新款更新内容","description":"另一型号升级使用品牌全景声音响组合","kind":"selling_point"},
            "E2":{"title":"品牌全景声音响组合","description":"支持室内环绕声","kind":"selling_point"},
            "E3":{"title":"室内环绕声","description":"其他本款的宣传","kind":"selling_point"},
        }
        self.assertEqual(set(include_repeated_slots(slots,{"E1":"另一型号"})), {"E1","E2"})

    def test_unanswered_item_keeps_a_gap_while_valid_rows_continue(self):
        rows = {name:[name, name, [], [], {}] for name in ("T1", "T2")}
        prior = {name:[{}, "原分类未完成"] for name in rows}
        catalog = {"tasks":[{"code":"TA01","name":"观看电视直播"}]}
        provider = Mock(return_value={"assignments":[["R001", {"TA01":[]}, "观看直播原句可追溯"]]})
        result = revise({"tasks":rows}, catalog, {"tasks":prior}, [], {}, provider)
        self.assertEqual(result["tasks"]["T1"][0], {"TA01":[]})
        self.assertEqual(result["tasks"]["T2"][0], {})
        self.assertTrue(result["tasks"]["T2"][1].startswith("待核。四次"))
        self.assertIn('"max_categories":1', provider.call_args.args[0])

    def test_valid_compound_without_direct_evidence_preserves_ambiguity(self):
        sections = {"tasks":{"T1":["观影与游戏", "两项用途并列", [], [], {}]}}
        catalog = {"tasks":[{"code":"TA01","name":"观影"}, {"code":"TA02","name":"玩游戏"}]}
        prior = {"tasks":{"T1":[{}, "原分类未完成"]}}
        provider = Mock(return_value={"assignments":[["R001", {"TA01":[],"TA02":[]}, "均为用户目标"]]})
        result = revise(sections, catalog, prior, [], {}, provider)["tasks"]["T1"]
        self.assertEqual(result[0], {})
        self.assertIn("缺少分别支撑", result[1])
