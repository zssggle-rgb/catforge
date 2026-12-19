"""Pinned OpenClaw order -> isolated, resumable SKU candidates. No publish actions."""

import argparse
import fcntl
from pathlib import Path
import re
from threading import BoundedSemaphore, Lock
from types import SimpleNamespace

from analysis import digest, require
from compact_calls import Ledger, validate_policy
from compact_chain import build_compact
from product_material import fingerprint, pinned
from scheduler import Schedule, run_queue
from sku_chain import build
from sku_checkpoint import Checkpoints, atomic, program_hash, read
from sku_evidence import wait_for_order
from source_material import load_material

ACTION = "build_sku_profiles"
SOURCE_LOCK = Lock()


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w][\w.-]{0,119}", value), "无效任务或单款标识")
    return value


def order(cfg, checksum):
    require(cfg["action"] == ACTION and cfg["program_sha256"] == program_hash(), "批次程序不符")
    if "pipeline" in cfg:
        validate_policy(cfg["pipeline"])
    require(set(cfg) - {"pipeline"} == {"action", "run_id", "program_sha256", "input", "scope", "engine", "scheduling",
                         "catalogue_sha256", "reuse_from"}, "部署字段不符")
    require(isinstance(cfg["scope"], list) and cfg["scope"], "禁止空名单或自动扩大范围")
    seen = set()
    for row in cfg["scope"]:
        require(set(row) == {"sku", "model", "brand", "evidence_sha256"} and row["model"] and row["brand"]
                and (row["evidence_sha256"] is None or re.fullmatch("[a-f0-9]{64}", row["evidence_sha256"])),
                "缺少单款身份或摘要错误")
        key = identifier(row["sku"]).casefold()
        require(key not in seen, "名单重复")
        seen.add(key)
    run = identifier(cfg["run_id"])
    view = cfg.get("pipeline", {}).get("test_view")
    if view is not None:
        require(set(view["omit"]) == {r["sku"] for r in cfg["scope"]} and not cfg["reuse_from"],
                "扰动验证须逐款指定范围，禁止使用历史回复")
    if cfg["reuse_from"]:
        require(identifier(cfg["reuse_from"]) != run, "复用须指定独立批次")
    require(set(cfg["input"]) == {"run", "brain", "source", "manifest", "category", "dictionary"}, "输入范围错误")
    Schedule.from_config(cfg["scheduling"])
    return dict(action=ACTION, run_id=run, deployment_sha256=checksum, program_sha256=cfg["program_sha256"],
                count=len(seen), scope_sha256=fingerprint(cfg["scope"]))


class Batch:
    def __init__(self, deployment, checksum):
        self.cfg = cfg = pinned(deployment, checksum)
        self.order = order(cfg, checksum)
        self.gate = BoundedSemaphore(Schedule.from_config(cfg["scheduling"]).max_workers)
        self.out = deployment.parent / "candidates" / cfg["run_id"]
        self.source = dict(cfg["input"], run=(deployment.parent / cfg["input"]["run"]).resolve())
        self.rows = {row["sku"]: row for row in cfg["scope"]}
        self.catalogue = None
        if cfg["catalogue_sha256"]:
            self.catalogue = pinned(self.source["run"] / "claims-terms.json", cfg["catalogue_sha256"])
        self.reuse = None
        if cfg["reuse_from"]:
            self.reuse = self.out.parent / cfg["reuse_from"]
            previous = read(self.reuse / "report.json")
            require(previous["finished"] and previous["order"]["run_id"] == cfg["reuse_from"],
                    "禁止复用未封存批次")

    def material(self, sku):
        with SOURCE_LOCK:
            raw = load_material(SimpleNamespace(**self.source, **self.rows[sku]))
        catalogue = self.catalogue or dict(project_id=raw.identity["project_id"],
                                           category_code=raw.identity["category_code"], categories=[])
        return raw, catalogue

    def cached_result(self, sku):
        path = self.out / sku / "receipt.json"
        if not path.is_file():
            return False
        self.load(sku)
        return True

    def load(self, sku):
        folder = self.out / sku
        receipt = read(folder / "receipt.json")
        require(receipt["order"] == self.order and receipt["sku"] == sku, "候选回执错款或错批")
        data = pinned(folder / "bundle.json", receipt["sha256"])
        require(data["identity"]["sku"] == sku and data["state"] == receipt["state"], "候选身份或状态不符")
        return receipt, data

    def process(self, sku):
        folder = self.out / sku
        raw, catalogue = self.material(sku)
        if "pipeline" in self.cfg:
            policy = self.cfg["pipeline"]
            book = Ledger(folder, self.cfg["engine"], raw.identity, policy, self.gate,
                          reuse=self.reuse / sku if self.reuse else None)
            data = build_compact(raw, book, self.rows[sku]["evidence_sha256"], policy)
            path = folder / "bundle.json"
            atomic(path, data)
            stats = book.summary()
            atomic(folder / "receipt.json", dict(order=self.order, sku=sku, state=data["state"],
                   sha256=digest(path.read_bytes()), steps=book.steps, calls=stats["issued"] + stats["reused"],
                   reused=stats["reused"], pipeline=data["pipeline"], metrics=stats))
            return
        book = Checkpoints(folder, raw, self.cfg["engine"], catalogue,
                           reuse=self.reuse / sku if self.reuse else None)
        data = build(raw, catalogue, book, self.rows[sku]["evidence_sha256"])
        path = folder / "bundle.json"
        atomic(path, data)
        atomic(folder / "receipt.json", dict(order=self.order, sku=sku, state=data["state"],
                                            sha256=digest(path.read_bytes()), steps=book.steps,
                                            calls=book.fresh + book.reused, reused=book.reused))

    def report(self, finished=False):
        results = {}
        for sku in self.rows:
            if (self.out / sku / "receipt.json").is_file():
                rec, data = self.load(sku)
                results[sku] = dict(state=data["state"], groups=list(data["groups"]), blocked=data.get("blocked"),
                                    sha256=rec["sha256"], calls=rec["calls"], receipt=fingerprint(rec))
            else:
                results[sku] = dict(state="failed" if finished else "unfinished")
        report = dict(order=self.order, finished=finished, results=results)
        atomic(self.out / "report.json", report)
        return report

    def outcomes(self):
        states = [read(self.out / sku / "receipt.json")["state"]
                  if (self.out / sku / "receipt.json").is_file() else "failed" for sku in self.rows]
        return dict(完整=states.count("complete"), 部分可用=states.count("partial"),
                    待复核=states.count("review"), 执行失败=states.count("failed"))

    def execute(self, request):
        proof = wait_for_order(request, self.order, timeout=90)
        self.out.mkdir(parents=True, exist_ok=True)
        with (self.out / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            marker = self.out / "order.json"
            registration = dict(order=self.order, receipt=proof)
            if marker.exists():
                require(read(marker) == registration, "同批次不允许更换任务或部署")
            else:
                require(not any(p.name != ".lock" for p in self.out.iterdir()), "未登记的旧目录")
                atomic(marker, registration)
            try:
                run_queue(self, list(self.rows), Schedule.from_config(self.cfg["scheduling"]), outcomes=self.outcomes)
            except Exception:
                self.report()
                raise
            return self.report(finished=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    result = Batch(args.deployment.resolve(), args.checksum).execute(args.request)
    if any(row["state"] in ("failed", "review") for row in result["results"].values()):
        raise SystemExit(2)
