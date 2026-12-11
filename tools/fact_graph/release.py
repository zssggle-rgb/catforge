"""Freeze the configured price feeds and build the publishable, reviewed SKU cohort."""

import argparse
import json
import os
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path

from prices import extract
from review import canonical, load_config, materialize, review_sql, snapshot_dir


def roster(source, cfg):
    name = cfg["sku_scope"]["roster_input"]
    spec = cfg["inputs"][name]
    with source.open() as data:
        return {row["row"][spec["sku_field"]] for line in data if (row := json.loads(line))["input"] == name
                and row["table"] == spec["table"]}


def freeze_core(cfg, destination):
    groups = defaultdict(list)
    name = cfg["sku_scope"]["roster_input"]
    for kind in [name, *(k for k in cfg["review_scope"]["inputs"] if k != name)]:
        conn = cfg["connections"][cfg["inputs"][kind]["connection"]]
        groups[os.environ[conn["dsn_env"]]].append(kind)
    destination.parent.mkdir(parents=True, exist_ok=True)
    codes = None
    with tempfile.NamedTemporaryFile(dir=destination.parent) as tmp:
        for dsn, kinds in groups.items():
            sql = review_sql(cfg, selected=kinds, roster_codes=codes)
            subprocess.run(["psql", "-XqAt", "-v", "ON_ERROR_STOP=1"], input=sql.encode(),
                           stdout=tmp, env={**os.environ, "PGDATABASE": dsn}, check=True)
            tmp.flush()
            if name in kinds:
                codes = roster(Path(tmp.name), cfg)
                if not codes:
                    raise ValueError("Empty selling-point cohort")
        os.link(tmp.name, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    core, freeze, build = (sub.add_parser(k) for k in ("core", "prices", "build"))
    for p in (core, freeze, build):
        p.add_argument("--config", required=True, type=Path)
        p.add_argument("--core", type=Path)
    for p in (freeze, build):
        p.add_argument("--prices", type=Path)
    freeze.add_argument("--mysql-defaults-file", type=Path)
    build.add_argument("--review-manifest", type=Path)
    build.add_argument("--out", type=Path)
    args = parser.parse_args()
    cfg, _ = load_config(args.config)
    source = args.core or snapshot_dir(cfg) / "core.jsonl"
    if args.command == "core":
        freeze_core(cfg, source)
    elif args.command == "prices":
        extract(cfg, roster(source, cfg), args.prices or snapshot_dir(cfg) / "prices.jsonl", args.mysql_defaults_file)
    else:
        print(canonical(materialize(args.config, source, args.out or snapshot_dir(cfg) / "graph",
                                    price_snapshot=args.prices or snapshot_dir(cfg) / "prices.jsonl",
                                    reviewed_manifest=args.review_manifest or snapshot_dir(cfg) / "review" / cfg["outputs"]["manifest"])))


if __name__ == "__main__":
    main()
