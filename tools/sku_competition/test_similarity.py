import json
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

from tools.sku_competition import competition, similarity
from tools.sku_competition.matching import Product, Reason, comparison_scope, offer_conflicts
from tools.sku_competition.policies import CategoryPolicy


class EvidenceSimilarityTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "weights": {"reasons": 60, "specification": 20, "price": 20},
            "minimum_reason_coverage": 0.65,
            "minimum_spec_similarity": 0.65,
            "reasons": [
                {"key": "separate", "name": "独立分洗", "points": 40, "response": "分洗",
                 "complete": "双筒独立分洗", "exclude": "需要另配"},
                {"key": "embed", "name": "标准柜体", "points": 20, "response": "嵌入",
                 "complete": "嵌入标准柜体"},
            ],
        }
        self.rules = similarity.rules(self.config)
        self.anchor = self.evidence_product("a", 2, "双筒独立分洗", "可嵌入标准柜体")

    def evidence_product(self, sku, role, first, second, capacity="14", market="同类"):
        row = {"SKU": sku, "型号": sku, "品牌": sku, "基础市场": market, "额定能力原值": capacity}
        items, slots, reasons = [], {}, []
        for index, (title, quote) in enumerate((("分洗", first), ("嵌入", second)), 1):
            key, point = f"E{index}", f"S{index}"
            slots[key] = dict(title=title, description=quote, evidence_id=sku + key)
            items.append(dict(id=point, dimension="卖点", name=title, evidence=[dict(ref=key, excerpt=quote)]))
            reasons.append(Reason(f"Q{index}", role, title, title, title, point, title, sku + key,
                                  quote, title, frozenset(), frozenset(), frozenset([sku]), frozenset(), False))
        product = Product(sku, row, {"试": reasons}, ["Q1"], "", "", set(), {})
        product.similarity_evidence = similarity.profile_evidence(product, dict(items=items, source_slots=slots), self.rules)
        return product

    def test_equal_direct_evidence_scores_the_same_despite_role_and_scene_differences(self):
        def compare(role):
            peer = self.evidence_product("b", role, "双筒独立分洗", "可嵌入标准柜体")
            cfg = dict(labels={}, decision_similarity=self.config, similarity_rules=self.rules)
            market = dict(channels=["同周"], price_gap=.32, boundary_gap=.22)
            return competition.compare(self.anchor, peer, "同基础市场", cfg, market, [],
                                       {("a", "同周"): 100, ("b", "同周"): 125}, {}, {}, {})["row"]
        core, auxiliary = compare(2), compare(0)
        self.assertEqual((core["结论"], core["相似度试算"]), ("认定", "96.00"))
        self.assertEqual(auxiliary["相似度试算"], core["相似度试算"])
        self.assertEqual([e["points"] for e in json.loads(auxiliary["购买理由分项"])], [40, 20])

    def test_partial_installation_and_missing_price(self):
        peer = self.evidence_product("b", 0, "双筒独立分洗", "超薄可嵌入")
        fit = similarity.assessment(self.anchor, peer, "同基础市场", self.config, self.rules,
                                    {"本周": (None, None, "")}, {}, ["本周"])
        self.assertTrue(fit["admitted"])
        self.assertEqual(fit["points"]["reasons"], Decimal(50))
        self.assertIsNone(fit["points"]["price"])
        self.assertEqual(fit["scored_weight"], 80)
        self.assertEqual(fit["score"], Decimal("87.50"))

    def test_addon_evidence_and_capacity_gap_do_not_qualify(self):
        addon = self.evidence_product("b", 2, "双筒独立分洗需要另配", "可嵌入标准柜体")
        narrow = self.evidence_product("c", 2, "双筒独立分洗", "可嵌入标准柜体", capacity="4")
        for peer, problem in ( (addon, "共同购买理由证据覆盖不足"), (narrow, "基础市场或整机规格相似度不足") ):
            with self.subTest(peer=peer.sku):
                fit = similarity.assessment(self.anchor, peer, "同基础市场", self.config, self.rules, {}, {}, [])
                self.assertFalse(fit["admitted"])
                self.assertIn(problem, fit["problems"])

    def test_similarity_respects_the_same_scope_used_by_the_candidate_gate(self):
        peer = self.evidence_product("b", 2, "双筒独立分洗", "可嵌入标准柜体", capacity="10.25")
        for item in (self.anchor, peer):
            item.row["原始规格"] = "有 · 滚筒"
        scope, _ = comparison_scope(self.anchor, peer, {"有 · 滚筒": (0, 0)},
                                    {"broad_values": ["滚筒"], "capacity_gap": .22}, {}, False)
        self.assertEqual(scope, "同市场，覆盖能力待核")
        self.assertFalse(similarity.assessment(self.anchor, peer, scope, self.config, self.rules, {}, {}, [])["admitted"])

    def test_feedback_removes_specific_proof_and_recomputes_score(self):
        peer = self.evidence_product("b", 2, "双筒独立分洗", "可嵌入标准柜体")
        left = self.anchor.similarity_evidence["embed"][0].reason
        right = peer.similarity_evidence["embed"][0].reason
        cfg = dict(labels={}, decision_similarity=self.config, similarity_rules=self.rules)
        row = competition.compare(self.anchor, peer, "同基础市场", cfg, {"channels": []}, [], {}, {}, {}, {},
                                  blocked_proofs={competition.proof_key(left, right)})["row"]
        self.assertEqual(row["结论"], "认定")
        details = json.loads(row["计分理由明细"])
        self.assertEqual([r["reason"] for r in details], ["独立分洗"])
        self.assertEqual(row["相似度试算"], "75.00")

    def test_sale_unit_conflict_requires_a_claim_for_the_current_offer(self):
        self.anchor.attributes["P.drying"] = {"raw": "无"}
        rule = dict(name="组合不一致", attribute="drying", values=["无"], slots=[1],
                    pattern="洗烘套装", exclude="需另购")
        slot = dict(slot=1, title="洗烘套装", evidence_id="原文1")
        self.assertEqual(offer_conflicts(self.anchor, {"E1": slot}, [rule]), ("组合不一致〔原文1〕",))
        self.assertEqual(offer_conflicts(self.anchor, {"E1": dict(slot, description="需另购")}, [rule]), ())
        self.assertEqual(offer_conflicts(self.anchor, {"E1": dict(slot, slot=4)}, [rule]), ())

    def test_named_purchase_reason_requires_both_sides_to_document_its_object(self):
        reason = self.anchor.by_code["试"][0]
        shoe = replace(reason, name="护理鞋履", claim="独立洗鞋", quote="专用洗鞋程序")
        garment = replace(reason, name="护理衣物", claim="轻柔洗衣", quote="轻柔洗衣程序")
        rule = dict(name="鞋履护理", when="鞋履", evidence="洗鞋", check_question=True)
        policy = CategoryPolicy()
        self.assertFalse(policy.check_scoped_benefits(self.anchor, self.anchor, shoe, garment, {"benefit_scopes": [rule]}))
        self.assertTrue(policy.check_scoped_benefits(self.anchor, self.anchor, shoe, shoe, {"benefit_scopes": [rule]}))

    def test_same_evidence_fragment_counts_once_and_score_ties_survive(self):
        record = self.anchor.similarity_evidence["separate"][0]
        self.anchor.similarity_evidence["embed"] = [replace(record)]
        peer = self.evidence_product("b", 2, "双筒独立分洗", "可嵌入标准柜体")
        fit = similarity.assessment(self.anchor, peer, "同基础市场", self.config, self.rules, {}, {}, [])
        self.assertEqual([r["grade"] for r in fit["details"]], [1])
        rows = [{"similarity": fit}, {"similarity": fit}, {"similarity": {"score": Decimal(50)}}]
        similarity.rank(rows)
        self.assertEqual([r["rank"] for r in rows], [1, 1, 3])

    def test_thresholds_and_weight_config_are_validated(self):
        with self.assertRaisesRegex(ValueError, "权重"):
            similarity.rules(dict(self.config, weights={"reasons": 60, "specification": 20, "price": 25}))
        with self.assertRaisesRegex(ValueError, "minimum_reason_coverage"):
            similarity.rules(dict(self.config, minimum_reason_coverage=1.1))

    def test_coverage_uses_all_important_questions(self):
        self.assertTrue(similarity.covers_important_questions(self.anchor))
        uncovered = replace(self.anchor.by_code["试"][0], question="Q3", point="S3")
        self.anchor.core.append("Q3")
        self.anchor.by_code["试"].append(uncovered)
        self.assertFalse(similarity.covers_important_questions(self.anchor))

    def test_matching_the_same_partial_evidence_covers_the_anchor_scope(self):
        anchor = self.evidence_product("a", 2, "分洗", "嵌入")
        peer = self.evidence_product("b", 2, "分洗", "嵌入")
        fit = similarity.assessment(anchor, peer, "同基础市场", self.config, self.rules, {}, {}, [])
        self.assertTrue(fit["admitted"])
        self.assertEqual(fit["coverage"], Decimal(1))
        self.assertEqual([r["max_points"] for r in fit["details"]], [20, 10])

    def test_washer_config_distinguishes_programs_and_optional_bundles_from_the_sold_configuration(self):
        config = Path(__file__).resolve().parents[2] / "configs/category-pipeline/washer-research.json"
        self.rules = similarity.rules(json.loads(config.read_bytes())["competition"]["decision_similarity"])
        product = Product("p", {}, {}, [], "", "", set(), {})
        disputed = [
            ("母婴专洗多筒分区不混洗", "支持宝宝衣物单独洗、多筒洗烘搭配不混洗"),
            ("国际羊毛绿标认证专衣专洗", "以及新衣洗、清新防皱等专衣专洗模式"),
        ]
        for name, original in disputed:
            doc = dict(items=[dict(id="S1", dimension="卖点", name=name,
                                  evidence=[dict(ref="E1", excerpt=name)])],
                       source_slots={"E1": dict(title=name, description=original, evidence_id="E1")})
            self.assertNotIn("independent_laundry", similarity.profile_evidence(product, doc, self.rules))

        doc = dict(items=[dict(id="S1", dimension="卖点", name="标准尺寸嵌入",
                              evidence=[dict(ref="E1", excerpt="轻松嵌入主流卫浴柜")])],
                   source_slots={"E1": dict(title="标准尺寸嵌入", description="轻松嵌入主流卫浴柜", evidence_id="E1")})
        proof = similarity.profile_evidence(product, doc, self.rules)["cabinet_replacement"]
        self.assertEqual(proof[0].grade, Decimal(1))
