from copy import deepcopy
from unittest import TestCase

from peer_countercheck import countercheck


def sample():
    scope = dict(category_code="TEST", project_id="p", version="v")
    weeks = ["1", "2", "3", "4"]
    members, nodes = {}, {}
    for k in "abcdef":
        members[k] = dict(spec="x", capacity=10, price="101" if k in "ef" else "100" if k == "a" else "116")
        params = {f: dict(raw=value, evidence_id=k+f) for f, value in {
            "P.feature": "是" if k in "aef" else "否", "P.shape": "x", "P.extra": "y"}.items()}
        nodes[k] = dict(lead={"task": ["proof"]}, options=["option"], parameters=params,
                        conditions={"P.feature": [], "P.extra": []}, brand=k, own=k == "a")
    nodes["a"].update(lead={"task": ["proof"], "option": ["ref"]}, options=[])
    main, edges = {k: [] for k in nodes}, {k: [] for k in nodes}
    main["a"] = [dict(sku=k, roles={role: 24}) for k, role in zip("bcd", ("purpose", "volume", "persistence"))]
    edges["a"] = [dict(sku=k, priority="compare", close_weeks=weeks[:2], unknown=[]) for k in "bcde"]
    policy = dict(form="P.shape", price_gap=.25, scale_gap=.1)
    tracking = dict(main=main, weeks=weeks, policy=policy)
    graph = dict(schema="category-purpose-peers-v3", scope=scope, source="pin", tracking=tracking,
                 nodes=nodes, peers=edges)
    return graph, dict(scope=scope.copy(), periods=dict(recent=weeks.copy()), members=members)


def review(g, m):
    return countercheck(g, m, {"P.feature"})["results"]["a"]


class CountercheckTests(TestCase):
    def test_correct_one_slot_with_unchanged_inputs(self):
        g, m = sample()
        original = deepcopy((g, m))
        r = review(g, m)
        self.assertEqual(r["before"], list("bcd"))
        self.assertEqual(r["proposed"], list("ecd"))
        self.assertEqual(r["review_status"], "candidate")
        self.assertEqual(r["challengers"][0]["protected"], list("cd"))
        self.assertEqual((g, m), original)
        self.assertEqual(review(g, m), r)

    def test_no_replacement_by_count_alone(self):
        g, m = sample()
        g["tracking"]["main"]["a"].pop()
        self.assertEqual(review(g, m)["review_status"], "short")
        self.assertEqual(review(g, m)["proposed"], list("bc"))

    def test_unverified_mismatch_or_already_covered(self):
        for value in (None, "-", "未知", "是"):
            with self.subTest(value=value):
                g, m = sample()
                g["nodes"]["c"]["parameters"]["P.feature"]["raw"] = value
                self.assertEqual(review(g, m)["review_status"], "unchanged")
        g, m = sample()
        del g["nodes"]["c"]["parameters"]["P.feature"]["evidence_id"]
        self.assertEqual(review(g, m)["gaps"], [])

    def test_absence_on_anchor_is_not_a_feature_to_seek(self):
        g, m = sample()
        g["nodes"]["a"]["parameters"]["P.feature"]["raw"] = "否"
        for k in "bcd":
            g["nodes"][k]["parameters"]["P.feature"]["raw"] = "是"
        self.assertEqual(review(g, m)["gaps"], [])

    def test_preserve_each_joint_topic_even_if_capacity_is_optional(self):
        g, m = sample()
        g["tracking"]["policy"]["scale_gap"] = None
        m["members"]["e"]["capacity"] = None
        self.assertEqual(review(g, m)["proposed"], list("ecd"))
        g["nodes"]["b"]["lead"]["option"] = ["e2"]
        self.assertEqual(review(g, m)["proposed"], list("bcd"))

    def test_ambiguous_unranked_and_non_purpose_edits_are_blocked(self):
        g, m = sample()
        g["peers"]["a"].append(dict(g["peers"]["a"][-1], sku="f"))
        self.assertEqual(review(g, m)["review_status"], "needs_review")
        g["peers"]["a"].pop()
        g["tracking"]["main"]["a"][0]["roles"]["volume"] = 1
        self.assertEqual(review(g, m)["proposed"], list("bcd"))
        g["peers"]["a"].pop()
        self.assertEqual(review(g, m)["challengers"], [])

    def test_protected_alternative_cannot_block_the_only_purpose_correction(self):
        g, m = sample()
        g["peers"]["a"].append(dict(g["peers"]["a"][-1], sku="f"))
        g["nodes"]["f"]["brand"] = "c"
        r = review(g, m)
        self.assertEqual(r["proposed"], list("ecd"))
        self.assertEqual(r["challengers"][1]["protected"], ["c"])

    def test_lowest_eligible_slot_and_no_worse_current_week_support(self):
        g, m = sample()
        g["tracking"]["main"]["a"][2]["roles"] = {"purpose": 7}
        self.assertEqual(review(g, m)["proposed"], list("bce"))
        g["peers"]["a"][2]["close_weeks"].append("3")
        self.assertEqual(review(g, m)["proposed"], list("ecd"))

    def test_never_prioritize_over_lost_evidence_or_uncertain_tradeoffs(self):
        for field, value in (("price", None), ("price", "0"), ("price", "nan"), ("price", "117"),
                             ("capacity", 11), ("spec", "y")):
            with self.subTest(field=field, value=value):
                g, m = sample()
                m["members"]["e"][field] = value
                self.assertEqual(review(g, m)["proposed"], list("bcd"))
        for field, value in (("brand", "a"), ("brand", "c"), ("own", True), ("lead", {}), ("options", [])):
            g, m = sample()
            g["nodes"]["e"][field] = value
            self.assertEqual(review(g, m)["proposed"], list("bcd"))
        for field in ("P.shape", "P.feature", "P.extra"):
            g, m = sample()
            del g["nodes"]["e"]["parameters"][field]
            self.assertEqual(review(g, m)["proposed"], list("bcd"))
        for field, value in (("close_weeks", ["0", "1", "1"]), ("priority", "review"), ("unknown", ["f"])):
            g, m = sample()
            g["peers"]["a"][-1][field] = value
            self.assertEqual(review(g, m)["proposed"], list("bcd"))

    def test_invalid_scope_period_or_edge_fails_closed(self):
        g, m = sample()
        m["scope"]["version"] = "wrong"
        with self.assertRaises(ValueError):
            review(g, m)
        g, m = sample()
        m["periods"]["recent"][0] = "0"
        with self.assertRaises(ValueError):
            review(g, m)
        g, m = sample()
        g["peers"]["a"].pop(0)
        with self.assertRaises(ValueError):
            review(g, m)
