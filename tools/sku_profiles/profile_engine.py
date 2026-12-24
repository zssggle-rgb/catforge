"""按配置锁定的定版 skill 逐款分析 SKU，保存可追溯的运行结果。"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from analysis import PROFILE, SPLIT, digest, facts, index, make_detail, make_profile, packed, require
import compact
import five_dimensions


ROOT = Path(__file__).resolve().parents[2]
DETAIL, PROFILE_FILE = "卖点拆解.json", "选购画像.json"


def release_version(cfg):
    """Validate the selected release before reading any business input."""
    version = cfg.get("skill_version")
    require(isinstance(version, str) and re.fullmatch(r"\d+\.\d+\.\d+", version), "配置缺有效的 skill_version")
    require(cfg.get("model_io") == "five_dimensions" and cfg.get("profile_views") is True,
            "定版仅支持单次五维分析与购买决策因素输出")
    require(bool(cfg.get("skill_sha256")), "定版配置缺少 skill_sha256")
    actual = (ROOT / cfg["skill"] / "VERSION").read_text().strip()
    require(actual == version, f"配置的 skill_version {version} 与 skill 目录版本 {actual} 不一致")
    return version


def load(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            os.replace(f.name, path)
        finally:
            Path(f.name).unlink(missing_ok=True)


def save(path, value):
    write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ProviderUnavailable(RuntimeError):
    pass


class RateLimited(ProviderUnavailable):
    pass


def codex(prompt, config):
    # Each call only receives the supplied record. No workspace write or external tools required.
    with tempfile.TemporaryDirectory(prefix="catforge-model-") as folder:
        response = Path(folder) / "answer"
        command = ["codex", "exec", "--ignore-user-config", "--skip-git-repo-check", "--ephemeral",
                   "-s", "read-only", "-m", config["model"], "-c", 'model_reasoning_effort="low"',
                   "-C", folder, "-o", str(response), "-"]
        if config.get("service_tier"):
            command[2:2] = ["-c", "service_tier=" + json.dumps(config["service_tier"])]
        proc = subprocess.run(command, input=prompt, cwd=folder, text=True,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=config["timeout_seconds"])
        if proc.returncode:
            # CLI stderr echoes the entire prompt. Only retain the final diagnostic line.
            lines = [line for line in proc.stderr.splitlines() if re.search(r"error|failed|limit|quota|429|too many requests", line, re.I)]
            message = (lines[-1][:400] if lines else f"Codex 退出码 {proc.returncode}")
            if re.search(r"usage.limit|quota|unauthorized|not logged in|401|403|sign in", message, re.I):
                raise ProviderUnavailable(message)
            if re.search(r"rate.limit|429|too many requests", message, re.I):
                raise RateLimited(message)
            raise RuntimeError(message)
        value = response.read_text().strip()
        if value.startswith("```") and value.endswith("```"):
            value = value.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        return json.loads(value)


def validator(skill):
    spec = importlib.util.spec_from_file_location("sku_skill_relations", skill / "scripts/check_relations.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.check


class ProfileEngine:
    def __init__(self, cfg, data_root, worker=codex, *, sku=None):
        self.cfg, self.worker = cfg, worker
        self.out = data_root / cfg["output"]
        self.skill = ROOT / cfg["skill"]
        self.rules = (self.skill / "SKILL.md").read_text()
        self.skill_version = release_version(cfg) if "skill_version" in cfg else None
        if cfg.get("skill_sha256"):
            require(digest(self.rules.encode()) == cfg["skill_sha256"], "实际 skill 与配置指定的审阅版本不同")
        self.check = validator(self.skill)
        inv = load(data_root / cfg["inventory"])
        research = load(data_root / cfg["research"])
        self.scope = research["scope"]
        for field in ("category_code", "project_id"):
            require(self.scope[field] == cfg[field], f"调研 {field} 与配置不符")
        require(inv["snapshot"] == self.scope["snapshot"], "事实和行业研究快照不一致")
        self.research_id = research["run_id"]
        self.products = inv["products"]
        self.order = sorted(self.products)
        require(len(self.order) == cfg["expected_count"] and self.order, "名单数与配置不符")
        require(all(re.fullmatch(r"[A-Za-z0-9_-]+", key) for key in self.order), "SKU 编号不能作为路径")
        self.knowledge = index(research["knowledge"], "id")
        self.previous = {key: data_root / name for key, name in cfg.get("previous_details", {}).items()}
        require(self.previous.keys() <= self.products.keys(), "对照 SKU 不在本批")
        if sku is not None:
            require(sku in self.products, f"清单内没有 SKU {sku}")
            self.order = [sku]
        self.compact = cfg.get("model_io", "full") == "compact"
        self.five_dimensions = cfg.get("model_io") == "five_dimensions"
        require(cfg.get("model_io", "full") in ("full", "compact", "five_dimensions"), "未知 model_io")
        self.manifest = {
            "project_id": cfg["project_id"], "category_code": cfg["category_code"], "snapshot": inv["snapshot"],
            "sku_order": self.order, "model": cfg["model"], "skill_sha256": digest(self.rules.encode()),
            "input_sha256": digest(packed(self.products).encode()), "research_sha256": digest(packed(research).encode()),
            "pipeline_sha256": digest(Path(__file__).read_bytes() + Path(__file__).with_name("analysis.py").read_bytes()
                                      + (self.skill / "scripts/check_relations.py").read_bytes()),
            "previous_sha256": {key: digest(path.read_bytes()) for key, path in self.previous.items()},
            "source_tables": [cfg["statement_source"], cfg["parameter_source"]],
        }
        if self.compact:
            self.manifest["model_io"] = "compact"
            self.manifest["compact_sha256"] = digest(Path(compact.__file__).read_bytes())
        if self.five_dimensions:
            self.manifest.update(model_io="five_dimensions", service_tier=cfg.get("service_tier", "default"),
                                 profile_views=cfg.get("profile_views", False),
                                 wire_sha256=digest(Path(five_dimensions.__file__).read_bytes() + Path(compact.__file__).read_bytes()))
        if self.skill_version:
            self.manifest["skill_version"] = self.skill_version

    def cached_result(self, sku):
        """Match a released result to its successful receipt and current scope."""
        if not self.skill_version:
            return False
        folder = self.out / sku
        try:
            receipt = load(folder / "执行记录.json")
            if receipt.get("state") != "已校验" or receipt.get("sku") != sku:
                return False
            raw = (folder / "五维分析.json").read_bytes()
            if digest(raw) != receipt.get("original_sha256"):
                return False
            row = json.loads(raw)
            return (row["sku"] == sku and row["fact_snapshot"] == self.scope["snapshot"]
                    and row["project_id"] == self.cfg["project_id"] and row["category_code"] == self.cfg["category_code"]
                    and row["model"] == self.products[sku]["model"] and row["brand"] == self.products[sku]["brand"]
                    and row["skill_version"] == receipt["skill_version"] == self.skill_version
                    and row["skill_sha256"] == receipt["skill_sha256"] == self.manifest["skill_sha256"]
                    and receipt["attempts"][-1].get("result") == "ok")
        except (FileNotFoundError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            return False

    def process(self, sku):
        folder = self.out / sku
        receipt_path = folder / "执行记录.json"
        receipt = load(receipt_path) if receipt_path.exists() else {"sku": sku, "attempts": []}
        require(receipt.get("sku") == sku and isinstance(receipt.get("attempts"), list), f"{sku} 执行记录无效")
        reuse = self.cached_result(sku) if self.skill_version else False
        product = self.products[sku]
        base = dict(facts(product, self.cfg, sku), sku=sku, model=product["model"], brand=product["brand"],
                    series=product.get("sub_brand"), fact_snapshot=self.scope["snapshot"],
                    project_id=self.scope["project_id"], category_code=self.scope["category_code"],
                    version=self.out.name, industry_version=self.scope["version"], industry_research_id=self.research_id,
                    skill_sha256=self.manifest["skill_sha256"], review_status="candidate")
        if self.skill_version:
            base["skill_version"] = self.skill_version
            receipt.update(skill_version=self.skill_version, skill_sha256=base["skill_sha256"])
        if self.five_dimensions:
            target = folder / "五维分析.json"
            if not self.skill_version:
                reuse = target.is_file() and digest(target.read_bytes()) == receipt.get("original_sha256")
            if not reuse:
                data, snippets = five_dimensions.inputs(base, self.knowledge)
                views = self.manifest["profile_views"]
                wire = five_dimensions.FORMAT + (five_dimensions.PROFILE_FORMAT if views else "")
                def materialize_original(answer):
                    result = five_dimensions.record(answer, base, snippets, self.knowledge)
                    return five_dimensions.add_profiles(answer, result) if views else result
                self.stage("original", wire, data, target, receipt_path, receipt,
                           materialize_original, load)
            receipt["state"] = "已校验"
            receipt["output"] = target.name
            save(receipt_path, receipt)
            return
        previous = self.previous.get(sku)
        detail_file, profile_file = folder / DETAIL, folder / PROFILE_FILE
        if detail_file.exists() and receipt.get("detail_sha256") == digest(detail_file.read_bytes()):
            self.check(detail_file, previous_path=previous)
        else:
            old = load(previous) if previous else None
            if self.compact:
                snippets = compact.excerpts(base["source_slots"])
                catalog = compact.relevant_terms(base, self.knowledge, old)
                data = compact.detail_input(base, snippets, catalog, old)
                selected = {k: self.knowledge[k] for k in catalog}
                instructions = compact.SPLIT_FORMAT
                def materialize(answer):
                    return make_detail(compact.expand_detail(answer, snippets), base, selected)
            else:
                catalog = {key: [r["title"], r["result"], r["use"]] for key, r in self.knowledge.items()}
                data = dict(base, industry_knowledge=catalog)
                instructions = SPLIT
                def materialize(answer):
                    return make_detail(answer, base, self.knowledge)
            if old and not self.compact:
                data["previous"] = {key: old[key] for key in ("items", "relations")}
            self.stage("detail", instructions, data, detail_file, receipt_path, receipt, materialize,
                       lambda path: self.check(path, previous_path=previous))
        detail = load(detail_file)
        if profile_file.exists() and receipt.get("profile_sha256") == digest(profile_file.read_bytes()):
            self.check(detail_file, profile_file, previous)
        else:
            self.stage("profile", compact.PROFILE_FORMAT if self.compact else PROFILE,
                       compact.profile_input(detail) if self.compact else detail, profile_file, receipt_path, receipt,
                       lambda x: make_profile(compact.expand_profile(x, detail) if self.compact else x,
                                              detail, receipt["detail_sha256"]),
                       lambda path: self.check(detail_file, path, previous))
        receipt["validation"] = self.check(detail_file, profile_file, previous)
        receipt["state"] = "已校验"
        save(receipt_path, receipt)

    def stage(self, name, instructions, data, target, receipt_path, receipt, materialize, validate):
        rules = self.rules
        if self.compact:
            first, sep, second = rules.partition("## 第二步")
            if sep:
                rules = first if name == "detail" else sep + second
        prompt = rules + "\n" + instructions + "\n只返回 JSON，不调用工具。\n本款输入：\n" + packed(data)
        feedback = ""
        previous_answer = None
        tmp = target.with_suffix(".pending.json")
        for _ in range(self.cfg["attempts"]):
            start = time.monotonic()
            attempt = {"stage": name, "started": now(), "prompt_bytes": len((prompt + feedback).encode())}
            receipt["attempts"].append(attempt)
            receipt["state"] = name
            save(receipt_path, receipt)
            answer = None
            try:
                answer = self.worker(prompt + feedback, self.cfg)
                attempt["reply_bytes"] = len(packed(answer).encode())
                if self.compact and isinstance(answer, dict) and set(answer) == {"edits"}:
                    answer = compact.apply_edits(previous_answer, answer["edits"])
                save(tmp, materialize(answer))
                validate(tmp)
                os.replace(tmp, target)
                receipt[name + "_sha256"] = digest(target.read_bytes())
                if name == "detail":
                    receipt.pop("profile_sha256", None)
                attempt["result"] = "ok"
                return
            except (RuntimeError, ValueError, KeyError, TypeError, AttributeError, IndexError, subprocess.TimeoutExpired) as exc:
                attempt["error"] = str(exc)[:600]
                receipt["state"] = "待重试"
                if isinstance(exc, ProviderUnavailable):
                    raise
                feedback = "\n上次输出的校验错误：" + attempt["error"] + "。更正后返回完整 JSON。"
                if answer is not None and isinstance(answer, dict) and "edits" not in answer:
                    previous_answer = answer
                if previous_answer is not None:
                    feedback += "\n上次输出：" + packed(previous_answer)
                    if self.compact:
                        feedback += '\n小范围修订优先只返回 {"edits":[[路径数组,新值]]}，数组从0开始，末位 "-" 表示追加。程序合并后重新执行完整校验。'
            finally:
                tmp.unlink(missing_ok=True)
                attempt["ended"] = now()
                attempt["elapsed_seconds"] = round(time.monotonic() - start, 3)
                save(receipt_path, receipt)
        raise ValueError(f"{name}: {attempt['error']}")
