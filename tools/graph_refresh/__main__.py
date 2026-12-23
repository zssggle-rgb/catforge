"""Root-owned local coordinator. All private outputs stay on the deployment host."""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from tools.metric_graph.release import current
from tools.metric_graph.sources import configuration, parse_week, require
from .engine import build, digest, mysql, prepare, write
from .sources import common, coverage, hold_weeks, price_days, prices, read


def scan(site, job, path, today):
    root = Path(site["graph"])
    state = Path(site["state"]) / "checkpoint.json"
    prior = read(state) if state.exists() else {}
    codes = list(site["markets"])
    summaries = {c: current(root / c)["summary"] for c in codes}
    through, = {s["weeks"][-1] for s in summaries.values()}
    year, _ = parse_week(through)
    counts = {c: coverage(site, configuration(c), year) for c in codes}
    cutoff, limits = common(counts, {c: site["channels"] for c in codes}, through, today, site["floor"])
    ahead = {c: hold_weeks(site, configuration(c), cutoff, limits[c]) for c in codes}
    write(path / "coverage.json", dict(common=cutoff, ready=limits, counts=counts, ahead=ahead))
    print("coverage", cutoff, limits, flush=True)
    if job not in ("weekly", "history"):
        cutoff = through
    days, incoming = [], []
    if job in ("daily", "history"):
        since = min(s["sources"][feed]["days"][0 if job == "history" else -1]
                    for s in summaries.values() for feed in ("market_order", "checker"))
        days = price_days(today, 7, since)
        incoming = mysql(site, days)
    reports = {}
    for code in codes:
        report = prepare(site, job, path / code, prior.get(code), code, cutoff,
                         incoming, days, job == "replay")
        reports[code] = report
        print(code, report["eligible"], len(report["semantic"]), len(report["pending_profiles"]), report["weekly"],
              len(report["daily"]), report["rows"], len(report["pending"]), flush=True)
    write(path / "reports.json", reports)
    return reports


def run(site, job, path, today):
    if job in ("recover", "rollback"):
        from .release import recover
        return recover(site, job == "rollback")
    require(not (Path(site["state"]) / "transaction.json").exists(), "Pending transaction")
    require(shutil.disk_usage(site["graph"]).free > site["reserve_bytes"], "Insufficient staging space")
    reports = scan(site, job, path, today)
    if job == "replay":
        return "replay"
    if any(r["semantic"] or r["lost"] or r["pending"] for r in reports.values()):
        return "held"
    if not any(r["update"] for r in reports.values()):
        return "unchanged"
    for code, report in reports.items():
        if report["update"]:
            print("verified", code, build(site, path / code), flush=True)
    if not site["publish"]:
        return "staged"
    from .release import publish
    publish(site, path, reports)
    return "published"


def main(args):
    if args[0] == "prices":
        for row in prices(Path(args[1]), Path(args[2]), configuration(args[3]), args[4:]):
            print(json.dumps(row, ensure_ascii=False))
        return
    job, config = args
    require(job in ("daily", "weekly", "profiles", "history", "replay", "rollback", "recover"),
            "Unknown operation")
    os.umask(0o077)
    site = read(config)
    state = Path(site["state"])
    state.mkdir(parents=True, exist_ok=True)
    with (state / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = datetime.now(ZoneInfo("Asia/Shanghai"))
        path = Path(tempfile.mkdtemp(dir=state, prefix=now.strftime("%Y%m%d-%H%M%S-") + job + "-"))
        info = dict(job=job, start=now.isoformat(), path=str(path), policy=digest(config),
                    revision=(Path(__file__).resolve().parents[2] / "SOURCE_COMMIT").read_text().strip())
        print("run", path, info["revision"], flush=True)
        try:
            site["revision"] = (Path(site["app"]) / "active/app/SOURCE_COMMIT").read_text().strip()
            info["status"] = run(site, job, path, now.date())
            if info["status"] == "held":
                raise ValueError("Changes held for review or incomplete observations")
        except BaseException as error:
            info.setdefault("status", "failed")
            info["error"] = type(error).__name__
            queue = state / "alerts"
            queue.mkdir(exist_ok=True)
            write(queue / (path.name + ".json"), info)
            raise
        finally:
            info["end"] = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()
            write(path / "result.json", info)
            with (state / "journal.jsonl").open("a") as log:
                print(json.dumps(info), file=log)
            for code in site["markets"]:
                for name in ("raw", "material", "inventory"):
                    (path / code / name).unlink(missing_ok=True)
                if info["status"] == "published":
                    for folder in (path / code / "graph", path / "stage" / code, path / "stage" / ("export-" + code)):
                        if folder.is_dir():
                            shutil.rmtree(folder)
                if info["status"] in ("unchanged", "held", "replay"):
                    for name in ("input.jsonl", "pool.ev"):
                        (path / code / name).unlink(missing_ok=True)
            print("result", info["status"], flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
