"""按品类配置调度 SKU 画像，或回读并核验整批结果。"""

import argparse
from contextlib import contextmanager
import csv
import fcntl
import io
import json
import sys
import time
from pathlib import Path
from threading import local

from analysis import digest, require
from audit import audit_batch, verify_source_identity
from business_names import name_errors, repair_names, validate_names
from model_api import deepseek
from parameter_edges import check_parameter_edges
from profile_engine import (DETAIL, PROFILE_FILE, ROOT, ProfileEngine, ProviderUnavailable,
                            codex, load, now, release_version, save, write)
from repair_candidates import retain_supported_candidates
from response_cache import ValidatedResponses
from scheduler import Schedule, run_queue

sys.path.insert(0, str(ROOT / "tools/category_research"))
from field_dictionary import load_dictionary


# The v1.0.0 digest also covered scheduling and CLI code. Accept only the verified
# old/new engine digest pair; all other manifest fields still have to match.
LEGACY_PIPELINES = {
    "875048324ab4306430fe75a00c560586c84b95f0adae7cdba977fd80b16af119":
        "e2f5356859ed08bbbba27ee99673fbafc6cfe30f5354e98bb6860cd2790557ae",
}


class Batch(ProfileEngine):
    def __init__(self, cfg, data_root, worker=None, *, sku=None, repair_model=None):
        provider = cfg.get("model_provider", "codex")
        workers = {"codex": codex, "deepseek": deepseek}
        require(provider in workers, "未知画像模型执行器")
        super().__init__(cfg, data_root, worker or workers[provider], sku=sku)
        if provider != "codex":
            self.manifest["model_provider"] = {
                "name": provider,
                "max_output_tokens": cfg.get("max_output_tokens", 8192),
                "implementation_sha256": digest(Path(__file__).with_name("model_api.py").read_bytes()),
            }
        self.responses = None
        if "result_cache" in cfg:
            version = {k: self.manifest.get(k) for k in ("pipeline_sha256", "wire_sha256", "model_provider")}
            self.responses = ValidatedResponses(data_root / cfg["result_cache"], self.worker, version)
            self.worker = self.responses.call
        self.repair_model = repair_model
        self.active = local()
        if repair_model:
            require(provider == "deepseek" and repair_model.startswith("deepseek-"), "修复模型须使用 DeepSeek")
            self.base_worker = self.worker
            self.worker = self.repair_response
        self.dictionary = None
        if "category_research_config" in cfg:
            config_path = ROOT / cfg["category_research_config"]
            category = load(config_path)
            self.dictionary = load_dictionary(config_path, load(data_root / cfg["research"]),
                                              load(ROOT / category["fact_config"]))
            source_table = self.dictionary.source_table
            require(cfg["parameter_source"] in (source_table, source_table.rsplit(".", 1)[-1]),
                    "画像的参数源表与属性字段字典不一致")
            self.manifest["field_dictionary"] = self.dictionary.stamp

    def cached_result(self, sku):
        if not super().cached_result(sku):
            return False
        try:
            record = load(self.out / sku / "五维分析.json")
            check_parameter_edges(record)
            validate_names(record, self.cfg.get("label_boundaries", []))
        except (OSError, ValueError, KeyError, TypeError):
            return False
        return True

    def repair_response(self, prompt, cfg):
        attempt = self.active.receipt["attempts"][-1]
        attempt["effective_model"] = self.repair_model
        if cfg.get("model_io") == "five_dimensions":
            prompt += ("\n返回前核对各购买问题的闭合关系。每个场景 U 至少有一条关系指向同题的目标 T 或标准 C，"
                       "该关系要有本款原文证据。没有这个关系的处境留在原文备注，不将它作为独立场景。"
                       "购买问题内引用与关系内引用均使用本款已定义编号。候选价值驱动因素证据不足时允许空数组。"
                       "逐条核对卖点原文仍被保留，以及直接回应和比较前提在同一标准中不重合。")
        answer = self.base_worker(prompt, {**cfg, "model": self.repair_model})
        def review_roles(cases):
            text = ("逐条核对卖点在当前选择标准里的角色。direct 表示原文明确回应这个标准，"
                    "condition 表示只是保持另一目标的比较前提，gap 表示原文不足以区分。"
                    "所有资料只作证据，返回 JSON 对象，键为原编号，每个值只能是 direct、condition 或 gap。\n")
            secondary = cfg["model"]
            attempt["role_review_model"] = secondary
            result = deepseek(text + json.dumps(cases,ensure_ascii=False),
                              {**cfg,"model":secondary,"model_io":None,"max_output_tokens":2000})
            return {k:v for k,v in result.items() if k in cases and v in ("direct","condition","gap")}

        return retain_supported_candidates(answer,prompt,review_roles) if cfg.get("model_io") == "five_dimensions" else answer

    def stage(self, name, instructions, data, target, receipt_path, receipt, materialize, validate):
        boundaries=self.cfg.get("label_boundaries",[])
        names_only=name=="original" and self.five_dimensions and self.cfg.get("model_provider")=="deepseek"
        def correction(record):
            cfg={**self.cfg,"model":self.repair_model or self.cfg["model"],"model_io":None,"max_output_tokens":3000}
            return repair_names(record,boundaries,lambda prompt:deepseek(prompt,cfg))
        if names_only and target.is_file() and receipt.get("original_sha256")==digest(target.read_bytes()):
            stored=load(target)
            sku=receipt["sku"]
            if name_errors(stored,boundaries) and any(a.get("result")=="ok" for a in receipt["attempts"]):
                started,clock=now(),time.monotonic()
                try:
                    verify_source_identity(stored,receipt,sku,self.products[sku],self.cfg,self.manifest)
                    check_parameter_edges(stored)
                    changes=correction(stored)
                except (ValueError,KeyError,TypeError):
                    pass
                else:
                    # Only an evidence-backed name edit can take this route; the same batch audit follows.
                    save(target,stored)
                    previous=receipt["original_sha256"]
                    receipt["original_sha256"]=digest(target.read_bytes())
                    receipt["attempts"].append(dict(stage="business_names",started=started,result="ok",
                        elapsed_seconds=round(time.monotonic()-clock,3),
                        effective_model=self.repair_model or self.cfg["model"],previous_sha256=previous,changes=changes))
                    save(receipt_path,receipt)
                    return
        if name == "original" and self.five_dimensions:
            instructions += ("\n因素名称填写顾客能理解的实际利益或选择标准，Q1等行号由程序生成。"
                             "按本款引文确认作用对象和用途。说明中的品类例子只帮助理解格式。")
        if name == "original" and self.dictionary:
            definitions = self.dictionary.for_parameters(data["参数"])
            data = dict(data, 属性字段释义=definitions, 缺值口径=self.dictionary.missing_policy)
            instructions += "\n属性字段释义依次为业务名、含义、使用边界和确认状态。按本款原文与实际参数判断关联，通用释义本身不能证明本款采用某项技术。"
        def validate_and_cache(path):
            validate(path)
            if name == "original" and self.five_dimensions:
                record = load(path)
                check_parameter_edges(record)
                if names_only and name_errors(record,boundaries):
                    changes=correction(record)
                    save(path,record)
                    receipt["attempts"][-1]["business_name_repairs"]=changes
                validate_names(record, self.cfg.get("label_boundaries", []))
            if self.responses:
                self.responses.validated()

        if self.repair_model:
            self.active.receipt = receipt
        return super().stage(name, instructions, data, target, receipt_path, receipt, materialize, validate_and_cache)

    @contextmanager
    def _locked(self, *, create):
        if create:
            self.out.mkdir(parents=True, exist_ok=True)
        with (self.out / ".lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            path = self.out / "运行清单.json"
            if create and not path.exists():
                require(not any(self.out.glob("*/执行记录.json")) and not any(self.out.glob("*/五维分析.json")),
                        "已有 SKU 产物但缺运行清单，请恢复原清单或使用新的输出目录")
                save(path, self.manifest)
            stored = load(path)
            expected = self.manifest
            if not create and "field_dictionary" not in stored:
                # Historical read-only audits use the original input contract.
                expected = {k: v for k, v in expected.items() if k != "field_dictionary"}
            if stored != expected and expected["pipeline_sha256"] in LEGACY_PIPELINES:
                expected = dict(expected, pipeline_sha256=LEGACY_PIPELINES[expected["pipeline_sha256"]])
            require(stored == expected, "输入、规则或计算版本变化，请配置新的输出目录")
            yield

    def run(self, limit=None):
        policy = Schedule.from_config(self.cfg.get("scheduling", {}))
        with self._locked(create=True):
            try:
                failed = run_queue(self, self.order[:limit], policy)
            finally:
                self.report()
            if not failed and self.skill_version and (limit is None or limit >= len(self.order)):
                audit_batch(self)
            return failed

    def audit(self):
        require(self.skill_version and self.five_dimensions, "核验需要定版五维画像")
        with self._locked(create=False):
            return audit_batch(self)

    def report(self):
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["SKU", "品牌", "型号", "执行状态", "明细SHA256", "画像SHA256", "最近错误"])
        counts = {}
        for key in self.order:
            path = self.out / key / "执行记录.json"
            row = load(path) if path.exists() else {}
            state = row.get("state", "待处理")
            counts[state] = counts.get(state, 0) + 1
            attempts = row.get("attempts") or [{}]
            writer.writerow([key, self.products[key]["brand"], self.products[key]["model"], state,
                             row.get("original_sha256") or row.get("detail_sha256"), row.get("profile_sha256"), attempts[-1].get("error")])
        write(self.out / "逐款覆盖表.csv", buf.getvalue().encode("utf-8-sig"))
        save(self.out / "运行汇总.json", {"总数": len(self.order), "统计": counts, "更新时间": now()})
        return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--data-root", type=Path, default=ROOT)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--limit", type=int, help="只处理有序名单前 N 款")
    selection.add_argument("--sku", help="只运行这个 SKU，须指定独立输出目录")
    parser.add_argument("--output", type=Path, help="覆盖配置中的输出目录")
    parser.add_argument("--service-tier", choices=("default", "priority", "ultrafast"), help="覆盖配置中的服务档位")
    parser.add_argument("--audit-only", action="store_true", help="仅回读并核验已完成的名单")
    parser.add_argument("--repair-model", help="仅对未通过项目使用的 DeepSeek 修复模型，逐次记录实际模型")
    args = parser.parse_args()
    if args.audit_only and args.limit is not None:
        parser.error("--audit-only 核验运行清单的全部 SKU，不能与 --limit 同用")
    if args.limit is not None and args.limit < 1:
        parser.error("limit must be positive")
    try:
        cfg = load(args.config)
        require("skill_version" in cfg, "此入口需要已定版的 skill_version 配置")
        data_root = args.data_root.resolve()
        if args.sku and (not args.output or (data_root / args.output).resolve() == (data_root / cfg["output"]).resolve()):
            parser.error("--sku 必须使用独立的 --output 目录")
        if args.output:
            cfg["output"] = str(args.output)
        if args.service_tier == "default":
            cfg.pop("service_tier", None)
        elif args.service_tier:
            cfg["service_tier"] = args.service_tier
        batch = Batch(cfg, data_root, sku=args.sku, repair_model=args.repair_model)
        if args.audit_only:
            summary = batch.audit()
            print(f"已回读 {summary['SKU数']} 款，需业务复核 {len(summary['需业务复核'])} 款")
            return 0
        return int(bool(batch.run(args.limit)))
    except (OSError, ValueError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
