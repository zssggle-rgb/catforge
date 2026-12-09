"""Run configured CatForge commands and resume from verified on-disk checkpoints."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fingerprint(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def write_state(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    os.replace(stream.name, path)


class Pipeline:
    def __init__(self, config):
        self.config = json.loads(config.read_bytes())
        self.workspace = (config.parent / self.config["workspace"]).resolve()
        self.state_path = self.workspace / "pipeline-state.json"
        self.stages = self.config["stages"]
        self.names = set()
        for stage in self.stages:
            name = stage["name"]
            argv = stage["argv"]
            if (not re.fullmatch(r"[a-z][a-z0-9_-]*", name) or name in self.names
                    or not isinstance(argv, list) or not argv or not all(isinstance(a, str) and a for a in argv)
                    or not stage.get("outputs") or not set(stage.get("depends_on", ())) <= self.names):
                raise ValueError(f"Invalid stage, dependency order, command or outputs: {name}")
            self.names.add(name)
        if not self.names:
            raise ValueError("Pipeline needs at least one stage")

    def status(self):
        if self.state_path.exists():
            state = json.loads(self.state_path.read_bytes())
            if state["run_id"] != self.config["run_id"]:
                raise ValueError("The working directory is reserved for a different run ID")
            return state
        return {"run_id": self.config["run_id"], "stages": {}}

    def files(self, paths):
        return {name: digest(self.workspace / name) for name in paths}

    def outputs(self, stage):
        outputs = self.files(stage["outputs"])
        for path, expected in stage.get("checks", {}).items():
            if path not in outputs:
                raise ValueError(f"Verification receipt is not a declared output: {path}")
            receipt = json.loads((self.workspace / path).read_bytes())
            if any(receipt.get(key) != value for key, value in expected.items()):
                raise ValueError(f"Verification receipt does not match expected fields: {path}")
        return outputs

    def run(self, until=None):
        if until is not None and until not in self.names:
            raise ValueError(f"Unknown stopping stage: {until}")
        self.workspace.mkdir(parents=True, exist_ok=True)
        with (self.workspace / ".pipeline.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = self.status()
            logs = self.workspace / "logs"
            logs.mkdir(exist_ok=True)
            checkpoints = state["stages"]
            for stage in self.stages:
                required = stage.get("approval_receipt")
                if required and not (self.workspace / required).is_file():
                    checkpoints[stage["name"]] = {"status":"awaiting_confirmation","receipt":required}
                    write_state(self.state_path,state)
                    break
                try:
                    self.run_stage(state, checkpoints, stage, logs)
                except RuntimeError:
                    command=self.config.get("failure_report")
                    if command and stage["name"]!="acceptance":
                        with (logs/"acceptance-diagnostic.log").open("ab") as log:
                            subprocess.run(command,cwd=self.workspace,stdout=log,stderr=subprocess.STDOUT,check=False)
                    raise
                if stage["name"] == until:
                    break
        return state

    def run_stage(self, state, checkpoints, stage, logs):
        name = stage["name"]
        old = checkpoints.get(name, {})
        argv = [item.replace("{workspace}", str(self.workspace)) for item in stage["argv"]]
        log = logs / (name + ".log")
        started = datetime.now(timezone.utc)
        current = {"status": "running", "started_at": started.isoformat(), "log": str(log)}
        try:
            signature = fingerprint({"stage": stage, "inputs": self.files(stage.get("inputs", [])),
                                     "upstream": {key: checkpoints[key]["signature"] for key in stage.get("depends_on", ())},
                                     "upstream_outputs": {key: checkpoints[key]["outputs"] for key in stage.get("depends_on", ())}})
            current["signature"] = signature
            if not stage.get("always_run") and old.get("status") == "verified" and old["signature"] == signature:
                try:
                    if old["outputs"] == self.outputs(stage):
                        return
                except (OSError, ValueError):
                    pass
            checkpoints[name] = current
            write_state(self.state_path, state)
            with log.open("ab") as stream:
                stream.write(f"\n{started.isoformat()} {name}\n".encode())
                stream.flush()
                proc = subprocess.run(argv, cwd=self.workspace, stdout=stream, stderr=subprocess.STDOUT, check=False)
            current["exit_code"] = proc.returncode
            if proc.returncode:
                raise RuntimeError(f"Command exited with {proc.returncode}")
            current.update(status="verified", outputs=self.outputs(stage))
        except (OSError, ValueError, RuntimeError) as exc:
            current.update(status="failed", error=str(exc))
            raise RuntimeError(f"{name}: {exc}; see {log}") from None
        finally:
            if checkpoints.get(name) is current or current["status"] == "failed":
                checkpoints[name] = current
                current["finished_at"] = datetime.now(timezone.utc).isoformat()
                write_state(self.state_path, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True, type=Path)
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--status", action="store_true")
    selection.add_argument("--until")
    args = parser.parse_args()
    try:
        pipeline = Pipeline(args.config)
        print(json.dumps(pipeline.status() if args.status else pipeline.run(args.until), ensure_ascii=False))
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
