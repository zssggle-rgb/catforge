"""Factory uid only. Run the same SKU and category orders, with no deployment access."""
import os
from pathlib import Path
import shlex
import subprocess
import sys

from category_flow import Job, STAGES
from recompute_evidence import Frozen
from tools.metric_graph.sources import require
from .category_inputs import prepare
from .engine import digest
from .sources import read


def execute(home, job, key, commit):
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
    pin = digest(plan)
    require(read(plan)["run_id"] == key, "Wrong SKU job")
    scripts = root / "tools/sku_profiles"
    workspace = home / "data/openclaw-workspace"
    agent = home / "runtime/openclaw/node_modules/.bin/openclaw"
    for token in shlex.split((home / "config/deepseek.env").read_text(), comments=True):
        if token.startswith("DEEPSEEK_") and "=" in token:
            k, value = token.split("=", 1)
            os.environ[k] = value
    env = {k: v for k, v in os.environ.items() if not k.startswith("DEEPSEEK_")}
    target = job / "candidates" / key / "report.json"
    if not target.exists() or not read(target)["finished"]:
        subprocess.run([sys.executable, "-B", scripts / "sku_openclaw.py", plan, pin,
                        "--agent", agent, "--workspace", workspace], check=True)
    checks = subprocess.check_output([sys.executable, "-B", scripts / "sku_acceptance.py",
                                      plan, pin, digest(target)], env=env)
    (job / "verify.json").write_bytes(checks)
    flow = Job.load(job, home, commit)
    for stage in STAGES:
        flow.run(stage, workspace, agent)


if __name__ == "__main__":
    os.umask(0o077)
    execute(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
