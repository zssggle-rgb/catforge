import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from category_flow import prior_responses
from claim_order import requester, usage
from comparison_order import bounded
from peer_program import calculate
from run import write_state, digest
from intake import read
from start import start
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
    def test_first_category_order_requires_bound_input(self):
        data = dishwasher()
        scope = data["purposes"]["scope"] = data["graph"]["scope"]
        for k, a in data["attributes"].items():
            a.update(data["scope"][k])
        data["weekly"] = []
        data.pop("prices")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            src, deploy, req = (work / s for s in ("input.json", "deploy.json", "order.json"))
            write_state(src, data)
            write_state(deploy, dict(action="build_product_board", workspace="output",
                        run_id="initial", research_scope=scope,
                        product_inputs=dict(path=src.name, sha256=digest(src))))
            write_state(req, dict(action="build_product_board", run_id="initial",
                        category_code=scope["category_code"], deployment_sha256=digest(deploy)))
            with patch("model_api.deepseek", side_effect=AssertionError):
                receipt = start(deploy, request=req)
                self.assertEqual(receipt, start(deploy, request=req))
            candidate = read(Path(receipt["path"]), receipt["sha256"])
            self.assertEqual(len(candidate["tracking"]["main"]), 6)
            self.assertEqual(candidate["verification"]["quality"]["model_calls"], 0)
            src.write_text("{}")
            with self.assertRaises(ValueError):
                start(deploy, request=req)

    def test_new_category_without_model(self):
        data = dishwasher()
        with patch("model_api.deepseek", side_effect=AssertionError):
            result = calculate(data, set(data["scope"]))
        self.assertEqual(result.verification["quality"]["subjects"], 6)
        self.assertTrue(all(len(rows) >= 3 for rows in result.board["main"].values()))
        self.assertEqual(result.board, calculate(data, set(data["scope"])).board)
        data["graph"]["tracking"]["policy"]["scale_gap"] = None
        self.assertEqual(calculate(data, set(data["scope"])).verification["quality"]["subjects"], 6)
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
