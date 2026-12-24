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

    def signature(self, stage, checkpoints):
        parents = stage.get("depends_on", ())
        return fingerprint(dict(stage=stage, inputs=self.files(stage.get("inputs", [])),
                                upstream={key: checkpoints[key]["signature"] for key in parents},
                                upstream_outputs={key: checkpoints[key]["outputs"] for key in parents}))

    def run(self, until=None, resume_review=None):
        if until is not None and until not in self.names:
            raise ValueError(f"Unknown stopping stage: {until}")
        review = self.config.get("stage_review", {})
        if resume_review and (until or resume_review not in review.get("stages", ())):
            raise ValueError("定向复验须指定配置中的一个复核阶段")
        self.workspace.mkdir(parents=True, exist_ok=True)
        with (self.workspace / ".pipeline.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            state = self.status()
            logs = self.workspace / "logs"
            logs.mkdir(exist_ok=True)
            checkpoints = state["stages"]
            before_resume = bool(resume_review)
            for stage in self.stages:
                name = stage["name"]
                if before_resume and name != resume_review:
                    existing = checkpoints.get(name, {})
                    if (existing.get("status") != "verified" or existing.get("outputs") != self.outputs(stage)
                            or existing.get("signature") != self.signature(stage, checkpoints)):
                        raise ValueError(f"定向复验的上游断点不可复用：{name}")
                    continue
                before_resume = False
                required = stage.get("approval_receipt")
                if required and not (self.workspace / required).is_file():
                    checkpoints[stage["name"]] = {"status":"awaiting_confirmation","receipt":required}
                    write_state(self.state_path,state)
                    break
                try:
                    if name in review.get("stages", ()):
                        self.run_reviewed_stage(state, stage, logs, review, name == resume_review)
                    else:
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

    def run_reviewed_stage(self, state, stage, logs, policy, inspect_existing):
        name = stage["name"]
        checkpoints = state["stages"]
        reviews = state.setdefault("reviews", {})
        directory = self.workspace / "stage-reviews"
        directory.mkdir(exist_ok=True)
        session = Path(tempfile.mkdtemp(prefix=name + "-", dir=directory))
        verifier = self.files(policy["version_files"])
        generation_error = None
        current = checkpoints.get(name, {})
        if inspect_existing and (not current.get("signature") or current["signature"] != self.signature(stage, checkpoints)):
            raise RuntimeError(f"{name} 断点与当前输入版本不符")
        if not inspect_existing:
            try:
                self.run_stage(state, checkpoints, stage, logs)
            except RuntimeError as exc:
                generation_error = exc

        def inspect(label, replay=None, directory=session):
            report_path = directory / (label + ".json")
            args = [*policy["reviewer"], "--stage", name, "--report", str(report_path)]
            if replay is not None:
                args.extend(["--replay", str(replay)])
            with (logs / (name + "-review.log")).open("ab") as log:
                subprocess.run(args, cwd=self.workspace, stdout=log, stderr=subprocess.STDOUT, check=True)
            report = json.loads(report_path.read_bytes())
            recorded = checkpoints[name]
            if (report["run_id"], report["stage"], report["input_signature"]) != (
                    state["run_id"], name, recorded["signature"]):
                raise ValueError(f"{name} 复核报告与生成版本不同")
            return report_path, report

        try:
            current = checkpoints[name]
            proof = reviews.get(name, {})
            if (not inspect_existing and current["status"] == "verified" and proof.get("status") == "passed"
                    and proof.get("checkpoint") == current["signature"] and proof.get("outputs") == current["outputs"]
                    and proof.get("verifier") == verifier and Path(proof["report"]).is_file()
                    and digest(Path(proof["report"])) == proof.get("report_sha256")):
                session.rmdir()
                return
            latest, result = inspect("review")
            paths = {"initial": str(latest), "attempts": []}
            handled = set()
            for attempt in range(stage.get("repair_attempts", 1)):
                if result["status"] != "needs_repair":
                    break
                issue = fingerprint([result.get("rule"), result.get("targets"), result.get("reason")])
                if issue in handled:
                    break
                handled.add(issue)
                directory = latest.parent
                correction = {"feedback": str(latest)}
                if result.get("targets"):
                    receipt = directory / "replay.json"
                    with (logs / (name + "-review.log")).open("ab") as log:
                        subprocess.run([*policy["replay"], "--feedback", str(latest), "--receipt", str(receipt)],
                                       cwd=self.workspace, stdout=log, stderr=subprocess.STDOUT, check=True)
                    latest, result = inspect("scoped-recheck", receipt, directory)
                    paths.update(replay=str(receipt), scoped_recheck=str(latest))
                    correction.update(replay=str(receipt), scoped_recheck=str(latest))
                    if result["status"] != "passed":
                        paths["attempts"].append(correction)
                        break
                checkpoints[name]["status"] = "repairing"
                try:
                    self.run_stage(state, checkpoints, stage, logs)
                    generation_error = None
                except RuntimeError as exc:
                    generation_error = exc
                followup = session / f"attempt-{attempt+1}"
                followup.mkdir()
                latest, result = inspect("review", directory=followup)
                paths["attempts"].append(dict(correction, recheck=str(latest)))
            current = checkpoints[name]
            reviews[name] = dict(status=result["status"], report=str(latest), report_sha256=digest(latest),
                                 checkpoint=current["signature"], outputs=current.get("outputs"),
                                 verifier=verifier, reason=result.get("reason", ""), **paths)
            if generation_error or result["status"] != "passed":
                current["status"] = "failed"
                write_state(self.state_path, state)
                raise RuntimeError(f"{name} 未通过独立复核，见 {latest}") from generation_error
            write_state(self.state_path, state)
        except (OSError, KeyError, ValueError, subprocess.SubprocessError) as exc:
            checkpoints[name]["status"] = "failed"
            reviews[name] = dict(status="incomplete", directory=str(session), reason=str(exc))
            write_state(self.state_path, state)
            raise RuntimeError(f"{name} 无法完成独立复核，见 {session}") from None

    def run_stage(self, state, checkpoints, stage, logs):
        name = stage["name"]
        old = checkpoints.get(name, {})
        argv = [item.replace("{workspace}", str(self.workspace)) for item in stage["argv"]]
        log = logs / (name + ".log")
        started = datetime.now(timezone.utc)
        current = {"status": "running", "started_at": started.isoformat(), "log": str(log)}
        try:
            signature = self.signature(stage, checkpoints)
            current["signature"] = signature
            if not stage.get("always_run") and old.get("status") == "verified" and old["signature"] == signature:
                try:
                    if old["outputs"] == self.outputs(stage):
                        return
                except (OSError, ValueError):
                    pass
            checkpoints[name] = current
            environment = {}
            if stage.get("generation_feedback"):
                path = logs / f"{name}-generation-{started:%Y%m%dT%H%M%S%f}.json"
                write_state(path, dict(run_id=state["run_id"], stage=name, input_signature=signature))
                current["generation_feedback"] = str(path)
                environment["env"] = dict(os.environ, CATFORGE_GENERATION_FEEDBACK=str(path))
            write_state(self.state_path, state)
            with log.open("ab") as stream:
                stream.write(f"\n{started.isoformat()} {name}\n".encode())
                stream.flush()
                proc = subprocess.run(argv, cwd=self.workspace, stdout=stream, stderr=subprocess.STDOUT,
                                      check=False, **environment)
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
