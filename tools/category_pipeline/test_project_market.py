import unittest
from unittest.mock import patch

from project_market import group_market


class MarketGroupingTests(unittest.TestCase):
    def test_complete_partial_market_choices_without_importing_foreign_criteria(self):
        market = {"name":"冰箱试验市场", "limit": 2}
        entries = [{"code": code} for code in ("C1", "C2", "C3")]
        initial = {"fields":[{"name":"备餐保存", "outcome":"备餐后可分类存放", "needs":["C1", "other"]}]}
        with patch("project_market.deepseek",side_effect=[initial, {"assignments":{"C2":1,"C3":0}},
                                                          {"assignments":{"C3":0}}, {"assignments":{"C3":0}}]):
            fields, missing = group_market(market,entries,[],{})
        self.assertEqual(fields[0]["needs"],["C1","C2"])
        self.assertEqual(missing,["C3"])
