"""Candidate scope and version checks used by the paired development machine."""
import json
import os
import re
import subprocess
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}")
HERE = Path(__file__).resolve().parent


class DecisionRequired(ValueError):
    """The paired developer must choose how to proceed."""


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
    context = Path(os.environ.get("AGENT_AUTOLOOP_CONTEXT", ""))
    config = Path(os.environ.get("FM_QA_CONFIG", "")).expanduser()
    run = os.environ.get("AGENT_AUTOLOOP_RUN", "")
    home = Path.home()
    project = re.fullmatch(r"(project-[0-9a-f]{24})-environment\.json", config.name)
    attempt = re.fullmatch(r"([1-9][0-9]*)-([1-9][0-9]*)", context.parent.name)
    if (project and attempt and attempt[1] == run and config.parent == home / "forgemind/project"
            and context == home / ".agent-autoloop/worker/runs" / attempt[0] / "context.json"
            and context.resolve() == context and config.resolve() == config):
        pair = json.loads(config.read_bytes())
        native = json.loads(context.read_bytes())
        entry = json.loads(context.with_name("entry.json").read_bytes())
        job = entry.get("job", {})
        rule = job.get("rule", {}).get("name", "")
        route = re.fullmatch(re.escape(project[1]) + r"-qa-([a-z][a-z0-9-]{0,39})", rule)
        if (route and entry.get("run") == int(run) and entry.get("attempt") == int(attempt[2])
                and entry.get("dir") == str(context.parent) and job.get("context") == native
                and job.get("agent", {}).get("id") == f"{project[1]}-{route[1]}-dev"
                and pair.get("test_host") == host and pair.get("test_url") == os.environ.get("FM_QA_URL")
                and Path(pair.get("ssh_config", "")).expanduser() == Path(os.environ["FM_QA_SSH_CONFIG"])
                and pair.get("qa_decision_owner")):
            source = f"{project[1]}-{route[1]}"
            events = [e for e in native.get("events", []) if e.get("type") == "card.answered"
                      and e.get("source") == source and e.get("summary") == title and e.get("subject")]
            decisions = {f"card:{a.get('card')}": a for a in native.get("answers", []) if a.get("title") == title}
            if events and len({e["subject"] for e in events}) == 1:
                # The worker preserves the Hub's event order. A newer denial overrides earlier approval.
                latest = events[-1]
                answer = decisions.get(latest.get("id"), {})
                i, options = answer.get("choice"), answer.get("options")
                if (answer.get("by") == pair["qa_decision_owner"] and answer.get("about") == latest["subject"]
                        and isinstance(options, list) and type(i) is int and 0 <= i < len(options)
                        and options[i] == option):
                    return
    raise DecisionRequired(f"请由该机开发人员决定。原生卡片标题「{title}」，about 使用当前任务的 subject，"
                     f"同意选项「{option}」。")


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
