from unittest import TestCase
from unittest.mock import patch

from . import product_board as board


class ProductBoardTest(TestCase):
    def test_only_signed_supplemental_models_join_before_ranking(self):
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

    def test_promotion_matches_both_live_and_signed_roles(self):
        grant = {"A": dict(own=True, in_pool=True)}
        old = b'["A",false,{"model_code":"A"}]'
        new = b'["A",true,{"model_code":"A"}]'
        with patch.object(board, "pg", return_value=old + b"\n" + new) as call:
            _, roles = board.roster({}, "AC", grant, reassigned=["A"])
            self.assertIs(roles["A"]["own"], True)
            with self.assertRaises(ValueError):
                board.roster({}, "AC", grant)
            for invalid in (old, new, old + b"\n" + new.replace(b'code":"A', b'code":"B')):
                call.return_value = invalid
                with self.assertRaises(ValueError):
                    board.roster({}, "AC", grant, reassigned=["A"])

    def test_week_channel_prices_and_duplicates(self):
        row = dict(data=dict(model_code="a", period_label="w", channel="c",
                             quantity_units=2, amount_cny=30))
        self.assertEqual(board.prices([row], ["w"])["a"]["mean"], 15)
        self.assertFalse(board.prices([row], ["previous"]))
        self.assertFalse(board.prices([dict(data=dict(row["data"], quantity_units=0))], ["w"]))
        with self.assertRaises(ValueError):
            board.prices([row, row], ["w"])

    def test_pending_admission_and_missing_dimension(self):
        with patch.object(board, "pg") as call:
            call.return_value = b'["A",false,{"model_code":"A"}]'
            attrs, role = board.roster({}, "AC", {"A": dict(own=False)})
            self.assertFalse(role["A"]["own"])
            self.assertEqual(attrs["A"]["model_code"], "A")
            self.assertIn("UNION SELECT", call.call_args.args[1])
            call.return_value = b'["A",false,null]'
            with self.assertRaises(ValueError):
                board.roster({}, "AC", {"A": dict(own=False)})
