"""Read a sealed stage-one SKU and expose its immutable, addressable passages."""

import json
from dataclasses import dataclass
from pathlib import Path

from analysis import digest, packed, require
from evidence_check import inspect_candidate
from source_material import load_material


def fingerprint(obj):
    return digest(packed(obj).encode())


def pinned(path, sha):
    data = path.read_bytes()
    require(digest(data) == sha, f"封存摘要不符 {path.name}")
    return json.loads(data)


@dataclass(frozen=True)
class ProductMaterial:
    source: dict
    fields: dict
    checksum: str

    def passages(self):
        result = {}
        for ref, item in self.source["source_slots"].items():
            if ref in self.source["unknown"]:
                continue
            for n, (field, start, end, quote) in enumerate(self.source["origins"][ref]["anchors"], 1):
                require(item[field][start:end] == quote, "原文位置不符")
                result[f"{ref}.{n}"] = [ref, quote]
        return result

    def packet(self):
        slots = self.source["source_slots"]
        passages = self.passages()
        materials = {ref: dict(role=item["role"], kind=item["kind"],
                               quotes={k: q for k, (r, q) in passages.items() if r == ref})
                     for ref, item in slots.items() if ref not in self.source["unknown"]}
        params = {}
        for k, item in self.source["parameters"].items():
            term = self.fields.get(item["field"], {})
            params[k] = [term.get("label"), item["raw"], term.get("status", "待核"), term.get("boundary")]
        return dict(materials=materials, parameters=params)


def material(args):
    raw = load_material(args)
    evidence = pinned(args.evidence, args.evidence_sha)
    check = inspect_candidate(raw, evidence)
    require(check["status"] == "verified", "上游单款事实未通过复验")
    return ProductMaterial(evidence, raw.fields, args.evidence_sha)


def ask_json(ask, prompt, data, validate, attempts=3):
    """Retry invalid transport or shape only. Business rejections belong to the reviewer."""
    correction = ""
    for attempt in range(attempts):
        try:
            reply = ask(prompt + correction + "\n材料\n" + packed(data))
            if "form" in data and isinstance(reply, dict) and set(reply) == {"form"}:
                reply = reply["form"]
            return validate(reply)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
            if attempt + 1 == attempts:
                raise
            correction = "\n校验失败，请核对输出格式与引文编号后返回完整 JSON。" + str(error)[:220]


class Calls:
    def __init__(self, model):
        self.model = model
        self.log = []

    def __call__(self, prompt):
        from model_api import deepseek
        entry = dict(model=self.model, prompt_sha256=digest(prompt.encode()))
        self.log.append(entry)
        answer = deepseek(prompt, dict(model=self.model, max_output_tokens=8500, timeout_seconds=100))
        entry["reply_sha256"] = fingerprint(answer)
        return answer


def write_new(path: Path, data):
    with path.open("x", encoding="utf-8") as f:
        f.write(packed(data) + "\n")
    return digest(path.read_bytes())
