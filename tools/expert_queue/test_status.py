import json
import unittest
from graphlib import CycleError

from tools.expert_queue.status import Question, ROOT, evaluate


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.plan = [Question(**v) for v in json.loads((ROOT / "docs/expert-qa/plan.json").read_text())]

    def test_plan(self):
        self.assertEqual([sum(q.batch == n for q in self.plan) for n in range(7)], [7, 5, 4, 7, 10, 8, 4])
        self.assertEqual(sum(len(q.requires) for q in self.plan), 76)
        status = evaluate(self.plan, {q.id for q in self.plan})
        self.assertEqual(list(status.values()).count("accepted"), 38)
        self.assertEqual(list(status.values()).count("hold"), 7)

    def test_direct_and_transitive(self):
        base = {"PR-05", "CI-04", "MR-03"}
        state = evaluate(self.plan, base)
        self.assertEqual(state["MR-04"], "ready")
        self.assertEqual(state["PR-03"], "waiting")
        self.assertEqual(state["CR-06"], "waiting")
        self.assertEqual(evaluate(self.plan, base | {"BA-05"})["CR-06"], "ready")
        self.assertEqual(evaluate(self.plan, (base - {"MR-03"}) | {"MR-04", "PR-03"})["PR-01"], "waiting")
        self.assertEqual(evaluate(self.plan, base | {"MR-04"})["PR-03"], "ready")

    def test_invalid_plan(self):
        with self.assertRaises(ValueError):
            evaluate(self.plan * 2, set())
        with self.assertRaises(ValueError):
            evaluate([Question("Q", 1, 1, "test", ["unknown"], "")], set())
        with self.assertRaises(CycleError):
            evaluate([Question("Q", 1, 1, "test", ["Q"], "")], set())
