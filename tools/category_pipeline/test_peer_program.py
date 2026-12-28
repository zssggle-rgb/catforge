import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from category_flow import prior_responses
from claim_order import requester, usage
from comparison_order import bounded
from peer_program import calculate
from run import write_state
from test_peer_board import fixture


def dishwasher():
    data = fixture()
    for layer in ("graph", "markets"):
        data[layer]["scope"]["category_code"] = "DISHWASHER"
    data["comparison_rules"] = dict(project_id="p", category_code="DISHWASHER",
        review_status="approved", reference="test",
        rules=dict(adapter="fixed", use="餐具洗涤", form="shape", focus="extra", checks="shape",
                   common="extra", unit="套", scale=1.1, substitutes={"x": "嵌入式洗涤"}))
    return data


class UnifiedTests(unittest.TestCase):
    def test_new_category_without_model(self):
        data = dishwasher()
        with patch("model_api.deepseek", side_effect=AssertionError):
            result = calculate(data, set(data["scope"]))
        self.assertEqual(result.verification["quality"]["subjects"], 6)
        self.assertTrue(all(len(rows) >= 3 for rows in result.board["main"].values()))
        self.assertEqual(result.board, calculate(data, set(data["scope"])).board)
        data["comparison_rules"]["category_code"] = "TV"
        with self.assertRaises(ValueError):
            calculate(data, set(data["scope"]))

    def test_prior_replies_reuse_only_exact_prompts(self):
        with tempfile.TemporaryDirectory() as tmp, patch("model_api.deepseek", return_value={"ok":1}) as ask:
            root = Path(tmp)
            requester("mock", root / "calls")("compare", "prompt", {"sku":"A"})
            head = root / "manifest.json"
            write_state(head, dict(usage=usage(root / "calls")))
            pins = prior_responses(head)
            saved = requester("mock", root / "later", approved=pins)
            self.assertEqual(saved("compare", "prompt", {"sku":"A"}), {"ok":1})
            self.assertEqual(bounded("mock", root / "bounded", 0, pins)(
                "compare", "prompt", {"sku":"A"}), {"ok":1})
            self.assertEqual(ask.call_count, 1)
            saved("compare", "prompt", {"sku":"B"})
            requester("different", root / "model", approved=pins)("compare", "prompt", {"sku":"A"})
            self.assertEqual(ask.call_count, 3)
            next((root / "calls").glob("*.json")).write_text("{}")
            with self.assertRaises(ValueError):
                requester("mock", root / "changed", approved=pins)("compare", "prompt", {"sku":"A"})
