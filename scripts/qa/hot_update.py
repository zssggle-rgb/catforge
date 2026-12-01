"""Candidate scope and version checks used by the paired development machine."""
import json
import os
import re
import subprocess
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}")
HERE = Path(__file__).resolve().parent


def git(*args):
    return subprocess.check_output(["git", "-C", os.environ["FM_QA_WORKSPACE"], *args])


def changed(old, new):
    if not SHA.fullmatch(old or "") or not SHA.fullmatch(new or ""):
        raise ValueError("The running revision and candidate must be full Git commit IDs")
    return set(os.fsdecode(p) for p in git("diff", "--name-only", "-z", "--no-renames", old, new).split(b"\0") if p)


def scope(candidate, classify):
    base = os.environ.get("FM_QA_BASE_SHA")
    if not base:
        for ref in ("refs/forgemind/default", "refs/remotes/origin/main"):
            if subprocess.run(["git", "-C", os.environ["FM_QA_WORKSPACE"], "show-ref", "--verify", "--quiet", ref]).returncode == 0:
                base = git("merge-base", candidate, ref).decode().strip()
                break
    if base and base != candidate:
        return set().union(*(classify(p) for p in changed(base, candidate)))
    return {"web", "api"}


def candidate_revision(candidate, observed, classify):
    actual = set(observed.values())
    common = next(iter(actual)) if len(actual) == 1 else None
    if not candidate:
        return common
    required = scope(candidate, classify)
    if not all(observed.values()):
        return None
    for part in required:
        if any(part in classify(p) for p in changed(observed[part], candidate)):
            return common
    return candidate


def candidate_sha():
    sha = os.environ["FM_QA_SHA"]
    if not SHA.fullmatch(sha) or git("rev-parse", "HEAD").decode().strip() != sha:
        raise ValueError("Candidate must match the development checkout HEAD")
    return sha


def owner_consent(host, candidate):
    title = f"热更新 {host} 的 API 服务 {candidate}"
    option = "同意仅重启该 API 服务"
    context = os.environ.get("AGENT_AUTOLOOP_CONTEXT")
    config = os.environ.get("FM_QA_CONFIG")
    if context and config:
        owner = json.loads(Path(config).expanduser().read_text()).get("qa_decision_owner")
        answers = json.loads(Path(context).read_text()).get("answers", [])
        for answer in answers:
            i = answer.get("choice")
            options = answer.get("options")
            if (owner and answer.get("by") == owner and answer.get("title") == title
                    and isinstance(options, list) and type(i) is int and 0 <= i < len(options)
                    and options[i] == option):
                return
    raise ValueError(f"请由该机开发人员决定。原生卡片标题「{title}」，同意选项「{option}」。")


def peer(*args, **kwargs):
    return subprocess.run(["ssh", "-oBatchMode=yes", "-oStrictHostKeyChecking=yes", "-oConnectTimeout=6",
                           "-F", os.environ["FM_QA_SSH_CONFIG"], "--", os.environ["FM_QA_HOST"], *args],
                          check=True, **kwargs)


def classify(path):
    if path in ("docker-compose.yml", "scripts/qa/compose.yaml"):
        return {"api", "web"}
    if path.startswith(("apps/api-server/app/", "apps/api-server/alembic/", "examples/")) or path in (
            "apps/api-server/pyproject.toml", "apps/api-server/uv.lock", "apps/api-server/Dockerfile", "apps/api-server/alembic.ini"):
        return {"api"}
    if path.startswith("apps/factory-web/"):
        return {"web"}
    return set()
