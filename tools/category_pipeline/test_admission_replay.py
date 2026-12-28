"""Truncated model responses must not silently remove any SKU evidence."""
import unittest
from pathlib import Path
import tempfile

from field_order import allowance
from need_review import _flags
from value_induction import _align, _examples, _read


class AdmissionReplayTests(unittest.TestCase):
    def test_replanned_job_cannot_overwrite_the_original_order(self):
        from category_flow import stage_id
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "p3.json"
            self.assertEqual(stage_id("batch", "p3", "1" * 64, cache), "batch-p3")
            cache.write_text("{}")
            name = stage_id("batch", "p3", "1" * 64, cache)
            self.assertNotEqual(name, "batch-p3")
            self.assertEqual(name, stage_id("batch", "p3", "1" * 64, cache))
            self.assertNotEqual(name, stage_id("batch", "p3", "2" * 64, cache))
            cache.write_text('{"new": true}')
            self.assertNotEqual(name, stage_id("batch", "p3", "1" * 64, cache))

    def test_cutoff_preserves_original_rows_in_each_value_stage(self):
        def request(stage, instruction, data):
            if len(data["rows"]) > 1:
                raise ValueError("did not finish")
            name = data["rows"]["1"]
            return {"values": [name], "goals": {"1": name}, "choices": {"1": [name]}}

        rows = {"1": "甲", "2": "乙", "3": "甲"}
        for stage, key, want in [("draft", "values", list(rows.values())), ("outcomes", "goals", rows),
                                 ("check", "choices", {k: [v] for k, v in rows.items()})]:
            self.assertEqual(_read(("value_" + stage, "", dict(rows=rows)), request), {key: want})
        with self.assertRaisesRegex(ValueError, "bad identity"):
            _read(("value_check", "", dict(rows=rows)), lambda *args: self.fail_request())

    def test_only_draft_examples_are_shortlisted(self):
        drafts = ["其他提案" + str(i) for i in range(1000)] + ["快速洗净衣物", "已签收"]
        page = [("a", ["快速洗净", ["快速洗净衣物"]])]
        self.assertEqual(_examples(page, drafts, ["已签收"]), ["快速洗净衣物"])

    def test_pilot_and_full_share_the_current_population_ceiling(self):
        self.assertEqual(allowance(41, 32, 416, 0), 22)
        self.assertEqual(allowance(41, 416, 416, 7), 34)
        for args in ((42, 416, 416, 0), (41, 417, 416, 0), (41, 416, 416, 41)):
            with self.assertRaises(ValueError):
                allowance(*args)

    def test_alignment_renumbers_both_subsets(self):
        def request(_, instruction, data):
            if len(data["rows"]) > 1:
                raise ValueError("did not finish")
            return {"groups": {data["rows"]["1"]: [1]}}
        page = [("one", "A"), ("two", "B"), ("three", "C")]
        result = _align((page, [], []), request)
        self.assertEqual([(item[0], next(iter(r["groups"]))) for item, r in result], [(x, x[1]) for x in page])

    def test_screen_uses_original_relation_keys(self):
        def request(_, instruction, data):
            if len(data) > 1:
                raise ValueError("did not finish")
            return {"flags": [[1, 1, "家庭", "无引文"]]}
        batch = [(k, ["买家"], {"audiences": ["家庭"]}) for k in ["left", "right"]]
        self.assertEqual(set(_flags(batch, request)), {(k, "audiences", "家庭") for k, *_ in batch})

    def test_single_failure_and_other_validation_errors_stay_blocking(self):
        def request(*args):
            raise ValueError("did not finish")
        with self.assertRaises(ValueError):
            _align(([("one", "one")], [], []), request)
        with self.assertRaises(ValueError):
            _flags([("one", ["buyer"], {})], request)
        with self.assertRaisesRegex(ValueError, "bad identity"):
            _align(([("a", 1), ("b", 2)], [], []), lambda *x: self.fail_request())

    def fail_request(self):
        raise ValueError("bad identity")
