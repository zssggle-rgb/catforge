"""Prove an approved purchase release from the frozen pool and final review packets."""
from collections import defaultdict
import json
from pathlib import Path
import re
import tarfile
import tempfile
from typing import TypedDict

from acceptance import read, require, same_ids, table
from pool_job import partition, roster
from purchase_graph import Relation, build_relations
from run import digest, fingerprint
from scope import read_rosters


class Approval(TypedDict):
    decision: str
    reference: str
    report_sha256: str
    relations_sha256: str


def verify_inputs(settings):
    root = Path(settings["results"])
    plan = Path(settings["calculation"])
    approved: Approval = settings["approval"]
    require(approved["decision"] == "approved" and approved["reference"].strip()
            and digest(root / "pool-report.json") == approved["report_sha256"], "未确认本次选购发布范围")
    report = read(root / "pool-report.json")
    calc = read(plan)
    require(calc["action"] == "review_model_pool" and calc["mode"] == report["mode"] == "decisions"
            and report["status"] in ("blocked", "pending_business_review", "passed")
            and report["run_id"] == calc["run_id"] == settings["run_id"]
            and report["deployment_sha256"] == digest(plan)
            and set(settings["previous"]) == calc["categories"].keys() == report["categories"].keys()
            and report["categories"] and all(re.fullmatch("[A-Z][A-Z0-9_]*", c) for c in report["categories"]),
            "计算部署与选购报告不符")
    graph = report["purchase_graph"]
    require(graph["coverage_met"] is True and graph["below_three"] == graph["zero"] == 0
            and graph["sha256"] == approved["relations_sha256"] == digest(root / "pool-relations.jsonl")
            and report["sku_sha256"] == digest(root / "pool-skus.csv")
            and digest(Path(calc["workbook"])) == report["workbook_sha256"] == calc["workbook_sha256"],
            "选购覆盖不足或发布文件已变化")
    return root, calc, report


def _packets(root, original, report, temp):
    """Read only the three expected files per shard. Never unpack archive-supplied paths."""
    expected = {}
    for code, category in report["categories"].items():
        for brand, item in category["brands"].items():
            folder = Path(item["ranking"])
            relative = folder.relative_to(original).as_posix()
            prefix = f"{code}/{fingerprint(brand)[:24]}/rank"
            require(re.fullmatch(prefix + "(/复算/[0-9a-f]{16})?", relative)
                    and item["brand"] == brand and item["choice_review_sha256"], "品牌分片或复核回执不符")
            target = temp / relative
            target.mkdir(parents=True)
            item["ranking"] = str(target)
            for name in ("运行摘要.json", "选购方案候选.json", "选购方案复核.json"):
                expected[relative + "/" + name] = target / name
    archive = root / "review-evidence.tar.gz"
    if archive.is_file():
        with tarfile.open(archive, "r|gz") as source:
            for member in source:
                name = member.name.removeprefix("./")
                if name in expected:
                    require(member.isfile(), "发布证据须为普通文件")
                    expected.pop(name).write_bytes(source.extractfile(member).read())
        require(not expected, "缺少分片复核原件")
    else:
        for name, target in expected.items():
            target.write_bytes((root / name).read_bytes())


def replay(root, calc, report, rows):
    """The only admissible edges are those reproducible from signed final verdicts."""
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        replayed = json.loads(json.dumps(report))
        _packets(root, Path(calc["output"]), replayed, temp)
        counts = ("choice_count", "choice_pass", "task_checks", "task_pass", "choice_extra", "extra_pass")
        for row in rows:
            for key in counts:
                row[key] = int(row[key])
        build_relations(temp, replayed, rows)
        require(replayed["purchase_graph"] == report["purchase_graph"], "选购复核重放与批准版本不符")
        groups = defaultdict(list)
        with (temp / "pool-relations.jsonl").open() as stream:
            for line in stream:
                edge: Relation = json.loads(line)
                groups[edge["category_code"]].append(edge)
        return groups


def validate_category(code, item, workbook, rows, results, edges):
    work, config = Path(item["work"]), Path(item["config"])
    require(digest(config) == item["config_sha256"] and digest(Path(item["binding"])) == item["binding_sha256"],
            "竞品规则或审阅绑定已变化")
    cfg = read(config)
    source = read(work / "excel-scope.json")
    records = read_rosters(workbook, source["category"], "本品机型", "机型池")["机型池"]
    inventory = read(work / "inventory.json")
    products = inventory["products"]
    pool = roster(products, records)
    require(cfg["category_code"] == code and cfg["project_id"] == item["project_id"]
            and inventory["snapshot"] == item["snapshot"] and records == source["source_rows"]["机型池"]
            and len(pool) == results["matched"] and len(records) - len(pool) == results["unmatched"],
            "发布名单、事实或品类范围改变")
    same_ids(pool, [r["sku"] for r in rows], "选购发布机型池")
    brands = {products[s]["brand"] for s in pool}
    allowed = {b: set(partition(products, pool, cfg["brand_groups"], b)["candidates"]) for b in brands}
    seen = {s: set() for s in pool}
    for edge in edges:
        a, b = edge["anchor"], edge["peer"]
        require(a in pool and b in allowed[products[a]["brand"]] and b not in seen[a]
                and edge["category_code"] == code and edge["project_id"] == item["project_id"]
                and edge["snapshot"] == item["snapshot"] and edge["review_status"] == "独立模型复核通过，待业务确认"
                and edge["types"][0] in ("直接竞品", "方案竞品", "场景竞品")
                and edge["types"][0] == edge["decision"]["kind"] + "竞品"
                and all(edge["decision"].get(k) for k in ("task", "required", "preference", "gain", "tradeoff"))
                and edge["reason"] and edge["confidence"], "选购端点、条件、类型或证据不符")
        for key, sku in (("anchor", a), ("peer", b)):
            endpoint = edge["sources"][key]
            require(endpoint["sku"] == sku and endpoint["positioning"]["evidence_id"]
                    and all(endpoint[k] == products[sku][k] for k in ("model", "brand")), "选购型号或来源不符")
        seen[a].add(b)
    require(len({(edge["period"], edge["version"]) for edge in edges}) == 1 and all(
        len(seen[row["sku"]]) == row["choice_pass"] >= 3
        and all(row[k] == products[row["sku"]][k] for k in ("model", "brand")) for row in rows),
        "版本混用、机型不符或不足三个不同的竞品")


def reviewed(settings):
    root, calc, report = verify_inputs(settings)
    rows = table(root / "pool-skus.csv")
    groups = replay(root, calc, report, rows)
    require(groups.keys() == calc["categories"].keys() == {r["category"] for r in rows}
            and len(rows) == report["subjects"] == report["purchase_graph"]["subjects"], "机型池范围不完整")
    for code, item in calc["categories"].items():
        validate_category(code, item, Path(calc["workbook"]), [r for r in rows if r["category"] == code],
                          report["categories"][code], groups[code])
    return calc, groups
