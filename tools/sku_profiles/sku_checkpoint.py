"""Scoped, resumable model calls. Re-evaluate business rules on every recovery."""

from dataclasses import asdict
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from analysis import digest, packed, require
from product_material import Calls, fingerprint
from sku_chain import InvalidProposal


GROUPS = {
    "facts": ("sku_evidence", "source_material", "sku_identity", "evidence_check", "../fact_graph/review"),
    "product": ("product_definition", "product_review", "product_alignment", "parameter_edges"),
    "demand": ("demand_profile", "demand_review", "demand_view", "demand_evidence"),
    "links": ("link_inputs", "profile_links", "link_review", "reason_inputs"),
    "reasons": ("whole_reasons", "whole_review", "whole_view"),
}


def versions():
    folder = Path(__file__).resolve().parent

    def hash_modules(names):
        return fingerprint({name: digest((folder / (name + ".py")).read_bytes()) for name in names})

    common = hash_modules(["analysis", "sku_checkpoint", "sku_chain", "product_material", "model_api"])
    return {k: fingerprint([common, hash_modules(v)]) for k, v in GROUPS.items()}


def program_hash():
    folder = Path(__file__).resolve().parent
    paths = [p for p in folder.glob("*.py") if not p.name.startswith("test_")]
    paths += [folder.parent / "fact_graph/review.py", folder.parent / "category_pipeline/start.py"]
    return fingerprint({str(p.relative_to(folder.parent)): digest(p.read_bytes()) for p in paths})


def read(path):
    require(not path.is_symlink(), "拒绝链接文件")
    return json.loads(path.read_bytes())


def atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Preserve object iteration order in replies. Some generators allocate IDs by order.
    with NamedTemporaryFile(dir=path.parent, delete=False) as temp:
        temp.write(json.dumps(value, ensure_ascii=False, allow_nan=False).encode() + b"\n")
        temp.flush()
        os.fsync(temp.fileno())
    os.replace(temp.name, path)


class CheckpointError(RuntimeError):
    """Integrity failures must bypass model-format retries."""


class Checkpoints:
    def __init__(self, folder, raw, engine, catalogue, *, reuse=None, replay=False):
        self.folder, self.reuse, self.replay = folder, reuse, replay
        self.calls = Calls(engine)
        self.code = versions()
        self.catalogue = fingerprint(catalogue)
        self.context = fingerprint(asdict(raw))
        self.steps = {}
        self.fresh = self.reused = 0

    def begin(self, name):
        self.group = name
        self.steps[name] = {}
        self.context = fingerprint([self.context, self.code[name], self.calls.model,
                                    self.catalogue if name == "product" else None])
        return self.run

    def _record(self, path, obj):
        if path.exists() or self.replay:
            require(packed(read(path)) == packed(obj), "检查点与重放结果不符")
        else:
            atomic(path, obj)

    def run(self, name, function):
        group = self.steps[self.group]
        require(name not in group, "重复步骤")
        token = fingerprint([self.context, self.group, name])
        trace = []

        def ask(prompt):
            key = fingerprint([token, len(trace), digest(prompt.encode())])
            rel = Path("calls") / (key + ".json")
            path = self.folder / rel
            previous = self.reuse / rel if self.reuse else None
            if path.exists() or self.replay or previous and previous.is_file():
                try:
                    stored = read(path if path.exists() or self.replay else previous)
                    require(stored["key"] == key and stored["sha"] == fingerprint(stored["reply"]),
                            "模型回执与检查点不符")
                    if not path.exists():
                        self._record(path, stored)
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    raise CheckpointError("模型回执缺失或损坏") from exc
                self.reused += 1
            else:
                answer = self.calls(prompt)
                stored = dict(key=key, sha=fingerprint(answer), reply=answer)
                self._record(path, stored)
                self.fresh += 1
            trace.append([key, stored["sha"]])
            return stored["reply"]

        try:
            value = function(ask)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
            if not trace:
                raise
            record = dict(rejected=type(error).__name__, reason=str(error)[:220])
        else:
            record = dict(value=value)
        record.update(calls=trace, token=token)
        self._record(self.folder / self.group / (name + ".json"), record)
        group[name] = fingerprint(record)
        self.context = fingerprint([token, group[name]])
        if "rejected" in record:
            raise InvalidProposal(f"{self.group}.{name} 未达到验收要求")
        return value
