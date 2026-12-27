from copy import deepcopy
from unittest import TestCase

from peer_board import Inputs, Review, verify
from test_peer_countercheck import sample


def fixture():
    graph, markets = sample()
    graph["scope"]["category_code"] = markets["scope"]["category_code"] = "TV"
    rows, attrs, links, prices = {}, {}, {}, {}
    for sku, node in graph["nodes"].items():
        rows[sku] = dict(own=sku == "a")
        attrs[sku] = dict(model_name=sku, brand_name=sku, size=65)
        markets["members"][sku]["capacity"] = 65
        node.update(model=sku, price=markets["members"][sku]["price"], units=10)
        node["parameters"]["P.miniled"] = node["parameters"].pop("P.feature")
        links[sku] = dict(links={"task": dict(level="lead", evidence=[
            dict(role="核心", refs=["T1"], reason="r", recovered=False)])})
        prices[sku] = dict(cells={(w, "channel"): float(node["price"]) for w in ("1", "2", "3", "4")})
    for i, r in enumerate(graph["tracking"]["main"]["a"], 1):
        r.update(rank=i, hits=4, close=["1", "2"])
    return Inputs(graph=graph, markets=markets, scope=rows, attributes=attrs, passages={},
                  purposes=dict(products=links), capacity="size", prices=prices)


class BoardTest(TestCase):
    def test_existing_ranks_and_reverse(self):
        data = fixture()
        original = deepcopy(data)
        reviewer = Review(data)
        board, checks = reviewer.publish(set(data["scope"]))
        self.assertEqual(original, data)
        self.assertTrue(checks["a"]["stable"])
        self.assertEqual([r["sku"] for r in board["main"]["a"]], list("ecdb"))
        self.assertEqual(board["main"]["a"][0]["selection"], "反向验证")
        self.assertEqual(board, reviewer.publish(set(data["scope"]))[0])
        self.assertEqual(set(reviewer.audit(board["main"])), set(data["scope"]))
        verify(board, data["graph"], set(data["scope"]))

    def test_no_prices_no_node_and_grant(self):
        data = fixture()
        data["prices"].clear()
        data["scope"]["z"] = dict(own=False)
        data["attributes"]["z"] = dict(brand_name="outside", model_name="z", size=65)
        review = Review(data)
        allowed = set(data["graph"]["nodes"])
        board, _ = review.publish(allowed)
        self.assertFalse(board["tracked_by"]["z"])
        self.assertEqual(len(board["main"]["z"]), 3)
        for row in board["main"]["z"]:
            self.assertIn("缺画像节点", row["limits"])
            self.assertIn("成交价待核", row["limits"])
            self.assertEqual(row["roles"], {})
        verify(board, data["graph"], allowed)

    def test_bad_identity_and_unreplayable_outputs(self):
        data = fixture()
        allowed = set(data["scope"])
        review = Review(data)
        with self.assertRaises(ValueError):
            review.publish(allowed - {"b"})
        board, _ = review.publish(allowed)
        for change in ("duplicate", "rank", "inverse", "week"):
            bad = deepcopy(board)
            if change == "duplicate":
                bad["main"]["a"][1]["sku"] = bad["main"]["a"][0]["sku"]
            elif change == "rank":
                bad["main"]["a"][0]["rank"] = 8
            elif change == "inverse":
                bad["tracked_by"].clear()
            else:
                bad["weeks"] = []
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(bad, data["graph"], allowed)

    def test_authorised_market_model_can_win_a_place_in_both_directions(self):
        data = fixture()
        data["scope"]["z"] = dict(own=False)
        data["attributes"]["z"] = dict(brand_name="other", model_name="z", size=65)
        data["prices"]["z"] = dict(mean=101)
        for k in "bcdf":
            data["graph"]["nodes"][k]["price"] = "300"
        review = Review(data)
        grant = set(data["scope"])
        board, _ = review.publish(grant)
        self.assertIn("e", board["tracked_by"]["z"])
        self.assertIn("z", board["tracked_by"]["e"])
        edge = next(r for r in board["main"]["e"] if r["sku"] == "z")
        self.assertIn("缺画像节点", edge["limits"])
        verify(board, data["graph"], grant)
