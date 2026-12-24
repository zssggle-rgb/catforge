"""Candidate scope and version checks used by the paired development machine."""
import json
import os
import re
import subprocess
from pathlib import Path

SHA = re.compile(r"[0-9a-f]{40}")
HERE = Path(__file__).resolve().parent


class FullDeployment(ValueError):
    """A known incompatibility discovered before changing the application."""


def git(*args, input_revision=None):
    return subprocess.check_output(["git", "-C", os.environ["FM_QA_WORKSPACE"], *args],
                                   input=(input_revision + "\n").encode() if input_revision else None)


def changed(old, new):
    if not SHA.fullmatch(old or "") or not SHA.fullmatch(new or ""):
        raise ValueError("The running revision and candidate must be full Git commit IDs")
    if old != new:
        available = git("cat-file", "--batch-check", input_revision=old).decode().strip()
        if available == old + " missing":
            raise FullDeployment("Installed baseline is not present in the candidate Git history")
        if not available.startswith(old + " commit "):
            raise ValueError("Invalid installed revision")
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
    if not candidate or common == candidate:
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


def verify_pair():
    config = Path(os.environ["FM_QA_CONFIG"]).expanduser()
    if (config.parent != Path.home() / "forgemind/project" or config.resolve() != config
            or not re.fullmatch(r"project-[0-9a-f]{24}-environment\.json", config.name)):
        raise ValueError("Use the assigned development machine's registered QA profile")
    pair = json.loads(config.read_bytes())
    ssh = Path(os.environ["FM_QA_SSH_CONFIG"]).expanduser()
    if (pair.get("test_host") != os.environ["FM_QA_HOST"]
            or pair.get("test_url") != os.environ["FM_QA_URL"]
            or Path(pair["ssh_config"]).expanduser() != ssh or not ssh.is_file()
            or not re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9._-]*", pair["test_host"])):
        raise ValueError("QA target differs from the assigned test machine")


def full_deploy(sha):
    verify_pair()
    if candidate_sha() != sha:
        raise ValueError("Candidate changed before deployment")
    subprocess.run(["bash", str(HERE / "initialize")], check=True, env=dict(os.environ, FM_QA_UPGRADE="1"))
    probe = subprocess.check_output([str(HERE / "probe")], text=True)
    result = json.loads(probe)
    if result["healthy"] is not True or result["deploy_sha"] != sha or result["components"] != {"api": sha, "web": sha}:
        raise ValueError("Full deployment did not activate both components")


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
