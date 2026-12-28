from pathlib import Path
import runpy
import unittest


grant = runpy.run_path(str(Path(__file__).parents[1] / "ops/export.py"))["initial_grant"]


class OriginalGrantTests(unittest.TestCase):
    def test_replay_does_not_expand_scope(self):
        plan = dict(metric_release="sealed", own_choices="bound", evidence=True)
        scope = dict(anchors=["a"], candidates=["b", "c"])
        self.assertEqual(grant(plan, scope)["own"], ["a"])
        self.assertEqual(grant(dict(plan, promoted_candidates=["b"]), scope),
                         dict(own=["a", "b"], competitors=["c"], evidence=True))
        for invalid in (["a"], ["outside"], ["c", "c"], "b"):
            with self.assertRaises(ValueError):
                grant(dict(plan, promoted_candidates=invalid), scope)
        with self.assertRaises(ValueError):
            grant(dict(plan, promoted_candidates=["b"], monitor_only=True), scope)
