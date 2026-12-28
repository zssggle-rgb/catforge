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
    def test_only_signed_supplemental_models_join_before_ranking(self):
        from tools.graph_refresh import product_board as board
        scope = dict(category_code="TV", project_id="test")
        data = dict(graph=dict(scope=scope, tracking=dict(weeks=["w"])),
                    prices={}, scope={s: {} for s in "abc"})
        review = dict(scope, schema="board-decisions-v1", reference="approved",
                      review_status="approved", monitor={"b": {}}, selections={})
        row = dict(data=dict(model_code="b", period_label="w", channel="c",
                             quantity_units=2, amount_cny=30))
        grant = {"a"}
        with patch.object(board, "inputs", return_value=(data, grant)), \
                patch("weekly_inputs.pinned", return_value=review), \
                patch("tools.graph_refresh.board_decisions.query_members",
                      return_value=({"b": {}}, [row])), patch("peer_board.Review") as factory:
            publish = factory.return_value.publish
            publish.side_effect = StopIteration
            with self.assertRaises(StopIteration):
                board.prepare({}, dict(categories={"TV": dict(release={})}),
                              dict(category_code="TV"), dict(board_review="ref"), None)
            publish.assert_called_once_with({"a", "b"})
            self.assertEqual(data["prices"]["b"]["mean"], 15)
            self.assertEqual(grant, {"a"})

    def test_legacy_graph_waits_for_matching_category_and_scope(self):
        from peer_bootstrap import finish_category
        data = dishwasher()
        scope = data["purposes"]["scope"] = data["graph"]["scope"]
        scope["fact_snapshot"] = data["markets"]["scope"]["fact_snapshot"] = "checked"
        for k, a in data["attributes"].items():
            a.update(data["scope"][k])
        data["weekly"] = []
        data.pop("prices")
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            cfg = dict(research_scope=scope)
            deployment = work / "deployment.json"
            done = dict(stages=dict(competitors=dict(status="verified")))
            self.assertEqual(finish_category(deployment, cfg, work, {}), {})
            self.assertEqual(finish_category(deployment, cfg, work, done)["product_board"]["status"],
                             "awaiting_purpose_graph")
            (work / "facts").mkdir()
            write_state(work / "facts/manifest.json", dict(batch_key="checked", category="DISHWASHER"))
            write_state(work / "excel-scope.json", dict(anchors=["a"], candidates=list("bcdef")))
            src = work / "inputs.json"
            write_state(src, data)
            cfg["product_inputs"] = dict(path=src.name, sha256=digest(src))
            self.assertEqual(finish_category(deployment, cfg, work, done)["product_board"]["status"], "candidate")
            write_state(work / "excel-scope.json", dict(anchors=["b"], candidates=list("acdef")))
            with self.assertRaises(ValueError):
                finish_category(deployment, cfg, work, done)

    def test_initial_uses_registered_attributes_outside_purchase_projection(self):
        from peer_bootstrap import from_order
        src = dict(skus=["a"], docs={"a":dict(passages={})}, roster={"a": dict(own=True)},
                   config=dict(market=dict(capacity_field="size")), scope={}, fact_plan={},
                   markets=dict(members={"a":dict(capacity=11)}), purposes={}, weekly=[])
        with patch("chain_inputs.parameters", return_value={"a": dict(prod_class="卧式")}):
            output = from_order(src, dict(nodes={"a": {}}))
        self.assertEqual(output["attributes"]["a"]["prod_class"], "卧式")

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
