"""Run inside the assigned test VM. Change only the active CatForge component."""
import fcntl
import json
import os
import re
import subprocess
import sys
import tarfile
import time
from pathlib import Path, PurePosixPath

SHA = re.compile(r"[0-9a-f]{40}")
MARK = "/app/.forgemind-qa-revision"


def docker(*args, **kwargs):
    return subprocess.run([*DOCKER, *args], check=True, **kwargs)


def container(part):
    ids = docker("ps", "-q", "--filter", "label=com.docker.compose.project=catforge-qa", "--filter",
                 f"label=com.docker.compose.service={part}", "--filter", "label=com.docker.compose.oneoff=False",
                 capture_output=True, text=True).stdout.split()
    if len(ids) != 1:
        raise ValueError(f"Expected one running {part} container. Ask its developer to check the baseline.")
    return ids[0]


def revision(cid):
    marker = docker("exec", cid, "sh", "-ec", 'if test -f "$1"; then cat "$1"; fi', "sh", MARK,
                    capture_output=True, text=True).stdout.strip()
    if marker:
        return marker
    image = docker("inspect", "--format", "{{.Image}}", cid, capture_output=True, text=True).stdout.strip()
    return docker("image", "inspect", "--format", '{{index .Config.Labels "org.opencontainers.image.revision"}}',
                  image, capture_output=True, text=True).stdout.strip()


def mark(cid, value):
    docker("exec", cid, "sh", "-ec", 'printf %s "$2" > "$1.new"; mv -T "$1.new" "$1"', "sh", MARK, value)


def apply(bundle):
    manifest = json.load(bundle.extractfile("manifest"))
    part, old, new = (manifest[k] for k in ("part", "old", "new"))
    if part not in ("web", "api") or not all(SHA.fullmatch(s) for s in (old, new)):
        raise ValueError("Invalid component or revision")
    cid = container(part)
    pending = f"pending:{old}:{new}"
    actual = revision(cid)
    if actual == new:
        return
    if actual not in (old, pending):
        raise ValueError("Running component changed. Probe and retry.")
    mark(cid, pending)
    for i, (path, retain) in enumerate(manifest["files"]):
        rel = PurePosixPath(path)
        if (rel.is_absolute() or ".." in rel.parts or not rel.parts or (
                rel.parts[0] not in (("src", "public") if part == "web" else ("app", "examples"))
                and not (part == "web" and path == "index.html"))):
            raise ValueError("Invalid hot-update path")
        script = ('path=$1; test "$(realpath -m -- "$path")" = "$path"; '
                  'mkdir -p -- "$(dirname "$path")"; tmp=$(mktemp "$(dirname "$path")/.fmqa.XXXXXXXX"); '
                  'trap \'rm -f -- "$tmp"\' EXIT; cat > "$tmp"; chmod 644 "$tmp"; mv -T "$tmp" "$path"'
                  if retain else 'test "$(realpath -m -- "$1")" = "$1"; rm -f -- "$1"')
        docker("exec", "-i", cid, "sh", "-ec", script, "sh", "/app/" + path,
               input=bundle.extractfile(str(i)).read() if retain else b"")
    if part == "api":
        docker("restart", cid, stdout=subprocess.DEVNULL)
        for _ in range(30):
            if subprocess.run([*DOCKER, "exec", cid, "python", "-c",
                               "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/readyz',timeout=2)"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(1)
        else:
            raise ValueError("API did not become ready. Its developer must decide on recovery.")
    mark(cid, new)


if __name__ == "__main__":
    DOCKER = ["docker"] if subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL,
                                          stderr=subprocess.DEVNULL).returncode == 0 else ["sudo", "-n", "docker"]
    if sys.argv[1] == "inspect":
        print(json.dumps({p: revision(container(p)) for p in ("api", "web")}))
    else:
        # Use the existing provisioning lock. Recheck the component after acquiring it.
        with (Path.home() / ".local/share/catforge-qa/deploy.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            import tempfile
            import shutil
            with tempfile.TemporaryFile() as buffered:
                shutil.copyfileobj(sys.stdin.buffer, buffered)
                buffered.seek(0)
                with tarfile.open(fileobj=buffered, mode="r:gz") as bundle:
                    apply(bundle)
