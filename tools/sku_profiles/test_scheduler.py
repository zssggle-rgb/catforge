import json
import tempfile
import threading
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

from profile_engine import ProviderUnavailable, RateLimited
from scheduler import Schedule, run_queue


class QueueTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.batch = Mock(out=Path(folder.name))
        self.batch.cached_result.return_value = False
        self.log = self.batch.out / "调度记录.jsonl"

    def events(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def test_four_to_eight_with_distinct_skus_and_one_cached(self):
        self.batch.cached_result.side_effect = lambda sku: sku == 0
        first, second = threading.Barrier(4), threading.Barrier(8)
        active = peak = 0
        seen = []
        lock = threading.Lock()

        def process(sku):
            nonlocal active, peak
            with lock:
                seen.append(sku)
                active += 1
                peak = max(active, peak)
            try:
                (first if sku <= 4 else second).wait(timeout=5)
            finally:
                with lock:
                    active -= 1

        self.batch.process.side_effect = process
        policy = Schedule.from_config({"initial_workers": 4, "max_workers": 8})
        self.assertEqual(run_queue(self.batch, list(range(13)), policy), 0)
        self.assertEqual(peak, 8)
        self.assertCountEqual(seen, range(1, 13))
        self.assertEqual(self.events()[0]["已有结果"], 1)
        self.assertEqual([e["已校验"] for e in self.events() if e["事件"] == "提高并发"], [5])

    def test_retries_only_failed_sku_and_limits_validation_failures(self):
        counts = Counter()
        def process(sku):
            counts[sku] += 1
            if sku == "bad" or (sku == "repair" and counts[sku] == 1):
                raise ValueError("关系缺依据")
        self.batch.process.side_effect = process
        self.assertEqual(run_queue(self.batch, ["ok", "repair", "bad"], Schedule(sku_retries=1)), 1)
        self.assertEqual(counts, {"ok": 1, "repair": 2, "bad": 2})

    def test_rate_limit_honors_provider_delay_and_reduces_capacity(self):
        self.batch.process.side_effect = [RateLimited("429 retry after 2 minutes"), None]
        clock = Mock()
        clock.monotonic.side_effect = lambda: clock.seconds
        clock.seconds = 100
        clock.sleep.side_effect = lambda delay: setattr(clock, "seconds", clock.seconds + delay)
        with patch("scheduler.time", clock):
            policy = Schedule(initial_workers=4, max_workers=8, rate_limit_retries=1)
            self.assertEqual(run_queue(self.batch, ["A"], policy), 0)
        clock.sleep.assert_called_once_with(120)
        throttle, = [e for e in self.events() if e["事件"] == "限流等待"]
        self.assertEqual(throttle["并行上限"], 2)
        self.assertEqual(self.batch.process.call_count, 2)

    def test_rate_limit_exhaustion_and_quota_stop_without_new_work(self):
        for error in (ProviderUnavailable("quota"), RateLimited("429")):
            self.batch.process.reset_mock()
            self.batch.process.side_effect = error
            with self.assertRaises(type(error)):
                run_queue(self.batch, ["A", "B"], Schedule())
            self.batch.process.assert_called_once_with("A")

    def test_invalid_policy(self):
        for data in (None, {"wrong": 2}, {"max_workers": 0}, {"initial_workers": 4, "max_workers": 2},
                     {"initial_workers": True}, {"sku_retries": -1}, {"rate_limit_wait_seconds": 0}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                Schedule.from_config(data)
        self.assertEqual(Schedule.from_config({}), Schedule())
