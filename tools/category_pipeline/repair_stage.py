"""Replay the existing generator for the exact objects named in a review report."""

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile

from acceptance import read, require
from run import Pipeline, digest, write_state
from stages import CODE


def replay(plan, feedback):
    pipeline = Pipeline(plan)
    work = pipeline.workspace
    note = read(feedback)
    checkpoint = pipeline.status()["stages"][note["stage"]]
    require(note["status"] == "needs_repair" and note["run_id"] == pipeline.config["run_id"]
            and note["input_signature"] == checkpoint["signature"], "反馈与当前失败阶段不符")
    require(note["stage"] == "competitors" and note["targets"], "该阶段未提供可定向重算的对象")
    if str(CODE) not in sys.path:
        sys.path.insert(0, str(CODE))
    from tools.sku_competition.competition import run as score

    scope = read(work / "excel-scope.json")
    records = []
    for target in note["targets"]:
        name = target["binding"]
        require(Path(name).name == name and name.startswith("rank-brand-") and name.endswith("-bind.json"),
                "竞品反馈的生成绑定不符")
        binding = read(work / name)
        folder = Path(binding["output"])
        require(binding["brand"] == target["brand"] and set(target["skus"]) <= set(scope["anchors"])
                and digest(folder / "逐对候选核验.csv") == target["audit_sha256"], "反馈引用了旧竞品计算结果")
        attempt = Path(tempfile.mkdtemp(prefix="competitors-", dir=feedback.parent))
        scoped = work / (attempt.name + "-bind.json")
        try:
            write_state(scoped, dict(binding, output=str(attempt)))
            score(work / "competition-config.json", scoped, anchor_skus=target["skus"])
        finally:
            scoped.unlink(missing_ok=True)
        write_state(attempt / name.replace("rank-", "competitor-", 1), {"review": str(attempt)})
        records.append(dict(brand=binding["brand"], folder=str(attempt), skus=target["skus"], binding=name))
    return dict(run_id=note["run_id"], feedback_sha256=digest(feedback),
                timestamp=datetime.now(timezone.utc).isoformat(), rankings=records)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("plan", "feedback", "receipt"):
        cli.add_argument("--" + arg, type=Path, required=True)
    options = cli.parse_args()
    write_state(options.receipt, replay(options.plan, options.feedback))
