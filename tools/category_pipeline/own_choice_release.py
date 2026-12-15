"""Build one immutable set of approved additional edges, bound to the original seven releases."""
import argparse
import json
from pathlib import Path
import re
import tempfile

from acceptance import read, require
from own_choice_package import package
from run import digest, write_state


def approved_batch(result, approval, source, calculations):
    require(approval.get("decision") == "approved" and approval["reference"].strip()
            and digest(result / "pool-report.json") == approval["report_sha256"]
            and digest(result / "pool-relations.jsonl") == approval["relations_sha256"],
            "未确认本次补充选购关系")
    report = read(result / "pool-report.json")
    groups = report["categories"]
    require(report["mode"] == "own_purchase_increment" and groups
            and all(re.fullmatch("[A-Z][A-Z_]*", k) for k in groups)
            and report["purchase_graph"]["coverage_met"] and report["purchase_graph"]["below_three"] == 0,
            "补充选购关系覆盖不足")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "replay"
        replay = package(source, calculations, path, groups)
        require(replay == report and digest(path / "pool-relations.jsonl") == approval["relations_sha256"]
                and digest(result / "index.json") == replay["index_sha256"]
                and digest(result / "pool-skus.csv") == replay["sku_sha256"], "重放结果与审批版本不符")
    return report


def stage(result, source, calculations, output, approval, program):
    require(re.fullmatch("[0-9a-f]{40}", program), "缺少程序版本")
    report = approved_batch(result, approval, source, calculations)
    index = read(result / "index.json")
    with (result / "pool-relations.jsonl").open(encoding="utf-8") as stream:
        relations = list(map(json.loads, stream))
    output.mkdir(parents=True, exist_ok=False)
    versions = {}
    for code, group in report["categories"].items():
        data = read(source / (code + ".json"))
        edges = [e for e in relations if e["category_code"] == code]
        require(len(edges) == group["edges"] and all(e["version"] == group["version"]
                and e["review_status"] == "独立模型复核通过，待业务确认" for e in edges), "补充关系版本不符")
        graph = dict(schema="own-purchase-v1", status="approved", approval=approval, program=program,
                     scope={k: data["scope"][k] for k in ("project_id", "category_code", "snapshot", "period")},
                     metric_sha256=group["metric_sha256"], metric_version=group["version"],
                     metric_release_sha256=data["metrics"]["edition"]["release_sha256"],
                     choice_sha256=group["choice_sha256"], index=index[code], edges=edges)
        path = output / (code + ".json")
        write_state(path, graph)
        versions[code] = digest(path)
    write_state(output / "manifest.json", dict(status="approved", approval=approval, program=program,
                                               categories=versions))
    return versions


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("result", "source", "calculations", "output", "approval"):
        parser.add_argument(name, type=Path)
    parser.add_argument("program")
    args = parser.parse_args()
    print(stage(args.result, args.source, args.calculations, args.output, read(args.approval), args.program))
