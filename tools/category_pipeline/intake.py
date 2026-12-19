"""Isolated, versioned category input. No generation, export or graph mutations."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import json
import re
from typing import Iterator, TypedDict

from run import digest, fingerprint, write_state
from intake_check import check, require, validate_source


ACTION = "intake_sku_profiles"
SCHEMA = "category-intake-v1"
ELIGIBLE = {"complete", "partial"}


class CategorySKU(TypedDict):
    schema: str
    source_sha256: str
    identity: dict
    groups: dict
    provenance: dict
    passages: dict
    point_whole: dict


@dataclass(frozen=True)
class Job:
    order: dict
    scope: dict
    source: Path
    output: Path
    rows: dict
    results: dict
    excluded: dict


def program_hash():
    folder = Path(__file__).resolve().parent
    modules = ("intake", "intake_check", "intake_openclaw", "run", "semantic", "start")
    hashes = {k: digest(folder / (k + ".py")) for k in modules}
    hashes["submit"] = digest(folder.parent / "sku_profiles/sku_openclaw.py")
    return fingerprint(hashes)


def read(path, expected=None):
    require(not path.is_symlink(), "拒绝链接文件")
    data = path.read_bytes()
    if expected is not None:
        require(sha256(data).hexdigest() == expected, f"{path.name} 摘要不符")
    return json.loads(data)


def identifier(value):
    require(isinstance(value, str) and re.fullmatch(r"[\w][\w.-]{0,119}", value), "非法批次或机型编号")
    return value


def prepare(deployment: Path, checksum: str) -> Job:
    cfg = read(deployment, checksum)
    require(set(cfg) == {"action", "run_id", "program_sha256", "source", "source_run", "report_sha256",
                         "scope", "excluded"} and cfg["action"] == ACTION, "接入登记字段不符")
    require(cfg["program_sha256"] == program_hash(), "程序版本发生变化")
    run = identifier(cfg["run_id"])
    base = (deployment.parent / cfg["source"]).resolve(strict=True)
    root = base / "candidates" / identifier(cfg["source_run"])
    require(root.resolve() == root, "封存批次目录不能重定向")
    report = read(root / "report.json", cfg["report_sha256"])
    src, results = report["order"], report["results"]
    require(report["finished"] is True and src["action"] == "build_sku_profiles"
            and src["run_id"] == root.name, "源批次未完成或不匹配")
    old = read(base / "deployment.json", src["deployment_sha256"])
    require(old["run_id"] == src["run_id"] and old["action"] == src["action"]
            and old["program_sha256"] == src["program_sha256"] and old["pipeline"]["version"] == "compact-v2"
            and not old["pipeline"].get("test_view"), "源程序或验证视图不支持")
    rows = {identifier(row["sku"]): row for row in old["scope"]}
    require(rows and len({k.casefold() for k in rows}) == len(old["scope"]) == src["count"]
            and rows.keys() == results.keys() and fingerprint(old["scope"]) == src["scope_sha256"],
            "源清单缺失、重复或增补")
    scope = cfg["scope"]
    require(set(scope) == {"project_id", "category_code", "version", "fact_snapshot"} and all(scope.values()),
            "须指定项目、品类、版本及事实快照")
    raw = old["input"]
    scope = dict(scope, manifest=raw["manifest"], brain_id=raw["brain"], source_id=raw["source"],
                 dictionary_sha256=raw["dictionary"])
    require(raw["category"] == scope["category_code"], "品类不符")
    excluded = {k: v["state"] for k, v in results.items() if v["state"] not in ELIGIBLE}
    require(excluded == cfg["excluded"] and set(excluded.values()) <= {"review", "failed"}
            and len(excluded) < len(rows), "排除清单须与封存状态一致且有可用款")
    order = dict(action=ACTION, run_id=run, deployment_sha256=checksum, program_sha256=cfg["program_sha256"],
                 report_sha256=cfg["report_sha256"], count=len(rows)-len(excluded),
                 scope_sha256=fingerprint(sorted(rows.keys()-excluded.keys())))
    return Job(order, scope, root, deployment.parent / "intake" / run, rows, results, excluded)


def project(bundle: dict, checksum: str) -> CategorySKU:
    groups = bundle["groups"]
    facts = groups["facts"]["value"]
    passages = {}
    for slot in facts["source_slots"]:
        for n, (_, _, _, quote) in enumerate(facts["origins"][slot]["anchors"], 1):
            passages[f"{slot}.{n}"] = [slot, quote]
    reverse = {s: [] for s in groups["product"]["value"]["points"]}
    for h, entry in groups["reasons"]["value"]["whole"].items():
        for s in entry["points"]:
            reverse[s].append(h)
    # Keep review metadata, not draft model proposals. The original remains addressable by SHA.
    provenance = {k: v for k, v in bundle.items() if k not in ("identity", "groups", "audit")}
    provenance["audit_sha256"] = fingerprint(bundle["audit"])
    provenance["source_conflicts"] = bundle["audit"]["conflicts"]
    return CategorySKU(schema=SCHEMA, source_sha256=checksum, identity=bundle["identity"], groups=groups,
                       provenance=provenance, passages=passages, point_whole=reverse)


def semantic_rows(doc: CategorySKU):
    """Use local IDs within this SKU only. Never infer a persona from co-occurrence."""
    g = doc["groups"]
    slots = g["facts"]["value"]["source_slots"]
    points = g["product"]["value"]["points"]
    passages = doc["passages"]

    def quotes(refs):
        return [passages[k][1] for k in refs]

    products = {s: [p["name"], p["benefit"], quotes(p["basis"])] for s, p in points.items()}
    audiences = {k: [v["title"] or v["description"], v["description"], [v["description"] or v["title"]], [], {}]
                 for k, v in slots.items() if v["kind"] == "audience_text"}
    sections = dict(audiences=audiences, tasks={}, scenes={}, criteria={})
    for r, q in g["demand"]["value"]["directions"].items():
        row = g["links"]["value"]["rows"][r]
        direct = {r + "/" + s: [points[s]["name"], q["compare"]]
                  for s, e in row["edges"].items() if e["role"] == "直接回应"}
        for ref in q["audience"]:
            a = audiences[passages[ref][0]]
            a[3].append([r, ref, passages[ref][1]])
            a[4].update(direct)
        evidence = quotes(q["refs"])
        for key, name in (("tasks", "task"), ("scenes", "scene"), ("criteria", "concern")):
            if q[name]:
                sections[key][r] = [q[name], q["question"], evidence,
                                    [q["question"], q["compare"], row["state"]], direct]
    return sections, products


def execute(deployment: Path, checksum: str, request: Path) -> dict:
    job = prepare(deployment, checksum)
    require(read(request) == job.order, "接入任务单不匹配")
    folder = job.output
    require(not folder.parent.is_symlink(), "接入目录不可重定向")
    folder.mkdir(parents=True, exist_ok=False)
    accepted, errors, counts = {}, {}, Counter()
    for sku in sorted(job.rows.keys() - job.excluded.keys()):
        source = job.source / sku
        try:
            require(not source.is_symlink(), "拒绝重定向机型目录")
            result = job.results[sku]
            data = read(source / "bundle.json", result["sha256"])
            validate_source(data, job.scope, job.rows[sku], result)
            doc = project(data, result["sha256"])
            path = folder / ("sku-" + sku + ".json")
            write_state(path, doc)
            sha = digest(path)
            counters = check(data, read(path, sha), result["sha256"])
            accepted[sku] = dict(sha256=sha, state=data["state"], counts=counters)
            counts.update(counters)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError) as exc:
            errors[sku] = f"{type(exc).__name__}: {str(exc)[:160]}"
    require(digest(job.source / "report.json") == job.order["report_sha256"]
            and digest(deployment) == checksum, "批次登记发生变化")
    ok = not errors and len(accepted) == job.order["count"]
    report = dict(schema=SCHEMA, order=job.order, source_run=job.source.name, scope=job.scope,
                  status="verified" if ok else "blocked", accepted=accepted, excluded=job.excluded,
                  errors=errors, totals=dict(counts))
    path = folder / "manifest.json"
    write_state(path, report)
    return receipt(report, digest(path))


def receipt(report, sha):
    return dict(run_id=report["order"]["run_id"], status=report["status"], manifest_sha256=sha,
                accepted=len(report["accepted"]), excluded=len(report["excluded"]), errors=len(report["errors"]))


def verified_materials(manifest: Path, checksum: str) -> Iterator[CategorySKU]:
    """Category consumer. Validate the entire signed-off set before yielding its first member."""
    report = read(manifest, checksum)
    rows, order = report["accepted"], report["order"]
    require(report["schema"] == SCHEMA and report["status"] == "verified" and not report["errors"]
            and rows and len(rows) == order["count"] and fingerprint(sorted(rows)) == order["scope_sha256"]
            and not rows.keys() & report["excluded"].keys(), "不完整批次禁止交接")
    for sku, row in rows.items():
        path = manifest.parent / ("sku-" + identifier(sku) + ".json")
        require(not path.is_symlink() and digest(path) == row["sha256"], "接入结果变更")
    for sku, row in rows.items():
        doc = read(manifest.parent / ("sku-" + sku + ".json"), row["sha256"])
        require(doc["identity"]["sku"] == sku and doc["schema"] == SCHEMA
                and all(doc["identity"][k] == v for k, v in report["scope"].items()), "品类材料身份不符")
        yield doc
