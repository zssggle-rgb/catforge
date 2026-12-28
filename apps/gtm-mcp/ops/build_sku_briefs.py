"""Content-addressed factory model client. Never imported by runtime code."""
import json
import time
from threading import Lock

from catforge_gtm.catalog import canonical_hash, require

_locks = tuple(Lock() for _ in range(64))


def client(cache, model):
    from model_api import deepseek
    cache.mkdir(exist_ok=True)

    def ask(task, data):
        prompt = task + "\n" + json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        digest = canonical_hash([model, "section", prompt])
        file = cache / (digest + ".json")
        if file.exists():
            saved = json.loads(file.read_bytes())
            require(saved["hash"] == canonical_hash(saved["answer"]), "请求缓存损坏")
            return saved["answer"]
        usage = {}
        for attempt in range(3):
            try:
                retry = f"第{attempt+1}次检查输出格式。请返回紧凑的严格JSON，检查数组闭合与逗号。\n" if attempt else ""
                output = deepseek(retry + prompt, dict(model=model, timeout_seconds=200, reasoning=False,
                                               max_output_tokens=10000, _usage=usage))
                break
            except (RuntimeError, TimeoutError, ValueError):
                if attempt == 2:
                    raise
                time.sleep(3)
        file.write_text(json.dumps(dict(answer=output, hash=canonical_hash(output), attempt=attempt+1,
                                        usage=usage), ensure_ascii=False))
        return output

    def checked(task, data):
        alternate = "以下问题只回答一次，每个编号都只填一次，建议限制在30字内。\n" + task
        reversed_data = dict(reversed(list(data.items())))
        retry_prompt = alternate + "\n" + json.dumps(reversed_data, ensure_ascii=False, separators=(",", ":"))
        repeat = cache / (canonical_hash([model, "section", retry_prompt]) + ".json")
        if not repeat.exists():
            try:
                return ask(task, data)
            except ValueError as exc:
                if "缓存" in str(exc):
                    raise
        return ask(alternate, reversed_data)

    def serialized(task, data):
        bucket = int(canonical_hash([str(cache), task, data])[:4], 16) % len(_locks)
        with _locks[bucket]:
            return checked(task, data)

    return serialized
