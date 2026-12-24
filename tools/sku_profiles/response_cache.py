"""Reuse a model response only after the existing SKU validators accepted it."""

from threading import local

from analysis import digest, packed
from profile_engine import load, save


class ValidatedResponses:
    def __init__(self, folder, worker, version):
        self.folder = folder
        self.worker = worker
        self.version = version
        self.inflight = local()

    def call(self, prompt, config):
        scope = {k: config.get(k) for k in ("model_provider", "model", "service_tier", "model_io", "max_output_tokens")}
        key = digest(packed([self.version, scope, prompt]).encode())
        self.inflight.candidate = None
        path = self.folder / key[:2] / (key + ".json")
        if path.is_file():
            try:
                receipt = load(path)
                if receipt["input_sha256"] == key and digest(packed(receipt["answer"]).encode()) == receipt["response_sha256"]:
                    return receipt["answer"]
            except (OSError, ValueError, KeyError, TypeError):
                pass
        answer = self.worker(prompt, config)
        self.inflight.candidate = (path, key, answer)
        return answer

    def validated(self):
        candidate = getattr(self.inflight, "candidate", None)
        if candidate is not None:
            path, key, answer = candidate
            save(path, {"input_sha256": key, "response_sha256": digest(packed(answer).encode()), "answer": answer})
            self.inflight.candidate = None
