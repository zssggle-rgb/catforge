import json
from pathlib import Path
import tempfile
import unittest

from purchase_graph import build_relations, decision_input
from run import digest, fingerprint, write_state


class PurchaseGraphTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.meta = dict(category_code="TEST", project_id="p", snapshot="s", version="1", period="W")
        self.prices = {"甲": dict(difference="+90", anchor="100", peer="190", in_budget=False),
                       "乙": dict(difference="-5", anchor="100", peer="95", in_budget=True)}
        def side(key):
            return dict(sku=key, brand=key, spec="单门", market="家用")
        self.edge = dict(anchor=side("a"), peer=side("b"), prices=self.prices, limits=[],
                         route="同预算选购", needs=[], shared_tasks=[])
        self.decision = dict(task="饮品储鲜", required="饮品冷藏", preference="嵌入",
                             gain="更宽温区", tradeoff="放弃嵌入", kind="直接")

    def build(self, *, tamper=False, status="pass"):
        choices = {"a": [self.edge], "b": []}
        stamp = fingerprint(choices)
        folder = self.root
        write_state(folder / "运行摘要.json", dict(self.meta, choice_candidates_sha256=stamp))
        write_state(folder / "选购方案候选.json", {} if tamper else choices)
        verdict = dict(status=status, refs=["本/b", "候/b"], decision=self.decision, reason="同用途")
        review = folder / "选购方案复核.json"
        write_state(review, dict(self.meta, candidates_sha256=stamp, decisions={"a": {"b": verdict}}))
        result = dict(ranking=str(folder), choice_review_sha256=digest(review), snapshot="s", counts={"a": 3, "b": 0})
        report = dict(categories={"TEST": dict(brands={"sample": result})})
        rows = [dict(category="TEST", sku=k, choice_count=int(k == "a"),
                     choice_pass=int(k == "a" and status == "pass")) for k in "ab"]
        build_relations(folder, report, rows)
        path = folder / "pool-relations.jsonl"
        graph = report["purchase_graph"]
        self.assertEqual(graph["sha256"], digest(path))
        self.assertEqual(graph["zero"], 2 - rows[0]["choice_pass"])
        self.assertEqual(graph["edges"], rows[0]["choice_pass"])
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_prefer_an_observed_in_budget_channel(self):
        self.assertEqual(decision_input(self.edge)["channel"], "乙")
        self.assertEqual(self.build()[0]["types"], ["直接竞品"])

    def test_upgrade_counts_once(self):
        self.prices.pop("乙")
        self.decision["kind"] = "方案"
        self.assertEqual(self.build()[0]["types"], ["方案竞品", "升级竞品"])

    def test_cheaper_peer_below_budget_range(self):
        self.prices.pop("甲")
        self.prices["乙"].update(in_budget=False, difference="-80", peer="20")
        self.assertEqual(self.build()[0]["types"], ["场景竞品", "降级竞品"])

    def test_no_price_or_disputed_size_cannot_support_direct_competition(self):
        self.edge.update(prices={}, route="容量待核的用途比较")
        self.assertEqual(self.build()[0]["types"], ["场景竞品"])

    def test_unverified_and_mismatched_evidence_stay_out(self):
        with self.assertRaises(ValueError):
            self.build(tamper=True)
        (self.root / "pool-relations.jsonl").unlink(missing_ok=True)
        self.assertEqual(self.build(status="unknown"), [])
