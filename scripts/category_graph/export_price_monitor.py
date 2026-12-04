"""Export one month of two distinct MySQL price observation sources to private JSONL."""
import argparse
import datetime as dt
import os
import re
import subprocess
import tempfile
from pathlib import Path


def query(period, category):
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", period):
        raise ValueError("月份须为 YYYY-MM")
    if not re.fullmatch(r"[\w\u3400-\u9fff /-]{1,60}", category):
        raise ValueError("品类名称无效")
    start = dt.date.fromisoformat(period + "-01")
    end = (start.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    sql = Path(__file__).with_name("price_monitor.sql").read_text()
    return (sql.replace("__CATEGORY__", "'" + category + "'")
               .replace("__START__", "'" + str(start) + "'")
               .replace("__END__", "'" + str(end) + "'"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("period", "category", "database"):
        p.add_argument("--" + key, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--login-path", help="已配置的 mysql_config_editor 只读连接")
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("--user")
    args = p.parse_args()
    sql = query(args.period, args.category)
    command = ["mysql", "--login-path=" + args.login_path] if args.login_path else ["mysql", "--no-defaults", "-p"]
    for key in ("host", "port", "user"):
        if value := getattr(args, key):
            command.extend(["--" + key, str(value)])
    command += ["--ssl-mode=REQUIRED", "--batch", "--raw", "--skip-column-names",
                "--default-character-set=utf8mb4", "--database", args.database,
                "--execute", sql]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=args.out.parent, delete=False) as output:
        path = Path(output.name)
    try:
        with path.open("wb") as output:
            subprocess.run(command, stdout=output, check=True)
        os.link(path, args.out)  # A new monthly snapshot must not overwrite the previous one.
    finally:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
