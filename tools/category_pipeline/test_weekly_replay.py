"""Small deterministic regressions for the isolated weekly QA entry points."""
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tools.metric_graph.sources import Extract

import weekly_check as check
import weekly_inputs as inputs
import weekly_replay as replay
from run import digest, fingerprint, write_state


def fact(w, c="a"):
    return dict(model_code="s", period_label=w, channel=c, quantity_units="1", amount_cny="2")


class Inputs(TestCase):
    def test_pending_is_never_promoted(self):
        old = dict(sku="s", period="p", attributes={"k": "old"}, claims=[dict(tag=None, title="x")])
        basis = dict(parameters={"p": dict(field="k", raw="v")})
        tag = dict(old, claims=[dict(tag="t", title="x")])
        for profile, prior, stored, expected in [
            (tag, {"s": old}, {"s": basis}, "check_tags"),
            (dict(tag, period="next"), {"s": old}, {"s": basis}, "review"),
            (dict(old, attributes={"k": "v"}), {"s": old}, {"s": basis}, "check_existing_parameters"),
            (dict(old, attributes={"k": None}), {"s": old}, {"s": basis}, "review"),
            (tag, {}, {}, "first_profile"),
            (tag, {}, {"s": basis}, "check_grant"),
            (tag, {"s": old}, {}, "review"),
        ]:
            changes = {"s": ["raw"]}
            report = dict(pending_profiles=changes)
            packet = dict(changes=changes, review_status="pending", profiles={"s": dict(profile=profile)})
            item, = inputs.pending_items(report, packet, prior, stored, set())
            self.assertEqual(item["route"], expected)
            self.assertFalse(item["in_grant"])
            self.assertEqual(packet["review_status"], "pending")
            with self.assertRaises(ValueError):
                inputs.pending_items(report, dict(packet, review_status="approved"), prior, stored, set())
            with self.assertRaises(ValueError):
                inputs.pending_items(report, dict(packet, changes={}), prior, stored, set())

    def test_window_plan_and_pin(self):
        weeks = ["26W01"]
        self.assertEqual(inputs.weekly_action(weeks, weeks), "same_window")
        self.assertEqual(inputs.weekly_action(weeks, weeks + ["26W02"]), "check_append")
        self.assertEqual(inputs.weekly_action(weeks, ["27W01"]), "review_window")
        with tempfile.TemporaryDirectory() as directory:
            f = Path(directory) / "input"
            write_state(f, weeks)
            ref = dict(path=str(f), sha256=digest(f))
            self.assertEqual(inputs.pinned(ref), weeks)
            write_state(f, [])
            with self.assertRaises(ValueError):
                inputs.pinned(ref)
            with self.assertRaises(ValueError):
                inputs.pinned(dict(ref, path="input"))


class Replay(TestCase):
    def test_append_and_partition(self):
        a, b = "26W01", "26W02"
        replay.extend([fact(a)], [a], [a, b], [fact(a), fact(b)], ["a"])
        src = Extract([a, b], "pin", [], [],
                      [dict(dt_year=2026, dt_week=i) for i in (1, 2)],
                      [dict(year=2026, week=i) for i in (1, 2)])
        week = replay.partition(src)
        self.assertEqual(week.weeks, [b])
        self.assertEqual(week.retail, src.retail[1:])
        self.assertEqual(week.controls, src.controls[1:])
        self.assertEqual(len(src.weeks), 2)

    def test_append_refuses_duplicate_revision_loss_late_missing_and_rollover(self):
        a, b = "26W01", "26W02"
        for bad in [[fact(a), fact(b), fact(b)], [dict(fact(a), amount_cny="3"), fact(b)],
                    [fact(b)], [fact(a), fact(a, "other"), fact(b)], [fact(a)], [fact(a), fact(b, "b")]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                replay.extend([fact(a)], [a], [a, b], bad, ["a"])
        for weeks in ([a], [a, "26W03"], ["27W01"], []):
            with self.subTest(weeks=weeks), self.assertRaises(ValueError):
                replay.extend([fact(a)], [a], weeks, [fact(a), fact(b)], ["a"])

    def test_fail_before_reading_input_or_overwriting(self):
        with tempfile.TemporaryDirectory() as d, patch.object(replay, "reconcile") as align:
            with self.assertRaises(ValueError):
                replay.build({}, Path(d), "full")
            align.assert_not_called()
            with patch.dict("os.environ", PYTHONHASHSEED="0"):
                align.return_value = dict(categories={"X": dict(action="same_window")})
                with self.assertRaises(ValueError):
                    replay.build(dict(category_code="X"), Path(d) / "new", "incremental")

    def test_no_new_model_call(self):
        with self.assertRaises(RuntimeError):
            replay.replay.offline("prompt")


class Comparison(TestCase):
    def test_rank_moves_are_not_new_pairs(self):
        a = dict(rank=1, current=True)
        b = dict(rank=2, current=False)
        d = check.delta({("x", "y"): a, ("x", "z"): b}, {("x", "y"): b, ("x", "w"): a})
        self.assertEqual(d["entered"], [("x", "w")])
        self.assertEqual(d["exited"], [("x", "z")])
        self.assertEqual(d["moved"], [["x", "y", 1, 2]])
        self.assertEqual(d["stayed"], 0)

    def test_reverse_and_duplicate_detection(self):
        row = dict(sku="y", rank=1, current=True)
        board = dict(main=dict(x=[row], y=[]), tracked_by=dict(x=[], y=["x"]))
        self.assertEqual(check.edges(board, {"x"}), {("x", "y"): row})
        self.assertEqual(check.edges(board, {"y"}), {})
        for refs in ([], ["x", "x"]):
            with self.assertRaises(ValueError):
                check.edges(dict(board, tracked_by=dict(x=[], y=refs)), {"x"})
        with self.assertRaises(ValueError):
            check.edges(dict(board, main=dict(x=[row, dict(row, rank=2)], y=[])), {"x"})

    def test_short_price_window_loss_does_not_imply_exit(self):
        weeks = [f"26W{i:02}" for i in range(1, 10)]
        rows = [dict(fact(w), model_code=s) for s in ("a", "b") for w in weeks[4:6]]
        old = dict(weeks=weeks[:8], policy=dict(price_gap=.22))
        rank = {("a", "b"): dict(rank=1, current=True)}
        row, = check.window_changes(rows, old, dict(old, weeks=weeks[1:]), rank, rank, {})
        self.assertTrue(row["eight"])
        self.assertEqual(row["after"], 1)
        self.assertIsNone(row["projected"])

    def test_reject_receipt_tampering_or_wrong_arm(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            f = SimpleNamespace(scope=dict(category_code="X"), pin="source")
            plan = dict(category_code="X", categories={"X": dict(metric=dict(sha256="metric"))})
            files = {}
            for key in sorted(check.FILES - {"isolated"}):
                file = root / (key + ".json")
                write_state(file, {})
                files[file.name] = digest(file)
            write_state(root / "isolated.json", dict(publishable=False, source=f.pin,
                        checks=dict.fromkeys(check.replay.LAYERS),
                        files={key[:-5]: value for key, value in files.items()}))
            files["isolated.json"] = digest(root / "isolated.json")
            write_state(root / "receipt.json", dict(schema="weekly-replay-qa-v1", publishable=False,
                        mode="full", plan=fingerprint(plan), source=f.pin, scope=f.scope, metric="metric", files=files))
            pin = digest(root / "receipt.json")
            self.assertEqual(check.receipt(root, pin, plan, f, "full")["files"], files)
            with self.assertRaises(ValueError):
                check.receipt(root, pin, plan, f, "incremental")
            write_state(root / "peers.json", {"extra": "row"})
            with self.assertRaises(ValueError):
                check.receipt(root, pin, plan, f, "full")
