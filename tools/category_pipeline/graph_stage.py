"""Build and publish a graph with the native publisher, then record its readback."""

import argparse
import json
from pathlib import Path

from run import write_state
from stages import run_json


def run(script, config, bindings, receipt):
    args = ["--config", config, "--bindings", bindings]
    built = run_json(script, "build", *args)
    args.extend(["--package", built["package"]])
    run_json(script, "publish", *args)
    result = run_json(script, "verify", *args)
    write_state(receipt, result)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for argument in ("script", "config", "bindings", "receipt"):
        cli.add_argument(argument, type=Path)
    print(json.dumps(run(**vars(cli.parse_args())), ensure_ascii=False))
