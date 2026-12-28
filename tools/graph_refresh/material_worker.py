"""Run the existing candidate generator and independent replay as the factory account."""
import base64
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile


def execute(home, request):
    if os.geteuid() == 0 or Path.home().resolve() != home.resolve():
        raise ValueError("Expected an isolated factory account")
    release = (home / "deploy/current").resolve(strict=True)
    if (release / "SOURCE_COMMIT").read_text().strip() != request["release"]:
        raise ValueError("Factory version changed")
    os.chdir(release)
    env = dict(HOME=str(home), PYTHONPATH=str(home / "runtime/python-libs"), PYTHONDONTWRITEBYTECODE="1",
               OPENCLAW_CONFIG_PATH=str(home / "config/openclaw.json"),
               OPENCLAW_STATE_DIR=str(home / "data/openclaw-state"),
               PATH=str(home / "runtime/node/bin") + ":/usr/bin:/bin")
    python = home / "runtime/onnx/bin/python3"
    scripts = release / "tools/sku_profiles"
    job = Path(tempfile.mkdtemp(prefix="weekly-profile-", dir=home / "data"))
    for name, encoded in request["files"].items():
        dest = job / name
        if not dest.resolve().is_relative_to(job):
            raise ValueError("Invalid source path")
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as stream:
            stream.write(base64.b64decode(encoded, validate=True))
    plan = job / "deployment.json"
    sha = hashlib.sha256(plan.read_bytes()).hexdigest()
    key = json.loads(plan.read_bytes())["run_id"]
    if sha != request["deployment"] or not key.startswith("weekly-") or not key.replace("-", "").isalnum():
        raise ValueError("Invalid profile order")
    model = dict(env)
    for token in shlex.split((home / "config/deepseek.env").read_text(), comments=True):
        if token.startswith("DEEPSEEK_") and "=" in token:
            k, value = token.split("=", 1)
            model[k] = value
    with (job / "worker.log").open("xb") as log:
        subprocess.run([python, "-B", scripts / "sku_openclaw.py", plan, sha, "--agent",
                        home / "runtime/openclaw/node_modules/.bin/openclaw", "--workspace",
                        home / "data/openclaw-workspace"], env=model, stdout=log, stderr=log, check=True, timeout=1800)
        folder = job / "candidates" / key
        report = folder / "report.json"
        pin = hashlib.sha256(report.read_bytes()).hexdigest()
        audit = subprocess.check_output([python, "-B", scripts / "sku_acceptance.py", plan, sha, pin],
                                        env=env, stderr=log, timeout=300)
    checks = json.loads(audit)
    bundles = {s: json.loads((folder / s / "bundle.json").read_bytes()) for s in checks}
    return dict(directory=str(job), report=pin, deployment=sha, checks=checks, bundles=bundles,
                report_bytes=base64.b64encode(report.read_bytes()).decode(),
                sources={s: base64.b64encode((folder / s / "bundle.json").read_bytes()).decode() for s in checks})


if __name__ == "__main__":
    os.umask(0o077)
    print(json.dumps(execute(Path(sys.argv[1]), json.load(sys.stdin)), ensure_ascii=False))
