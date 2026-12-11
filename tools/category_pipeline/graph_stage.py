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


def run(script, config, bindings, receipt):
    args = ["--config", config, "--bindings", bindings]
    built = run_json(script, "build", *args)
    args.extend(["--package", built["package"]])
    run_graph_json(script, "publish", *args)
    result = run_graph_json(script, "verify", *args)
    write_state(receipt, result)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for argument in ("script", "config", "bindings", "receipt"):
        cli.add_argument(argument, type=Path)
    print(json.dumps(run(**vars(cli.parse_args())), ensure_ascii=False))
