"""Build and publish a graph with the native publisher, then record its readback."""

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

from run import write_state
from stages import CODE, run_json


def run_graph_json(path, action, *args):
    if action not in ("ensure", "publish", "verify"):
        return run_json(path, action, *args)
    argv = [sys.executable, str(CODE / path), action, *map(str, args)]
    for cooldown in (30, 60, 90, None):
        answer = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        diagnostic = answer.stderr.decode(errors="replace")
        if diagnostic:
            sys.stderr.write(diagnostic)
        if answer.returncode == 0:
            return json.loads(answer.stdout)
        busy = re.search(r"Team endpoint request failed \(HTTPError, status 429\)(?:; retry after (\d+)s)?", diagnostic)
        if cooldown is None or not busy:
            answer.check_returncode()
        delay = max(cooldown, int(busy[1] or "0"))
        if delay > 1200:
            answer.check_returncode()
        print(f"GBrain 限流，{delay} 秒后继续 {path} {action}", file=sys.stderr, flush=True)
        time.sleep(delay)


def confirm_delivery(published, live):
    """Bind readback to the exact instance, graph, package and reader entry just switched."""
    keys = ("brain_id", "source", "entry", "manifest_sha256", "current_entry")
    if (published.get("status") != "verified" or live.get("status") != "verified"
            or published.get("is_current") is not True or live.get("is_current") is not True
            or any(not published.get(k) or published[k] != live.get(k) for k in keys)
            or live.get("pages_missing_before") != 0 or live.get("links_missing_before") != 0
            or live.get("differences")):
        raise ValueError("发布与当前图回读不符，不能签发验收回执")


def run(script, config, bindings, receipt):
    args = ["--config", config, "--bindings", bindings]
    built = run_json(script, "build", *args)
    args.extend(["--package", built["package"]])
    published = run_graph_json(script, "publish", *args)
    result = run_graph_json(script, "verify", *args)
    confirm_delivery(published, result)
    write_state(receipt, result)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for argument in ("script", "config", "bindings", "receipt"):
        cli.add_argument(argument, type=Path)
    print(json.dumps(run(**vars(cli.parse_args())), ensure_ascii=False))
