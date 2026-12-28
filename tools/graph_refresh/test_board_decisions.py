from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from tools.metric_graph.sources import configuration, export_sql
from .board_decisions import apply_selections


def example():
    keys = list("ABCDE")
    reviewer = SimpleNamespace(nodes={k: dict(brand=k, model=k) for k in keys},
                               products={k: SimpleNamespace(own=False) for k in keys},
                               excluded=Mock(return_value=False), compare=Mock(return_value=((), (), (), (), 1.2, 1, [])),
                               extra=Mock(return_value=dict(sku="E")))
    board = dict(main={k: [] for k in keys})
    board["main"]["A"] = [dict(sku=k, rank=i) for i, k in enumerate("BCD", 1)]
    item = dict(peer="E", rank=1, reason="checked", subject=["A", "A", False], target=["E", "E", False],
                action="换竞品", displaced="B")
    return reviewer, board, item, set(keys)


class BoardDecisionTests(TestCase):
    def test_apply_checked_order_preserves_existing_and_inverse(self):
        reviewer, board, item, keys = example()
        result = apply_selections(reviewer, board, {"A": item}, keys)
        self.assertEqual(result["A"]["after"], list("ECD"))
        self.assertEqual(board["main"]["A"][3], dict(sku="B", rank=4))
        self.assertEqual(board["tracked_by"]["B"], ["A"])
        self.assertEqual(board["tracked_by"]["E"], ["A"])
        item["rank"] = 2
        self.assertEqual(apply_selections(reviewer, board, {"A": item}, keys)["A"]["after"], list("ECD"))
        item.update(peer="C", rank=1, action="调序", target=["C", "C", False])
        self.assertEqual(apply_selections(reviewer, board, {"A": item}, keys)["A"]["after"], list("CED"))
        reviewer.extra.assert_called_once()

    def test_stale_identity_exclusion_changed_price_or_form_is_blocked(self):
        reviewer, board, item, keys = example()
        for changed in (dict(rank=True), dict(peer="X"), dict(target=["E", "X", False]), dict(action="")):
            with self.assertRaises(ValueError):
                apply_selections(reviewer, board, {"A": item | changed}, keys)
        for forms, price, excluded in (({"用途"}, 1, False), (set(), 2, False), (set(), 1, True)):
            reviewer.excluded.return_value = excluded
            reviewer.compare.return_value = (), (), forms, (), price, 1, []
            with self.assertRaises(ValueError):
                apply_selections(reviewer, board, {"A": item}, keys)

    def test_restricted_query_preserves_scope_and_controls(self):
        cfg = configuration("WASHER")
        raw = export_sql(cfg, ["26W48"], models={"A", "B"})
        self.assertIn("AND model_code IN ('A','B')", raw)
        self.assertIn("SELECT DISTINCT", raw)
        self.assertNotIn("AND model_code IN ('A','B')", export_sql(cfg, ["26W48"]))
