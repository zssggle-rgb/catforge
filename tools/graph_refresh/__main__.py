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
from .engine import build, digest, mysql, prepare, prepare_quotes, write
from .routine_plan import plan
from .sources import common, coverage, hold_weeks, price_days, prices, read


def _weekly_cutoff(site, codes, through, today, path):
    year, _ = parse_week(through)
    counts = {c: {} for c in codes}
    for c in codes:
        for y in range(year, today.isocalendar().year + 1):
            counts[c].update(coverage(site, configuration(c), y))
    cutoff, limits = common(counts, {c: site["channels"] for c in codes}, through, today, site["floor"])
    ahead = {c: hold_weeks(site, configuration(c), cutoff, limits[c]) for c in codes}
    write(path / "coverage.json", dict(common=cutoff, ready=limits, counts=counts, ahead=ahead))
    print("coverage", cutoff, limits, flush=True)
    return cutoff


def weekly_run(job, today):
    return job == "routine" and today.weekday() == 5


def scan(site, job, path, today):
    root = Path(site["graph"])
    state = Path(site["state"]) / "checkpoint.json"
    prior = read(state) if state.exists() else {}
    codes = list(site["markets"])
    summaries = {c: current(root / c)["summary"] for c in codes}
    through, = {s["weeks"][-1] for s in summaries.values()}
    scheduled = job == "routine"
    weekly = weekly_run(job, today)
    if scheduled:
        require(prior.keys() == summaries.keys(), "Routine refresh requires the installed scope")
    cutoff = through
    if not scheduled or weekly:
        ready = _weekly_cutoff(site, codes, through, today, path)
        if weekly or job in ("weekly", "history"):
            cutoff = ready
    days, incoming = [], []
    if scheduled or job in ("daily", "history"):
        since = min(s["sources"][feed]["days"][0 if job == "history" else -1]
                    for s in summaries.values() for feed in ("market_order", "checker"))
        days = price_days(today, 7, since)
        if scheduled and site.get("admission_enabled"):
            listings = mysql(site, days, titles=True)
            write(path / "checker-input.json", listings)
            incoming = [{k: v for k, v in row.items() if k != "title"} for row in listings]
        else:
            incoming = mysql(site, days)
    reports = {}
    for code in codes:
        if scheduled and not weekly:
            report = prepare_quotes(site, path / code, prior[code], code, cutoff, incoming, days)
        else:
            report = prepare(site, "weekly" if weekly else job, path / code, prior.get(code),
                             code, cutoff, incoming, days, job == "replay")
        reports[code] = report
        print(code, report["eligible"], len(report["semantic"]), len(report["pending_profiles"]), report["weekly"],
              len(report["daily"]), report["rows"], len(report["pending"]), flush=True)
    write(path / "reports.json", reports)
    if scheduled:
        write(path / "actions.json", plan(reports))
    return reports


def profile_batch(site, path, info):
    """Bind the same Saturday extract to the resulting active facts. No second source scan."""
    require(info["status"] in ("published", "unchanged"), "Unsettled fact batch")
    state = Path(site["state"])
    checkpoint = read(state / "checkpoint.json")
    reports = read(path / "reports.json")
    require(reports.keys() == site["markets"].keys() == checkpoint.keys(), "Incomplete profile scope")
    target = state / (path.name + "-profiles")
    target.mkdir()
    start = datetime.now(ZoneInfo("Asia/Shanghai"))
    reviewed = {}
    for code, original in reports.items():
        prior = checkpoint[code]
        if original["update"]:
            require(info["status"] == "published" and Path(prior["input"]) == path / code,
                    "Week and review must belong to the same release")
        else:
            require(prior["event"] == original["previous"], "Active release changed")
        row = prepare(site, "profiles", target / code, prior, code, original["through"], [], [],
                      captured=path / code)
        require(not any(row[k] for k in ("update", "lost", "pending", "semantic"))
                and row["pending_profiles"] == original["pending_profiles"], "Profile review drift")
        reviewed[code] = row
    require(checkpoint == read(state / "checkpoint.json") and not (state / "transaction.json").exists(),
            "Release changed during review")
    write(target / "reports.json", reviewed)
    write(target / "result.json", dict(job="profiles", status="unchanged", path=str(target),
          policy=info["policy"], revision=info["revision"], parent=str(path), start=start.isoformat(),
          end=datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()))
    return str(target)


def run(site, job, path, today):
    require(not (Path(site["state"]) / "category-transaction.json").exists(), "Pending category transaction")
    if job in ("recover", "rollback"):
        from .release import recover
        return recover(site, job == "rollback")
    require(not (Path(site["state"]) / "transaction.json").exists(), "Pending transaction")
    require(not (Path(site["state"]) / "expert-transaction.json").exists(), "Pending expert transaction")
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


def finish_week(site, config, path, info, policy, before):
    try:
        info["profile_batch"] = profile_batch(site, path, info)
        if policy:
            from .expert_weekly import launch
            launch(config, policy, info["profile_batch"])
            info["experts"] = "verified"
    except BaseException:
        if policy and info["status"] == "published":
            from .expert_switch import registry
            from .release import recover
            state = Path(site["state"])
            require(not (state / "expert-transaction.json").exists() and registry() == before
                    and read(state / "last.json")["path"] == str(path), "Review expert activation before recovery")
            info["status"] = recover(site, True)
        raise


def main(args):
    if args[0] in ("prices", "admission-prices"):
        for row in prices(Path(args[1]), Path(args[2]), configuration(args[3]), args[4:],
                          titles=args[0] == "admission-prices"):
            print(json.dumps(row, ensure_ascii=False))
        return
    job, config = args
    require(job in ("routine", "daily", "weekly", "profiles", "history", "replay", "rollback", "recover"),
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
            installed = os.environ.get("CATFORGE_WEEKLY_POLICY") if job == "routine" else None
            if installed:
                config_policy = read(installed)
                require(config_policy["commit"] == info["revision"], "Expert policy not installed for this revision")
                if config_policy.get("materials"):
                    site["material_candidates"] = list(config_policy["categories"])
                site["admission_enabled"] = bool(config_policy.get("admission"))
            policy = installed if weekly_run(job, now.date()) else None
            before = None
            if policy:
                from .expert_switch import registry
                before = registry()
            info["status"] = run(site, job, path, now.date())
            if info["status"] == "held":
                raise ValueError("Changes held for review or incomplete observations")
            if weekly_run(job, now.date()) and info["status"] in ("published", "unchanged"):
                finish_week(site, config, path, info, policy, before)
            if installed and site.get("admission_enabled") and info["status"] in ("published", "unchanged"):
                from .pool_update import launch
                info["admission"] = launch(config, installed, path, info["start"])
                (path / "checker-input.json").unlink()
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
