"""Schedule independent SKU analyses under the caller's exclusive batch lock."""

from collections import Counter, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, fields
import json
import re
import subprocess
import time

from analysis import require
from profile_engine import ProviderUnavailable, RateLimited, now


@dataclass(frozen=True)
class Schedule:
    initial_workers: int = 1
    max_workers: int = 1
    sku_retries: int = 0
    rate_limit_retries: int = 0
    rate_limit_wait_seconds: int = 60

    @classmethod
    def from_config(cls, values):
        names = {field.name for field in fields(cls)}
        require(isinstance(values, dict) and values.keys() <= names, "scheduling 字段无效")
        require(all(type(value) is int for value in values.values()), "调度参数必须是整数")
        policy = cls(**values)
        require(1 <= policy.initial_workers <= policy.max_workers, "并行数必须满足 1 <= initial_workers <= max_workers")
        require(min(policy.sku_retries, policy.rate_limit_retries) >= 0 and policy.rate_limit_wait_seconds > 0,
                "重试次数必须非负，限流等待秒数必须为正")
        return policy


def _delay(message, minimum):
    match = re.search(r"(?:retry[- ]after|try again in|retry in)[:= ]+(\d+(?:\.\d+)?)\s*(ms|milliseconds?|minutes?|mins?|m\b|hours?|h\b|seconds?|s\b)?",
                      message, re.I)
    if not match:
        return minimum
    unit = (match[2] or "s").lower()
    seconds = float(match[1])
    if unit.startswith(("ms", "milli")):
        seconds /= 1000
    elif unit.startswith("m"):
        seconds *= 60
    elif unit.startswith("h"):
        seconds *= 3600
    return max(minimum, seconds)


def run_queue(batch, skus, policy, *, outcomes=None):
    counter_name = "已返回" if outcomes else "已校验"
    def event(kind, **details):
        line = json.dumps({"时间": now(), "事件": kind, **details}, ensure_ascii=False)
        with (batch.out / "调度记录.jsonl").open("a", encoding="utf-8") as output:
            output.write(line + "\n")
        print(line, flush=True)

    queue = deque(sku for sku in skus if not batch.cached_result(sku))
    done = len(skus) - len(queue)
    capacity = policy.initial_workers
    event("启动", 已有结果=done, 待运行=len(queue), 起始并行=capacity, 最大并行=policy.max_workers,
          调度配置=asdict(policy))
    pending = {}
    errors, limits = Counter(), Counter()
    successes = failed = consecutive_failed = 0
    throttled = False
    resume_at = 0.0
    with ThreadPoolExecutor(max_workers=policy.max_workers) as pool:
        while queue or pending:
            delay = max(0.0, resume_at - time.monotonic())
            if delay and not pending:
                time.sleep(delay)
                continue
            while queue and not delay and len(pending) < capacity:
                sku = queue.popleft()
                pending[pool.submit(batch.process, sku)] = sku
            finished, _ = wait(pending, timeout=delay or None, return_when=FIRST_COMPLETED)
            for future in finished:
                sku = pending.pop(future)
                try:
                    future.result()
                except RateLimited as exc:
                    limits[sku] += 1
                    if limits[sku] > policy.rate_limit_retries:
                        event("限流重试用尽", SKU=sku)
                        raise
                    if time.monotonic() >= resume_at:
                        capacity = max(1, capacity // 2)
                    throttled = True
                    seconds = _delay(str(exc), policy.rate_limit_wait_seconds)
                    resume_at = max(resume_at, time.monotonic() + seconds)
                    queue.appendleft(sku)
                    event("限流等待", SKU=sku, 并行上限=capacity, 等待秒=seconds)
                except ProviderUnavailable:
                    event("服务暂停", SKU=sku)
                    raise
                except (RuntimeError, ValueError, KeyError, TypeError, AttributeError, IndexError, subprocess.TimeoutExpired) as exc:
                    errors[sku] += 1
                    if errors[sku] <= policy.sku_retries:
                        queue.append(sku)
                        event("重新排队", SKU=sku, 原因=str(exc)[:300])
                        continue
                    failed += 1
                    consecutive_failed += 1
                    event("待复核", SKU=sku, 原因=str(exc)[:300])
                    if consecutive_failed >= 3:
                        raise RuntimeError("连续三款未通过，保留检查点后暂停") from exc
                else:
                    done += 1
                    successes += 1
                    consecutive_failed = 0
                    if not throttled and capacity < policy.max_workers and successes >= policy.initial_workers:
                        capacity = policy.max_workers
                        event("提高并发", **{counter_name: done}, 并行上限=capacity)
                    if successes == 1 or done % 10 == 0:
                        batch.report()
                        event("进度", **{counter_name: done},
                              本次范围=len(skus), 并行上限=capacity)
    if outcomes:
        event("结束", **outcomes(), 本次范围=len(skus))
    else:
        event("结束", 已校验=done, 待复核=failed, 本次范围=len(skus))
    return failed
