"""Factory uid only. Run the same SKU and category orders, with no deployment access."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

from tools.metric_graph.sources import require
from .category_inputs import prepare
from .engine import digest, write
from .sources import read


def retry_incomplete(job, plan, report):
    """Resubmit once for transport-truncated JSON, never for business disagreements."""
    cfg = read(plan)
    batch = read(report)
    run = cfg["run_id"]
    require(report.parent.name == batch["order"]["run_id"] == run and batch["finished"]
            and batch["results"].keys() == {r["sku"] for r in cfg["scope"]}, "Wrong resubmission scope")
    failed = []
    for sku, item in batch["results"].items():
        if item["state"] in ("complete", "partial"):
            continue
        folder = report.parent / sku
        data = read(folder / "bundle.json")
        receipt = read(folder / "receipt.json")
        require(data.get("state") == item["state"] == "review" and data.get("blocked") == "compact"
                and "未收到完整 JSON" in data.get("reason", "")
                and digest(folder / "bundle.json") == item["sha256"] == receipt["sha256"]
                and receipt["order"] == batch["order"], "Unresolved SKU evidence")
        failed.append(receipt["metrics"]["issued"])
    if not failed:
        return False
    remaining = cfg["pipeline"].get("limit", 10) - max(failed)
    require(remaining >= 5, "Not enough remaining calls for independent verification")
    history = job / "incomplete"
    history.mkdir()
    shutil.copyfile(plan, history / plan.name)
    prior = history / run
    report.parent.rename(prior)
    report.parent.mkdir()
    shutil.copyfile(prior / report.name, report)
    for sku, item in batch["results"].items():
        if item["state"] in ("complete", "partial"):
            dest = report.parent / sku
            dest.mkdir()
            shutil.copyfile(prior / sku / "receipt.json", dest / "receipt.json")
            shutil.copytree(prior / sku / "calls", dest / "calls")
    cfg["pipeline"]["limit"] = remaining
    write(plan, dict(cfg, reuse_from=run, run_id=run + "-retry"))
    return True


def execute(home, job, key, commit):
    from category_flow import Job, STAGES
    from recompute_evidence import Frozen

    root = Path(__file__).resolve().parents[2]
    require(os.geteuid() != 0 and Path.home().resolve() == home.resolve()
            and job.resolve().parents[1] == (home / "data").resolve()
            and (root / "SOURCE_COMMIT").read_text().strip() == commit, "Wrong account or version")
    params = read(job / "job.json")
    source = params["graph"]
    frozen = Frozen(Path(source["path"]), source["sha256"])
    plan = job / "deployment.json"
    if not plan.exists():
        prepare(job, frozen, key, params["engine"], params["control"])
    scripts = root / "tools/sku_profiles"
    workspace = home / "data/openclaw-workspace"
    agent = home / "runtime/openclaw/node_modules/.bin/openclaw"
    for token in shlex.split((home / "config/deepseek.env").read_text(), comments=True):
        if token.startswith("DEEPSEEK_") and "=" in token:
            k, value = token.split("=", 1)
            os.environ[k] = value
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEEPSEEK_")}
    for attempt in range(2):
        name = read(plan)["run_id"]
        require(name == key or (name == key + "-retry" and (job / "incomplete").is_dir()), "Wrong SKU job")
        pin = digest(plan)
        target = job / "candidates" / name / "report.json"
        if not target.exists() or not read(target)["finished"]:
            result = subprocess.run([sys.executable, "-B", scripts / "sku_openclaw.py", plan, pin,
                                     "--agent", agent, "--workspace", workspace])
            if result.returncode != 2 or attempt or name != key:
                result.check_returncode()
        if name == key and retry_incomplete(job, plan, target):
            continue
        break
    checks = subprocess.check_output([sys.executable, "-B", scripts / "sku_acceptance.py",
                                      plan, pin, digest(target)], env=env)
    (job / "verify.json").write_bytes(checks)
    flow = Job.load(job, home, commit)
    for stage in STAGES:
        flow.run(stage, workspace, agent)


if __name__ == "__main__":
    os.umask(0o077)
    execute(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
