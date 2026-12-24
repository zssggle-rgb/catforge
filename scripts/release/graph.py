"""BiSheng native hooks for CatForge graph code. Only deploy/rollback change current."""
import argparse
import base64
import io
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import tarfile

import receiver


def package(workspace, sha):
    receiver.revision(sha)
    git = ["git", "-C", str(workspace)]
    tree = subprocess.check_output([*git, "rev-parse", sha + "^{tree}"], text=True).strip()
    archive = subprocess.check_output([*git, "archive", sha, "--", "configs", "tools", "skills",
                                       ".agents/skills"])
    files = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as entries:
        # Recreate historical packages byte for byte for probes and rollback.
        incremental = "tools/category_pipeline/change_inputs.py" in entries.getnames()
        for name, target in receiver.LINKS.items():
            link = entries.getmember(name)
            receiver.require(link.issym() and link.linkname == target, "invalid Git skill alias")
        for item in entries:
            if not incremental and item.name.startswith(("tools/graph_refresh/", "tools/metric_graph/",
                                                        "configs/metric-graph/")):
                continue
            if not item.isdir() and receiver.included(item.name):
                receiver.require(item.isfile(), "non-file inside graph package")
                files[item.name] = entries.extractfile(item).read()
    return dict(sha=sha, tree=tree, digest=receiver.fingerprint(files),
                files={k: base64.b64encode(v).decode() for k, v in files.items()})


def command(env, qa, request):
    ssh = ["ssh", "-oBatchMode=yes", "-oConnectTimeout=10", "-oStrictHostKeyChecking=yes"]
    remote = []
    if qa:
        ssh += ["-F", env["FM_QA_SSH_CONFIG"], "--", env["FM_QA_HOST"]]
    else:
        target = json.loads(env["FM_RELEASE_TARGET"])
        receiver.require(target["branch"] == "main" and target["user"] == "deploy"
                         and target["directory"].endswith("/deploy"), "expected graph release target")
        receiver.require(re.fullmatch(r"[a-zA-Z0-9.:-]+", target["host"]), "invalid SSH target")
        request["directory"] = target["directory"]
        ssh += ["-F", "/dev/null", "-oIdentitiesOnly=yes", "-oIdentityAgent=none",
                "-oGlobalKnownHostsFile=/dev/null", "-oUserKnownHostsFile=" + env["FM_RELEASE_KNOWN_HOSTS"],
                "-i", env["FM_RELEASE_KEY"], "-p", str(int(target.get("sshPort", "22"))),
                "-l", target["user"], "--", target["host"]]
        remote = ["sudo", "-n", "-H", "-u", "catforge-graph-test", "--"]
    source = Path(receiver.__file__).read_text()
    return ssh + [shlex.join([*remote, "python3", "-I", "-B", "-c", source])]


def invoke(action, env, rollback_from=None):
    qa = action.startswith("qa-")
    action = action.removeprefix("qa-")
    prefix = "FM_QA_" if qa else "FM_RELEASE_"
    root = Path(env[prefix + "WORKSPACE"]).resolve()
    request = dict(action=action, qa=qa)
    expected = None
    if action in ("deploy", "preflight", "rollback"):
        expected = receiver.revision(env[prefix + "SHA"])
        head = subprocess.check_output(["git", "-C", root, "rev-parse", "HEAD"], text=True).strip()
        receiver.require(head == expected, "workspace SHA mismatch")
        if action == "rollback":
            bundle = package(root, expected)
            request.update({"from": receiver.revision(rollback_from), "sha": expected,
                            "tree": bundle["tree"], "digest": bundle["digest"]})
        else:
            bundle = package(root, expected)
            if action == "deploy":
                if not qa:
                    before = invoke("probe", env)
                    receiver.require(before["healthy"], "unverified active graph")
                    request["before"] = before
                request.update(bundle)
    argv = command(env, qa, request)
    raw = subprocess.check_output(argv, input=json.dumps(request).encode(), timeout=35)
    result = json.loads(raw)
    if result.get("healthy") is not True:
        receiver.require(action == "probe", "remote graph check failed")
        return {"healthy": False, "deploy_sha": None}
    actual = receiver.revision(result["deploy_sha"])
    # A standalone QA probe has no FM_QA_SHA. Verify the observed revision itself.
    reference = package(root, actual)
    receiver.require(reference["tree"] == result["source_tree"]
                     and reference["digest"] == result["graph_sha256"], "live graph differs from Git")
    if action in ("deploy", "rollback"):
        receiver.require(actual == expected, "wrong running release")
    if action == "preflight":
        result.update(candidate=expected, candidate_digest=bundle["digest"], matches=actual == expected)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("deploy", "probe", "preflight", "rollback", "qa-deploy", "qa-probe"))
    parser.add_argument("--from-sha")
    args = parser.parse_args()
    try:
        print(json.dumps(invoke(args.action, os.environ, args.from_sha)))
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
        print("graph hook failed:", exc if isinstance(exc, receiver.ReleaseError)
              else type(exc).__name__, file=sys.stderr)
        if args.action.endswith("probe"):
            print(json.dumps({"healthy": False, "deploy_sha": None}))
        else:
            sys.exit(1)


if __name__ == "__main__":
    main()
