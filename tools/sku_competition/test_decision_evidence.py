"""Directed regressions using two synthetic products and original evidence rows."""
from dataclasses import replace
import unittest

from tools.sku_competition.competition import scoped_traces, secondary_matches
from tools.sku_competition.matching import Match, matches, product


SCOPE = {"benefit_id": "QUIET", "name": "运行安静", "when": "运行安静", "evidence": "运行安静",
         "attribute": "silent", "absent_values": ["否"]}
CFG = {"benefit_scopes": [SCOPE]}


def make(sku, code, claim="运行安静", role="核心选购因素", attribute="是", destination=""):
    row = {"厂家引文": claim, "直接卖点": claim, "原文依据": sku + "/原文", "卖点编号": "S1",
           "去向": destination, "问题编号": "Q1", "角色": role, "因素名称": "运行声音", "通用关注点": code,
           "用户任务": "", "战场编码": "", "购买问题": "运行时声音大吗", "选择标准": claim}
    doc = {"产品定义画像": {"产品分组": []}, "购买决策因素画像": {"购买问题": [{"编号": "Q1", "本款角色": role}]},
           "parameters": {"P.silent": {"raw": attribute}}}
    return product({"SKU": sku}, doc, [row], [], [], [], CFG)


class TestDecisionEvidence(unittest.TestCase):
    def test_uncoded_and_cross_code_match_need_two_originals(self):
        for left, right in [("", ""), ("", "B"), ("A", "B")]:
            a, b = make("a", left), make("b", right)
            self.assertEqual(a.question_names["Q1"], "运行声音")
            m, = matches(a, b, CFG, False)[0]
            self.assertEqual((m.outcome, m.left.criterion, m.right.criterion), ("QUIET", left, right))
            self.assertEqual(m.features, {"QUIET", "对方核心/QUIET"})
            self.assertIn("b/原文", scoped_traces(a, b))
        self.assertFalse(matches(make("a", "", "轻便"), make("b", "", "容量"), CFG, False)[0])
        self.assertFalse(matches(make("a", ""), make("b", "B", destination="选配或条件待核"), CFG, False)[0])

    def test_literal_source_equivalence_works_in_a_category_without_aliases(self):
        a, b = make("a", "", "分区独立控温"), make("b", "B", "分区独立控温")
        match, = matches(a, b, {}, False)[0]
        self.assertEqual(match.outcome, "原文利益/分区独立控温")
        self.assertIn("b/原文", scoped_traces(a, b))
        b.by_code["B"] = [replace(b.by_code["B"][0], quote="分区运行")]
        self.assertFalse(matches(a, b, {}, False)[0])

    def test_scoped_proof_keeps_ineligible_evidence_for_review(self):
        a = make("a", "")
        for peer, detail in [(make("b", "B", attribute="否"), "silent=否"),
                             (make("b", "B", role="辅助信息"), "候选辅助")]:
            self.assertFalse(matches(a, peer, CFG, False)[0])
            trace = scoped_traces(a, peer)
            for value in ("未归类", "（B）", "a/原文", "b/原文", detail):
                self.assertIn(value, trace)

    def test_distinct_benefits_with_same_code_and_repeated_proof(self):
        a, b = make("a", "A"), make("b", "B")
        core, = matches(a, b, CFG, False)[0]
        def focused(outcome, lpoint="S2", rpoint="S2"):
            return Match(replace(core.left, question="Q2", point=lpoint, priority=1, claim=outcome),
                         replace(core.right, question="Q3", point=rpoint, claim=outcome), outcome, "", {outcome}, {})
        independent = focused("OTHER")
        repeats = [focused("QUIET"), focused("ALIAS", rpoint="S1"), focused("ALIAS2", lpoint="S1")]
        alias = focused("OTHER_LABEL", lpoint="S3", rpoint="S3")
        alias.right = replace(alias.right, claim=independent.right.claim)
        repeats.append(alias)
        kept = secondary_matches([core], [core, independent, independent, *repeats], a)
        self.assertEqual(kept, [independent])
