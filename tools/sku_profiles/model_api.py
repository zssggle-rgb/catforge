"""Structured model execution for CatForge skills, without a Codex login."""

import json
import os
from urllib import error, request

from profile_engine import ProviderUnavailable, RateLimited


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ProviderUnavailable("DeepSeek API returned an unexpected redirect")


def normalize_array_fields(value):
    """Translate equivalent provider spellings before applying the existing evidence validator."""
    origins = {"厂家明示": "明", "明示": "明", "语义归纳": "归", "归纳": "归"}
    roles = {"核心": "核心选购因素", "重点": "重点比较因素", "辅助": "辅助考虑因素"}
    shapes = {"pos": (1,), "items": (5, 6), "relations": (2, 3), "groups": (2,),
              "questions": (2, 4, 5, 6), "drivers": (2, 3, 7, 8)}

    def refs(row, positions):
        for pos in positions:
            if pos < len(row) and isinstance(row[pos], list) and all(isinstance(x, str) for x in row[pos]):
                row[pos] = " ".join(row[pos])

    for name, positions in shapes.items():
        if name not in value:
            continue
        for row in ([value[name]] if name == "pos" else value[name]):
            refs(row, positions)
            if name == "items" and len(row) == 7:
                row[3] = origins.get(row[3], row[3])
                if row[4] is None or row[4] == "":
                    row[4] = "未标注"
            elif name == "questions" and len(row) == 8:
                row[1] = roles.get(row[1], row[1])
                for standard in row[7]:
                    refs(standard, (2, 3))
    for key in list(value.get("notes", {})):
        if key.startswith("P."):
            value["notes"]["参数备注 " + key] = value["notes"].pop(key)
    return value


def deepseek(prompt, config):
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise ProviderUnavailable("DEEPSEEK_API_KEY is missing")
    profiles = config.get("model_io") == "five_dimensions"
    if profiles:
        prompt += ("\n传输格式复核。items 中明示只写‘明’，归纳只写‘归’。"
                   "每行都有原编号、名称、含义和主次，主次没有说明填‘未标注’。"
                   "根据输入中的行业知识对象逐字引用编号，不能用标题、题号或假设的编号。"
                   "所有编号串为字符串，多个编号用空格分隔，没有填空字符串。"
                   "notes 指向卖点原句，参数可在关系中引用。同一个选择标准中，同一卖点在直接回应和比较前提中只能出现一次。")
    payload = {
        "model": config["model"],
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "thinking": {"type": "enabled" if config.get("reasoning") else "disabled"},
        "max_tokens": config.get("max_output_tokens", 8192),
        "temperature": 0,
    }
    call = request.Request("https://api.deepseek.com/chat/completions", data=json.dumps(payload).encode(),
                           headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        opener = request.build_opener(NoRedirect())
        with opener.open(call, timeout=config["timeout_seconds"]) as response:
            payload = json.load(response)
            if "_usage" in config:
                stats = payload.get("usage") or {}
                config["_usage"].update({k: v for k, v in stats.items()
                                         if k in {"prompt_tokens", "completion_tokens", "total_tokens",
                                                  "prompt_cache_hit_tokens", "prompt_cache_miss_tokens"}
                                         and type(v) is int and v >= 0})
            choice = payload["choices"][0]
    except error.HTTPError as exc:
        if exc.code == 429:
            raise RateLimited("DeepSeek API rate limited the task (HTTP 429)") from None
        if exc.code in (401, 402, 403, 404):
            raise ProviderUnavailable(f"DeepSeek API rejected credentials, credit or model (HTTP {exc.code})") from None
        raise RuntimeError(f"DeepSeek API failed (HTTP {exc.code})") from None
    except (error.URLError, TimeoutError):
        raise RuntimeError("DeepSeek API connection failed or timed out") from None
    if choice["finish_reason"] != "stop":
        raise ValueError("DeepSeek API did not finish the JSON response")
    value = json.loads(choice["message"]["content"])
    if not isinstance(value, dict):
        raise ValueError("DeepSeek API must return a JSON object")
    return normalize_array_fields(value) if profiles else value
