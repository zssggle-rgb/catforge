"""One OpenClaw order and one receipt for a sealed category intake."""
import argparse
import fcntl
from pathlib import Path
import subprocess
import sys

from intake import prepare, read, receipt, require, verified_materials
from run import digest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sku_profiles"))
from sku_openclaw import submit


def execute(deployment, checksum, agent, workspace):
    job = prepare(deployment, checksum)
    session = job.order["run_id"]
    folder = deployment.parent / "orders" / session
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        request = submit(agent, workspace, folder, session, "order", job.order, task="品类接入")
        report = job.output / "manifest.json"
        if not report.exists():
            worker = Path(__file__).with_name("start.py")
            proc = subprocess.run([sys.executable, "-B", str(worker), str(deployment), "--await-intake-order",
                                   checksum, "--request", str(request)], check=False)
            require(proc.returncode in (0, 2) and report.is_file(), "接入执行中断，未产生清单")
        stamp = digest(report)
        data = read(report, stamp)
        require(data["order"] == job.order, "回读批次不符")
        if data["status"] == "verified":
            require(sum(1 for _ in verified_materials(report, stamp)) == job.order["count"], "交接数量不一致")
        status = receipt(data, stamp)
        submit(agent, workspace, folder, session, "ack", status, task="品类接入")
        return status["status"] == "verified"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("deployment", type=Path)
    parser.add_argument("checksum")
    parser.add_argument("--agent", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    if not execute(args.deployment.resolve(), args.checksum, args.agent.absolute(), args.workspace.resolve()):
        raise SystemExit(2)
