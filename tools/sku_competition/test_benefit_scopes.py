import json
import re
import unittest
from pathlib import Path

from tools.sku_competition.matching import Reason, matches
from tools.sku_competition.matching import product as build_product
from tools.sku_competition.policies import category_policy

ROOT = Path(__file__).resolve().parents[2]
CFG = json.loads((ROOT / "configs/category-pipeline/refrigerator.json").read_text("utf-8"))["competition"]

CLEAN_ICE = "全链路封闭洁净制冰"
STANDARD = "制冰是否洁净无异味"


def reason(claim, quote, standard=STANDARD, criterion="ICE", question="Q1", priority=1):
    return Reason(question, priority, "制冰洁净", "制冰洁净是否满足", criterion, "S1", claim, "a/原文", quote,
                  standard, frozenset({"S1"}), frozenset({"T1"}), frozenset({"C1"}), frozenset({"A1"}), False)


def product(criteria, attributes):
    """Build a real Product via matching.product from a profile-shaped document."""
    questions = [{"编号": "Q1", "本款角色": "核心选购因素"}]
    evidence = [{
        "问题编号": "Q1", "卖点编号": "S1", "厂家引文": quote, "直接卖点": claim, "原文依据": "a/原文",
        "去向": "", "通用关注点": criterion, "角色": "核心选购因素", "因素名称": "制冰洁净",
        "购买问题": "Q1", "选择标准": STANDARD, "战场编码": "S1", "用户任务": "T1",
    } for criterion, (claim, quote) in criteria.items()]
    doc = {"产品定义画像": {"产品分组": []}, "购买决策因素画像": {"购买问题": questions},
           "parameters": attributes}
    return build_product({"SKU": "X"}, doc, evidence, [], [], [], CFG)


def side(claim, quote, ice):
    attributes = {} if ice is None else {"P.ice_maker": {"raw": ice}}
    return product({"ICE": (claim, quote)}, attributes)


class TestBenefitScopes(unittest.TestCase):
    def test_unknown_attribute_with_direct_evidence_passes(self):
        anchor = side(CLEAN_ICE, CLEAN_ICE, "未知")
        peer = side(CLEAN_ICE, CLEAN_ICE, "未知")
        self.assertTrue(category_policy(CFG).check_scoped_benefits(
            anchor, peer, reason(CLEAN_ICE, CLEAN_ICE), reason(CLEAN_ICE, CLEAN_ICE), CFG))

    def test_explicit_absence_in_either_direction_fails(self):
        for ice_anchor, ice_peer in (("否", "是"), ("是", "不支持"), ("无", "无")):
            anchor, peer = side(CLEAN_ICE, CLEAN_ICE, ice_anchor), side(CLEAN_ICE, CLEAN_ICE, ice_peer)
            self.assertFalse(category_policy(CFG).check_scoped_benefits(
                anchor, peer, reason(CLEAN_ICE, CLEAN_ICE), reason(CLEAN_ICE, CLEAN_ICE), CFG))

    def test_peer_claim_only_odour_rejects_clean_segment_in_quote(self):
        anchor, peer = side(CLEAN_ICE, CLEAN_ICE, "是"), side("冷冻室净味", "制冰机｜" + CLEAN_ICE, "是")
        self.assertFalse(category_policy(CFG).check_scoped_benefits(
            anchor, peer, reason(CLEAN_ICE, CLEAN_ICE), reason("冷冻室净味", "制冰机｜" + CLEAN_ICE), CFG))

    def test_clean_claim_without_quote_segment_fails(self):
        anchor, peer = side(CLEAN_ICE, CLEAN_ICE, "是"), side(CLEAN_ICE, "制冰机｜冷冻室净味", "是")
        self.assertFalse(category_policy(CFG).check_scoped_benefits(
            anchor, peer, reason(CLEAN_ICE, CLEAN_ICE), reason(CLEAN_ICE, "制冰机｜冷冻室净味"), CFG))

    def test_peer_side_alone_triggers_scope(self):
        anchor, peer = side("冷冻室净味", "冷冻室净味", "是"), side("冷冻室净味", "冷冻室净味｜" + CLEAN_ICE, "是")
        self.assertFalse(category_policy(CFG).check_scoped_benefits(
            anchor, peer, reason("冷冻室净味", "冷冻室净味"), reason("冷冻室净味", "冷冻室净味｜" + CLEAN_ICE), CFG))

    def test_real_response_admits_clean_ice_pair(self):
        anchor = product({"ICE": (CLEAN_ICE, "制冰机｜" + CLEAN_ICE)}, {"P.ice_maker": {"raw": "是"}})
        peer = product({"ICE": (CLEAN_ICE, CLEAN_ICE)}, {"P.ice_maker": {"raw": "是"}})
        found, conflicts = matches(anchor, peer, CFG, reference=False)
        self.assertEqual([m.outcome for m in found], ["CLEAN_ICE"])
        self.assertEqual(conflicts, [])

    def test_real_response_rejects_clean_segment_only_in_peer_quote(self):
        anchor = product({"ICE": (CLEAN_ICE, CLEAN_ICE)}, {"P.ice_maker": {"raw": "未知"}})
        peer = product({"ICE": ("冷冻室净味", CLEAN_ICE)}, {"P.ice_maker": {"raw": "未知"}})
        self.assertEqual(matches(anchor, peer, CFG, reference=False)[0], [])

    def test_real_response_rejects_absent_ice_maker(self):
        anchor = product({"ICE": (CLEAN_ICE, CLEAN_ICE)}, {"P.ice_maker": {"raw": "是"}})
        peer = product({"ICE": (CLEAN_ICE, CLEAN_ICE)}, {"P.ice_maker": {"raw": "否"}})
        self.assertEqual(matches(anchor, peer, CFG, reference=False)[0], [])

    def test_no_scope_rule_keeps_old_behaviour(self):
        cfg = {**CFG, "benefit_scopes": []}
        anchor = product({"WD": ("风速柔和", "风速柔和")}, {})
        peer = product({"WD": ("风速柔和", "风速柔和")}, {})
        a = reason("风速柔和", "风速柔和", standard="安静", criterion="WD")
        self.assertTrue(category_policy(cfg).check_scoped_benefits(anchor, peer, a, a, cfg))

    def test_air_conditioner_without_scope_rules_keeps_behaviour(self):
        cfg = {**json.loads((ROOT / "configs/sku-profile/competitors/air-conditioner.json").read_text("utf-8")),
               "benefit_scopes": []}
        sp = cfg["special"]

        def ac_product(vent_raw, claim):
            questions = {"编号": "Q1", "本款角色": "核心选购因素"}
            evidence = {"问题编号": "Q1", "卖点编号": "S1", "厂家引文": claim, "直接卖点": claim,
                        "原文依据": "a/原文", "去向": "", "通用关注点": sp["vent"], "角色": "核心选购因素",
                        "因素名称": "新风换气", "购买问题": "Q1", "选择标准": "换气", "战场编码": "S1",
                        "用户任务": sp["air_task"]}
            doc = {"产品定义画像": {"产品分组": []}, "购买决策因素画像": {"购买问题": [questions]},
                   "parameters": {"P." + sp["vent_attr"]: {"raw": vent_raw},
                                  "P." + sp["air_attr"]: {"raw": "是"}}}
            return build_product({"SKU": "X"}, doc, [evidence], [], [], [], cfg)

        anchor, peer = ac_product("是", "新风换气"), ac_product("是", "新风换气")
        self.assertTrue(category_policy(cfg).check_scoped_benefits(
            anchor, peer, reason("新风换气", "新风换气", standard="", criterion=sp["vent"]),
            reason("新风换气", "新风换气", standard="", criterion=sp["vent"]), cfg))
        found, conflicts = matches(anchor, peer, cfg, reference=False)
        self.assertEqual([m.outcome for m in found], [sp["vent"]])
        self.assertEqual(conflicts, [])
        missing = ac_product("否", "新风换气")
        self.assertEqual(matches(anchor, missing, cfg, reference=False)[0], [])

    def test_real_fridge_config_rejects_weak_and_denied_clean_claim(self):
        cfg = CFG
        scope = cfg["benefit_scopes"][0]
        evidence = re.compile(scope["evidence"])
        rejected = re.compile(scope["exclude_evidence"])
        for good in ("制冰无异味", "制冰水路洁净", "制冰过程不串味", "冰块抑菌", "制冰除菌", "制冰水路净化",
                     "洁净制冰", "洁净制冰水路", "全链路封闭洁净制冰", "洁净的制冰过程", "冰块可抑菌",
                     "制冰全程不串味", "制冰系统除菌", "制冰过程中净化", "制冰水路保持洁净"):
            self.assertTrue(evidence.search(good), good)
            self.assertFalse(rejected.search(good), good)
        for split in ("支持制冰，同时全箱净化", "自动制冰及冷藏室除菌", "正离子净化冷藏室，独立制冰",
                      "支持制冰，同时全箱抑菌"):
            self.assertFalse(evidence.search(split), split)
        for protected in ("饮水水路洁净", "饮水水路卫生"):
            self.assertFalse(evidence.search(protected), protected)
        for weak in ("冰块有异味", "制冰有异味"):
            self.assertFalse(evidence.search(weak), weak)
        self.assertFalse(rejected.search("支持洁净制冰"))
        for denied in ("不支持洁净制冰", "无法洁净制冰", "制冰不具备抑菌功能"):
            self.assertTrue(rejected.search(denied), denied)
        clean = ("全链路封闭洁净制冰", "制冰机｜全链路封闭洁净制冰")
        denied = ("不支持洁净制冰", "制冰机｜不支持洁净制冰")
        odd = ("冰块有异味", "制冰机｜冰块有异味")

        def pair(claim, quote, ice="是"):
            return product({"ICE": (claim, quote)}, {"P.ice_maker": {"raw": ice}})

        self.assertTrue(matches(pair(*clean), pair(*clean), cfg, reference=False)[0])
        self.assertTrue(matches(pair(*clean), pair("制冰水路无异味", "制冰机｜制冰水路无异味"), cfg, reference=False)[0])
        self.assertEqual(matches(pair(*clean), pair("饮水水路洁净", "制冰机｜饮水水路洁净"), cfg, reference=False)[0], [])
        self.assertEqual(matches(pair(*clean), pair(*denied), cfg, reference=False)[0], [])
        self.assertEqual(matches(pair(*clean), pair(*odd), cfg, reference=False)[0], [])
        for parallel in ("支持制冰，同时全箱净化", "自动制冰及冷藏室除菌", "正离子净化冷藏室，独立制冰"):
            for quote in (parallel, "制冰机｜" + parallel):
                self.assertEqual(matches(pair(parallel, quote), pair(*clean), cfg, reference=False)[0], [], parallel)
                self.assertEqual(matches(pair(*clean), pair(parallel, quote), cfg, reference=False)[0], [], parallel)
        for mild in ("洁净制冰水路", "全链路封闭洁净制冰"):
            self.assertTrue(matches(pair(*clean), pair(mild, "制冰机｜" + mild), cfg, reference=False)[0], mild)
        denied_scope = re.compile(scope["when"])
        for protected in ("饮水水路洁净", "饮水水路卫生"):
            self.assertFalse(denied_scope.search(protected), protected)

    def test_scope_rejects_bare_enclosed_claim(self):
        when = re.compile(CFG["benefit_scopes"][0]["when"])
        self.assertFalse(when.search("全链路封闭制冰"))
        self.assertTrue(when.search("全链路封闭洁净制冰"))
        self.assertTrue(when.search("制冰无异味"))
        self.assertTrue(when.search("制冰水路卫生"))
        self.assertFalse(when.search("饮水水路卫生"))


if __name__ == "__main__":
    unittest.main()
