"""One OpenClaw registration and final acknowledgement for a fixed candidate batch."""

import argparse
from collections import Counter
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

from analysis import digest, packed, require
from sku_batch import Batch
from sku_checkpoint import atomic, read


def acknowledgement(batch, report, checksum):
    """Bind all per-SKU outcomes without asking the agent to transcribe hundreds of rows."""
    results = report["results"]
    require(report["order"] == batch.order and results.keys() == batch.rows.keys(), "回读批次或范围不符")
    return dict(run_id=batch.order["run_id"], finished=report["finished"], report_sha256=checksum,
                count=len(results), counts=dict(Counter(row["state"] for row in results.values())))


def submit(agent, workspace, folder, session, phase, payload, *, task="单款画像"):
    name = f"{session}-{phase}.json"
    path = workspace / name
    target = folder / (phase + ".json")
    request = ("只使用一次 write 工具，在工作区根目录新建 " + name +
               "，原样写入以下 JSON 对象。只回复文件名和是否成功。\n" + packed(payload))
    message = (f"提交已登记的 CatForge {task}批次，执行器将按登记范围处理、检查并汇总。不得改范围。"
               if phase == "order" else "核收 CatForge 执行器的最终批次状态。不得改写结果或再派任务。")
    if not target.exists():
        require(not path.exists() and not path.is_symlink(), "任务文件已被占用")
        env = {k: v for k, v in os.environ.items() if not k.startswith("DEEPSEEK_")}
        with (folder / (phase + ".log")).open("ab") as err:
            proc = subprocess.run([str(agent), "agent", "--session-key", "agent:main:" + session,
                                   "--thinking", "off", "--timeout", "120", "--json", "-m", message + request],
                                  stdout=subprocess.PIPE, stderr=err, check=True, env=env, cwd=Path.home(),
                                  timeout=150)
        response = json.loads(proc.stdout)
        atomic(target, response)
    answer = read(target)
    require(answer["status"] == "ok" and answer["result"]["meta"]["toolSummary"] ==
            dict(calls=1, tools=["write"], failures=0) and read(path) == payload, "OpenClaw 回执与登记内容不符")
    return path


def execute(deployment, checksum, agent, workspace):
    batch = Batch(deployment, checksum)
    session = batch.order["run_id"]
    folder = deployment.parent / "orders" / session
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        request = submit(agent, workspace, folder, session, "order", batch.order)
        start = Path(__file__).resolve().parents[1] / "category_pipeline/start.py"
        command = [sys.executable, "-B", str(start), str(deployment), "--await-sku-order", checksum,
                   "--request", str(request)]
        path = batch.out / "report.json"
        if not (folder / "ack.json").exists():
            for turn in range(2):
                print("worker", session, turn, flush=True)
                rc = subprocess.call(command)
                if rc in (0, 2) or not path.is_file() or read(path)["finished"]:
                    break
        data = path.read_bytes()
        payload = acknowledgement(batch, json.loads(data), digest(data))
        submit(agent, workspace, folder, session, "ack", payload)
        require(digest(path.read_bytes()) == payload["report_sha256"], "签收期间报告变化")
        print(packed(payload), flush=True)
        return payload["finished"] and set(payload["counts"]) <= {"complete", "partial"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    if not execute(args.deployment.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve()):
        raise SystemExit(2)
