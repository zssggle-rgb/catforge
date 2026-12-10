"""Adapters that hand immutable fact outputs to the existing CatForge programs."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from run import write_state

CODE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CODE / "tools/fact_graph"))
from prices import price_query
from release import freeze_core, roster
from review import load_config, materialize


def run_json(path, *args):
    answer = subprocess.run([sys.executable, str(CODE / path), *map(str, args)], stdout=subprocess.PIPE, check=True)
    return json.loads(answer.stdout)


def core(config, out):
    cfg, _ = load_config(config)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        pending = Path(temp) / out.name
        freeze_core(cfg, pending)
        os.replace(pending, out)
    return {"skus": len(roster(out, cfg))}


def prices(config, source, destination):
    import pymysql

    cfg, _ = load_config(config)
    profile = json.loads(Path(os.environ[cfg["connections"]["price_monitor"]["profile_path_env"]]).read_bytes())
    with pymysql.connect(host=profile["host"], port=profile["port"], user=profile["user"],
                         password=os.environ[profile["password_env"]], database=profile["database"],
                         charset=profile["charset"], ssl={"check_hostname": False}, connect_timeout=10,
                         read_timeout=90, cursorclass=pymysql.cursors.SSCursor) as session:
        with session.cursor() as cursor, tempfile.NamedTemporaryFile(mode="w", dir=destination.parent) as data:
            cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            cipher = cursor.fetchone()
            if not cipher or not cipher[1]:
                raise RuntimeError("The MySQL price connection did not negotiate TLS")
            count = 0
            for query in price_query(cfg, roster(source, cfg)).split(";"):
                if query.strip():
                    cursor.execute(query)
                    if cursor.description:
                        for (row,) in cursor:
                            data.write(row + "\n")
                            count += 1
            data.flush()
            pending = destination.with_suffix(".pending")
            pending.unlink(missing_ok=True)
            os.link(data.name, pending)
            os.replace(pending, destination)
    return {"records_including_completion_markers": count}


def freeze(config, source, price_path, output):
    reviewed = output.parent / "review"
    materialize(config, source, reviewed)
    return materialize(config, source, output, price_snapshot=price_path, reviewed_manifest=reviewed / "manifest.json")


def publish(config, package, receipt):
    args = ["--config", config, "--package", package]
    run_json("tools/fact_graph/publish.py", "publish", *args)
    result = run_json("tools/fact_graph/publish.py", "verify", *args)
    write_state(receipt, result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="stage", required=True)
    steps = {"core": (core, ["config", "out"]), "prices": (prices, ["config", "source", "destination"]),
             "freeze": (freeze, ["config", "source", "price_path", "output"]),
             "publish": (publish, ["config", "package", "receipt"])}
    for stage, (_, fields) in steps.items():
        command = sub.add_parser(stage)
        for field in fields:
            command.add_argument(field, type=Path)
    args = vars(parser.parse_args())
    action, _ = steps[args.pop("stage")]
    try:
        print(json.dumps(action(**args), ensure_ascii=False))
    except Exception as exc:
        if exc.__class__.__module__.startswith("pymysql"):
            parser.exit(1, f"MySQL price source failed ({type(exc).__name__}, code {exc.args[0]})\n")
        raise


if __name__ == "__main__":
    main()
