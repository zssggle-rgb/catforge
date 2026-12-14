"""Storage budgets and content identities for registered model-pool runs."""
import contextlib
from dataclasses import dataclass
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

from run import digest, fingerprint

DETAILS = re.compile(r"[A-Z][A-Z0-9_]*/[a-f0-9]{24}/rank/(复算/[a-f0-9]{16}/)?"
                     r"(逐对候选核验\.csv(\.gz)?|逐款竞品全榜\.csv)")


def regular(path):
    if (not path.is_absolute() or path.resolve() != path or not path.is_file()
            or path.stat().st_nlink != 1):
        raise ValueError(f"文件不在登记目录或包含链接 {path.name}")
    return path


@contextlib.contextmanager
def lease(path, *, exclusive=False):
    with regular(Path(path)).open("rb") as lock:
        fcntl.flock(lock, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        yield


def capacity(reservations):
    """Aggregate simultaneous demands per physical filesystem, not per path."""
    volumes = {}
    for item in reservations:
        path, peak = Path(item["path"]), item["peak_bytes"]
        if not path.is_absolute() or not path.is_dir() or type(peak) is not int or peak < 0:
            raise ValueError("空间预算须使用有效目录和非负字节数")
        key = str(path.stat().st_dev)
        total, _, free = shutil.disk_usage(path)
        volume = volumes.setdefault(key, dict(total=total, free=free, peak=0,
                                              reserve=max((total * 15 + 99) // 100, 10 << 30)))
        volume["free"] = min(volume["free"], free)
        volume["peak"] += peak
        if volume["free"] - volume["peak"] < volume["reserve"]:
            raise ValueError("预计剩余空间不足，保留查询和回滚空间")
    return volumes


def database_usage(brain):
    # PG checks EXECUTE even when the protected function is in an unused CASE arm.
    usage = json.loads(brain.sql("""
        SELECT json_build_object('database_bytes',pg_database_size(current_database()),
          'index_bytes',(SELECT coalesce(sum(pg_indexes_size(relid)),0) FROM pg_stat_user_tables),
          'estimated_dead_rows',(SELECT coalesce(sum(n_dead_tup),0) FROM pg_stat_user_tables),
          'last_autovacuum',(SELECT max(last_autovacuum) FROM pg_stat_user_tables),
          'projection_bytes',(SELECT coalesce(sum(pg_total_relation_size(relid)),0)
                              FROM pg_stat_user_tables WHERE schemaname='public' AND relname IN ('pages','links')),
          'can_list_wal',has_function_privilege(current_user,'pg_catalog.pg_ls_waldir()','EXECUTE'),
          'wal_written', (SELECT wal_bytes FROM pg_stat_wal))"""))
    usage["wal_bytes"] = (int(brain.sql("SELECT coalesce(sum(size),0) FROM pg_catalog.pg_ls_waldir()"))
                          if usage.pop("can_list_wal") else None)
    return usage


def artifacts(root):
    """Only direct, regenerable CSV outputs in an isolated pool run are disposable."""
    keep, details = {}, {}
    for path in sorted(root.rglob("*")):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            if not re.fullmatch(r"[A-Z][A-Z0-9_]*/[a-f0-9]{24}/(facts|market-criteria.json)", name):
                raise ValueError("输出目录有未登记的链接")
            keep[name] = str(path.resolve(strict=True))
        elif not path.is_dir() and name not in ("pool-report.json", "pool-storage.json", "pool-retired.json"):
            collection = details if DETAILS.fullmatch(name) else keep
            collection[name] = [digest(regular(path)), path.stat().st_size]
    return fingerprint(keep), details


def impact(old, new):
    """Each digest covers all subjects and potential rivals, including non-winners."""
    return {code: ("withdraw" if code not in new else "reuse" if new[code] and old.get(code) == new[code]
                   else "full_category") for code in sorted(old.keys() | new.keys())}


def pool_inputs(settings, parent, code_root):
    """Rebuild only input bindings. Never infer equivalence from an old rank."""
    from pool_job import prepare_category, reuse_review_cache
    if str(code_root) not in sys.path:
        sys.path.insert(0, str(code_root))
    from tools.sku_competition.competition import load

    program = (code_root / "SOURCE_COMMIT").read_text().strip()
    if program != settings["program"] or not re.fullmatch("[0-9a-f]{40}", program):
        raise ValueError("机型池程序版本与登记不符")
    result = {}
    workbook = Path(settings["workbook"])
    if digest(workbook) != settings["workbook_sha256"]:
        raise ValueError("复算工作簿已改变")
    with tempfile.TemporaryDirectory(dir=parent) as staging:
        temp = Path(staging)
        mode = settings["mode"] if settings["mode"] != "audit" else None
        for code, item in settings["categories"].items():
            jobs, _, _ = prepare_category(code, item, workbook, settings["workbook_sha256"], temp, mode,
                                          compact_audits=settings.get("compact_audits") is True)
            # The common review chain and all profiles are identical across the brand shards.
            rank, config, *_ = jobs[0]
            _, _, _, _, _, _, _, _, _, _, _, _, upstream, _, _ = load(config, rank)
            inputs = {}
            for file in sorted((temp / code).rglob("*.json")):
                if file.name == "rank-brand-1-bind.json":
                    continue  # run-specific absolute output and scope paths
                inputs[file.relative_to(temp).as_posix()] = digest(file)
            for name in item.get("prior_rejections", {}):
                receipt = Path(name).parent / "运行摘要.json"
                inputs[str(receipt)] = digest(regular(receipt))
            result[code] = fingerprint([program, mode, settings["workbook_sha256"], item, inputs, upstream])
        if settings.get("prior_cache"):
            source = settings["prior_cache"]
            reuse_review_cache(source, temp, settings["workbook_sha256"], result, validate_only=True)
            base = Path(source["directory"])
            for code in result:
                result[code] = fingerprint([result[code], source, digest(regular(base / "pool-report.json")),
                                            digest(regular(base / code / "pool.json"))])
    return result


@dataclass(frozen=True)
class Inventory:
    inputs: dict
    retained: str
    details: dict

    @classmethod
    def verify(cls, root, report, *, recovering=False):
        file = regular(root / "pool-storage.json")
        if digest(file) != report["storage_sha256"]:
            raise ValueError("机型池文件清单已改变")
        record = cls(**json.loads(file.read_bytes()))
        retained, details = artifacts(root)
        marker = root / "pool-retired.json"
        if marker.exists():
            retired = json.loads(regular(marker).read_bytes())
            if (retired["storage_sha256"] != report["storage_sha256"]
                    or retired["report_sha256"] != digest(regular(root / "pool-report.json"))
                    or retired["details_sha256"] != fingerprint(record.details)
                    or not (retired["status"] == "verified" and not details
                            or recovering and retired["status"] == "pending"
                            and all(record.details.get(k) == v for k, v in details.items()))):
                raise ValueError("明细回收凭据异常或未完成")
        elif details != record.details:
            raise ValueError("机型池明细已改变")
        if retained != record.retained:
            raise ValueError("机型池复算材料、缓存或明细已改变")
        return record
