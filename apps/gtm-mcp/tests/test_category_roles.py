from unittest import TestCase

from catforge_gtm.category_roles import attach_roles


class RoleTest(TestCase):
    def setUp(self):
        self.cards = {"a": dict(segment="seg", fields={"field": {"direct": ["d"]}})}
        self.row = dict(claim=dict(support=["a"], status="base_candidate", sku_bounds=[1, 2, 2]),
                        focus=dict(arena={"core_candidate": True}, market={"core_candidate": False}))
        self.markets = {"seg": dict(total=dict(skus=["a", "b"]), fields={"field": dict(drivers={"d": self.row})})}
        self.groups = {"g": dict(items={"a": {}, "b": {}},
                                 checks={"x": dict(decision="watch", warnings=["limited"])},
                                 tracks={"x": dict(key=["local", "d"], refs={"a": ["h"]})})}

    def read(self, allowed):
        attach_roles(self.cards, self.markets, self.groups, allowed, {"field": "convenience"}, {"d": "easy"})
        return self.cards["a"]["role_summary"]

    def test_roles_have_scopes(self):
        text = self.read({"a", "b"})
        self.assertIn("战场核心候选", text)
        self.assertNotIn("市场核心候选", text)
        self.assertIn("基础候选", text)
        self.assertIn("待观察", text)
        self.assertNotIn("新兴供给候选", text)
        self.assertEqual(self.cards["a"]["role_evidence"]["observations"][0]["warnings"], ["limited"])

    def test_no_ungranted_or_missing_evidence(self):
        self.assertEqual(self.read({"a"}), "")
        self.row["claim"]["support"] = ["b"]
        self.assertNotIn("基础候选", self.read({"a", "b"}))
        self.cards["a"]["segment"] = None
        self.groups.clear()
        self.assertEqual(self.read({"a", "b"}), "")

    def test_candidate_requires_explicit_signal(self):
        self.groups["g"]["checks"]["x"]["decision"] = "candidate"
        self.row["focus"]["market"]["core_candidate"] = True
        text = self.read({"a", "b"})
        self.assertIn("新兴供给候选", text)
        self.assertIn("市场核心候选", text)
