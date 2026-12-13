"""Bounded OpenClaw command job. Only the launching operator supplies executable inputs."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import signal
import subprocess
import sys
import tempfile
from typing import TypedDict


class Action(TypedDict):
    script: str
    sha256: str
    args: list[str]
    uses: int
    timeout: int
    requires: list[str]


def _pinned(path, expected):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("graph job fingerprint mismatch")
    return data


def _actions(plan):
    actions: dict[str, Action] = plan["actions"]
    if not 1 <= len(actions) <= 32:
        raise ValueError("invalid action count")
    for name, item in actions.items():
        if (not re.fullmatch("[a-z][a-z0-9_-]{0,39}", name) or name == "stop"
                or not Path(item["script"]).is_absolute()
                or not isinstance(item["args"], list)
                or not all(isinstance(arg, str) for arg in item["args"])
                or type(item["uses"]) is not int or not 1 <= item["uses"] <= 3
                or type(item["timeout"]) is not int or not 1 <= item["timeout"] <= 86400
                or not isinstance(item["requires"], list)
                or not set(item["requires"]) <= actions.keys() - {name}):
            raise ValueError("invalid graph action")
    return actions


def _decide(plan, folder, available, last):
    # Each turn gets a new response file. Conversation text is never a command.
    reply = folder / ("choice-" + secrets.token_hex(12) + ".json")
    message = (
        f"你正在自主调度本批 {plan['batch']}。{plan['goal']}\n"
        f"上一步执行回执 {json.dumps(last, ensure_ascii=False)}。进程退出码不代表业务验收。\n"
        f"当前可选动作 {json.dumps(available, ensure_ascii=False)}，或 stop 结束。"
        "结合实际结果选择下一步。结束前把分项结果和不足写入本批状态文件。"
        f'只用 write 向 {reply} 写入一个 JSON 对象，格式为 {{"action":"所选动作名"}}。'
        "不要自己执行命令。调度器执行后自动唤回你。"
    )
    subprocess.run([plan["gateway"], "agent", "--session-key", plan["session"],
                    "--timeout", "600", "--message", message, "--json"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=660, check=True)
    if reply.is_symlink() or not reply.is_file() or reply.stat().st_size > 512:
        raise ValueError("missing or invalid action response")
    data = json.loads(reply.read_bytes())
    if (not isinstance(data, dict) or set(data) != {"action"}
            or not isinstance(data["action"], str)
            or data["action"] not in {*available, "stop"}):
        raise ValueError("invalid or unavailable action")
    return data["action"]


def _execute(action, log):
    # Execute the very bytes checked, with no caller-provided import path or shell.
    script = _pinned(action["script"], action["sha256"])
    with log.open("xb") as stream:
        with subprocess.Popen([sys.executable, "-I", "-B", "-", *action["args"]],
                              stdin=subprocess.PIPE, stdout=stream,
                              stderr=subprocess.STDOUT, start_new_session=True) as task:
            try:
                task.communicate(script, timeout=action["timeout"])
            except subprocess.TimeoutExpired:
                os.killpg(task.pid, signal.SIGKILL)
                task.wait()
                return 124
            return task.returncode


def _save(path, state):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        json.dump(state, stream, ensure_ascii=False, indent=2)
    os.replace(stream.name, path)


def run(plan_path, sha256):
    """Drive one pinned graph session until OpenClaw stops or exhausts the budget."""
    plan = json.loads(_pinned(plan_path, sha256))
    actions = _actions(plan)
    folder = Path(plan["receipts"]).resolve(strict=True)
    with (folder / "session.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = folder / "session.json"
        if state.exists():
            raise ValueError("session already started, use a new receipt directory")
        history = []
        remaining = {name: action["uses"] for name, action in actions.items()}
        succeeded = set()
        while True:
            available = [name for name, item in actions.items() if remaining[name]
                         and set(item["requires"]) <= succeeded]
            _save(state, dict(status="deciding", plan_sha256=sha256, history=history))
            try:
                name = _decide(plan, folder, available, history[-1] if history else None)
                if name == "stop":
                    failed = sorted({event["action"] for event in history} - succeeded)
                    _save(state, dict(status="stopped", plan_sha256=sha256, history=history,
                                      failed=failed))
                    return history
                remaining[name] -= 1
                log = folder / f"{len(history) + 1:02}-{name}.log"
                entry = dict(action=name, script_sha256=actions[name]["sha256"], log=str(log))
                history.append(entry)
                _save(state, dict(status="running", plan_sha256=sha256, history=history))
                entry["exit_code"] = _execute(actions[name], log)
                if entry["exit_code"] == 0:
                    succeeded.add(name)
                else:
                    succeeded.discard(name)
                print(json.dumps(entry), flush=True)
            except Exception as exc:
                _save(state, dict(status="interrupted", plan_sha256=sha256, history=history,
                                  error=type(exc).__name__))
                raise


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("sha256")
    args = parser.parse_args()
    events = run(args.plan, args.sha256)
    latest = {event["action"]: event["exit_code"] for event in events}
    sys.exit(0 if latest and not any(latest.values()) else 2)
