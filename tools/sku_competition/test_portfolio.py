"""Whole-product admission, evidence reuse, and ranking with no external calls."""
from dataclasses import replace
from types import SimpleNamespace
import unittest

from tools.sku_competition.matching import Match, Reason, criterion_evidence, rank
from tools.sku_competition.competition import discount_channels
from tools.sku_competition.offers import additional_offers
from tools.sku_competition.portfolio import evaluate, independent, validate

RULES = {"weights": {"core": 3, "focus": 2, "support": 1}, "support_cap": 2}
ANCHOR = SimpleNamespace(core=["Q1"])


def proof(q, priority, right_priority, name=None, point=None):
    name = name or q
    r = Reason(q, priority, name, name, name, q, name, "A/" + q, "引文 " + name, name,
               frozenset(), frozenset(), frozenset(), frozenset(), False)
    peer = replace(r, priority=right_priority, point=point or q, source="B/" + q)
    return Match(r, peer, name, "", {name}, {})


class TestPortfolio(unittest.TestCase):
    def assess(self, proofs):
        chosen = independent(proofs, ANCHOR, RULES)
        return evaluate(chosen, ANCHOR, RULES)

    def test_other_purchase_problem_can_support_a_sale(self):
        cases = [([proof("Q2", 1, 2), proof("Q3", 0, 1)], True, "其他购买理由可比"),
                 ([proof("Q1", 2, 2)], False, "依据不足"),
                 ([proof("Q2", 1, 0), proof("Q3", 0, 2)], False, "依据不足"),
                 ([proof("Q1", 2, 0), proof("Q2", 1, 1)], True, "核心需求可比")]
        for items, expected, route in cases:
            result = self.assess(items)
            self.assertEqual((result["admitted"],result["route"]), (expected,route))
        supported = [proof("Q1",2,2),proof("Q2",1,1)] + [proof("Q"+str(i),0,1) for i in range(3,10)]
        self.assertEqual(self.assess(supported)["points"], 7)
        self.assertEqual(self.assess(supported)["support_count"], 7)

    def test_shared_evidence_counts_once_and_alternative_survives(self):
        first = proof("Q1", 2, 2, point="S1")
        collision = proof("Q2", 1, 1, point="S1")
        alternative = proof("Q2", 1, 1, point="S2")
        self.assertFalse(self.assess([first,collision])["admitted"])
        for order in ([first,collision,alternative],[alternative,collision,first]):
            self.assertEqual(self.assess(order)["points"], 5)
        same = replace(alternative, outcome=first.outcome)
        self.assertFalse(self.assess([first, same])["admitted"])
        rep = replace(alternative, right=replace(alternative.right, quote=first.right.quote))
        self.assertFalse(self.assess([first, rep])["admitted"])
        blank = replace(alternative, right=replace(alternative.right, source=""))
        self.assertFalse(self.assess([first, blank])["admitted"])

    def test_direct_proofs_can_qualify_when_either_side_prioritizes_one(self):
        settings = dict(RULES, important_reason_role="either")
        proofs = [proof("Q2", 0, 2), proof("Q3", 0, 0)]
        self.assertTrue(evaluate(independent(proofs, ANCHOR, settings), ANCHOR, settings)["admitted"])
        self.assertFalse(evaluate(proofs[:1], ANCHOR, settings)["admitted"])
        near = evaluate(proofs[:1], ANCHOR, settings, similar_spec=True)
        self.assertTrue(near["admitted"])
        self.assertEqual(near["route"], "规格接近与重要购买理由可比")
        auxiliary = [proof("Q2", 0, 0), proof("Q3", 0, 0)]
        self.assertFalse(evaluate(auxiliary, ANCHOR, settings)["admitted"])
        self.assertFalse(evaluate(auxiliary[:1], ANCHOR, settings, similar_spec=True)["admitted"])

    def test_full_score_changes_ranking_across_core_signatures(self):
        items = [dict(purchase_points=n, features={"A"}, budgets={}) for n in (3,7,5,7)]
        rank(items,{})
        self.assertEqual([i["rank"] for i in items], [4,1,3,1])
        validate(RULES)
        for invalid in ({**RULES, "support_cap": -1}, {}, {"weights":[]},
                        {**RULES,"original_claim_criteria":{"other":"unverified"}}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate(invalid)

    def test_discount_route_requires_observed_lower_price_within_limit(self):
        prices = {("home",ch): 100 for ch in ("lower", "higher", "out", "missing")}
        prices.update({("peer","lower"): 55, ("peer","higher"): 150, ("peer","out"): 49})
        budgets = {ch: (False, 2, "不可比价带") for ch in ("lower", "higher", "out")}
        budgets["missing"] = (None, None, "缺候选价")
        self.assertEqual(discount_channels(("home", "peer"), prices, budgets, 0.5), ["lower"])

    def test_cite_the_specific_part_of_a_compound_quote(self):
        r = replace(proof("Q1",2,2).left, criterion="A", claim="分区独立循环",
                    quote="薄机身兼有分区独立循环｜分区独立循环保持食材原味")
        cfg={"decision_portfolio":{"criterion_quote_patterns":{"A":"独立循环","B":"薄机身"}}}
        self.assertEqual(criterion_evidence(r,cfg).benefit_quote, "分区独立循环保持食材原味")
        self.assertIsNone(criterion_evidence(replace(r,quote="简单方便"),cfg))
        cfg["decision_portfolio"]["criterion_quote_exclusions"] = {"A":"水路"}
        self.assertIsNone(criterion_evidence(replace(r,quote="水路独立循环"),cfg))

    def test_unassigned_selling_point_needs_exact_published_quote_and_parsed_point(self):
        point={"id":"S9","dimension":"卖点","name":"主动除菌","evidence":[{"ref":"E9","excerpt":"主动除菌净味"}]}
        doc={"items":[point],"source_slots":{"E9":{"title":"主动除菌净味","evidence_id":"fact:9"}}}
        row={"编码":"clean","原文编号":"E9","证据原句":"主动除菌净味","原表证据":"fact:9","起点":0,
             "字段":"原文标题","通用卖点":"除菌"}
        args = (doc, [row], [], {"clean":"C"})
        item, = additional_offers(*args)
        self.assertEqual((item.point, item.priority, item.source, item.from_claim_review),("S9",0,"fact:9",True))
        existing=[{"卖点编号":"S9","直接卖点":"主动除菌","厂家引文":"主动除菌净味"}]
        self.assertEqual(additional_offers(doc,[row],existing,{"clean":"C"}),[])
        doc["items"].append(dict(point,id="S10"))
        self.assertFalse(additional_offers(*args))
        with self.assertRaises(ValueError):
            additional_offers(doc,[dict(row,起点=1)],[],{"clean":"C"})
