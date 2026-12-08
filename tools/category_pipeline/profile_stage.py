"""Run the normal profile batch and repair only the remaining attempted SKUs."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from stages import CODE


def run(config, workspace, repair_model):
    settings = json.loads(config.read_bytes())
    command = [sys.executable, str(CODE / "tools/sku_profiles/batch.py"),
               "--config", str(config), "--data-root", str(workspace)]
    code = subprocess.run(command).returncode
    if code != 1 or not repair_model:
        return code
    receipts = list((workspace / settings["output"]).glob("*/执行记录.json"))
    if len(receipts) == settings["expected_count"]:
        print(f"Retrying unresolved SKU profiles with {repair_model} after the primary pass", flush=True)
        return subprocess.run([*command, "--repair-model", repair_model]).returncode
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",type=Path)
    parser.add_argument("workspace",type=Path)
    parser.add_argument("--repair-model")
    raise SystemExit(run(**vars(parser.parse_args())))
