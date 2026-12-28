"""Read sources in repeatable-read snapshots, with independent SQL controls."""
from __future__ import annotations

import json
import shlex
import subprocess
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of, ident, literal
from tools.metric_graph.availability import inventory_sql
from tools.metric_graph.daily import FEEDS, daily_sql
from tools.metric_graph.pool import material_sql
from tools.metric_graph.sources import calendar_weeks, export_sql, parse_week, require, roster_filter, week, year_to_date


def read(path):
    return json.loads(Path(path).read_bytes())


def lines(path):
    return [json.loads(row, parse_float=str) for row in path.read_bytes().splitlines()]


def pg(site, sql):
    command = ["runuser", "-u", site["reader"], "--", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
               "-d", site["database"]]
    return subprocess.check_output(command, input=sql.encode(), cwd="/", timeout=240)


def price_scope(site, cfg):
    """Guard identity and own/pool flags without reading retail or product material."""
    table = ident(cfg.tables["scope"])
    sql = f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='30s';
SELECT row_to_json(s) FROM (
    SELECT model_code, model_name, brand_name, own, in_pool
    FROM {table} WHERE {roster_filter(cfg)}) s;
ROLLBACK;"""
    roster = [json.loads(line) for line in pg(site, sql).splitlines()]
    require(roster and len(roster) == len({r["model_code"] for r in roster}), "Missing or duplicate price scope")
    return {sku: dict(scope=v["scope"]) for sku, v in fingerprints(roster, []).items()}


def coverage(site, cfg, year):
    table, scope = (ident(cfg.tables[k]) for k in ("retail", "scope"))
    sql = f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='60s';
SELECT json_build_array(dt_week::int, channel_type, count(distinct model_code))
FROM {table} WHERE dt_year::int={int(year)} AND model_code IN
(SELECT model_code FROM {scope} WHERE {roster_filter(cfg)})
GROUP BY dt_week::int, channel_type;
ROLLBACK;"""
    rows = defaultdict(dict)
    for line in pg(site, sql).splitlines():
        number, channel, count = json.loads(line)
        rows[week(year, number)][channel] = count
    return dict(rows)


def common(counts, channels, previous, today, floor):
    """Incomplete weeks stay local. Do not silently shrink the published window."""
    year, _ = parse_week(previous)
    limits = {}
    require(counts and counts.keys() == channels.keys() and 0 < floor <= 1, "Invalid coverage policy")
    for code, rows in counts.items():
        last = None
        require(rows, "No weekly coverage: " + code)
        for label in calendar_weeks(week(year, 1), max(rows)):
            y, n = parse_week(label)
            if date.fromisocalendar(y, n, 7) >= today:
                break
            if set(rows.get(label, {})) != set(channels[code]):
                break
            if label > previous and any(rows[label][k] < rows[last][k] * floor for k in channels[code]):
                break
            last = label
        require(last and last >= previous, "Published channel history incomplete: " + code)
        limits[code] = last
    return min(limits.values()), limits


def hold_weeks(site, cfg, common_label, ready):
    """Keep the latest validated, not-yet-common data outside the publication tree."""
    import os
    import tempfile
    from .engine import digest
    from tools.metric_graph.sources import read_extract

    folder = Path(site["state"]) / "ahead"
    folder.mkdir(exist_ok=True)
    target = folder / (cfg.category + ".jsonl")
    if ready == common_label:
        target.unlink(missing_ok=True)
        return None
    labels = calendar_weeks(common_label, ready)[1:]
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        file = Path(tmp) / "ahead"
        file.write_bytes(pg(site, export_sql(cfg, labels)))
        frozen = read_extract(file, cfg)
        require(frozen.weeks == labels and
                {(week(r["year"], r["week"]), r["channel_type"]) for r in frozen.controls}
                == {(label, ch) for label in labels for ch in site["channels"]}, "Channel drift during freeze")
        os.replace(file, target)
    return dict(weeks=labels, sha256=digest(target), groups=len(frozen.controls))


def profile_sql(cfg, *, include_dates=False):
    """The impact reader also needs the configured launch dates, absent in v1 hashes."""
    fields = ",".join(f'"slot{i}_{k}"' for i in range(1, 4) for k in ("tag", "title", "desc"))
    material = material_sql(cfg)
    if include_dates:
        dates = [ident(k) for k in cfg.facts["inputs"]["sku_attributes"]["parameter_fields"]
                 if k in {"online_month", "online_week"}]
        material = material.replace('"write_time"', ",".join(['"write_time"', *dates]), 1)
    require(material.count('"slot4_tag"') == 1, "Manufacturer mapping changed")
    return material.replace('"slot4_tag"', fields + ',"slot4_tag"')


def snapshot(site, cfg, through, folder, *, first=None, additions=(), reassigned=()):
    material = profile_sql(cfg)
    labels = calendar_weeks(first, through) if first else year_to_date(through)
    sql = [export_sql(cfg, labels), material, inventory_sql(cfg, through)]
    query = "\n".join(stmt.split("ROLLBACK;")[0].split("READ ONLY;", 1)[1] for stmt in sql)
    if additions:
        table = ident(cfg.tables["scope"])
        require(all(r["category_code"] == cfg.category and r["project_id"] == cfg.project
                    and r["in_pool"] is True and type(r["own"]) is bool for r in additions), "Invalid pool overlay")
        require(set(reassigned) <= {r["model_code"] for r in additions if r["own"]}, "Unknown promotion")
        omit = ""
        if reassigned:
            codes = ",".join(literal(k) for k in sorted(reassigned))
            omit = (f" WHERE NOT (project_id={literal(cfg.project)} AND category_code={literal(cfg.category)} "
                    f"AND model_code IN ({codes}))")
        virtual = (f"(SELECT * FROM {table}{omit} UNION ALL SELECT * FROM json_populate_recordset("
                   f"NULL::{table},{literal(canonical(additions))}::json)) AS candidate_scope")
        query = query.replace("FROM " + table, "FROM " + virtual)
    data = pg(site, "BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n" + query + "\nROLLBACK;")
    files = dict(raw=bytearray(), material=bytearray(), inventory=bytearray())
    for line in data.splitlines(keepends=True):
        key = "raw" if line.startswith(b'{"kind"') or b'"kind":"header"' in line[:100] else (
            "material" if line.startswith(b'{"source"') else "inventory")
        files[key].extend(line)
    for name, blob in files.items():
        require(blob, "Incomplete snapshot " + name)
        (folder / name).write_bytes(blob)


def price_days(today, span, since):
    yesterday = today - timedelta(days=1)
    start = min(yesterday - timedelta(days=span - 1), date.fromisoformat(since))
    return [(start + timedelta(days=i)).isoformat() for i in range((yesterday - start).days + 1)]


def prices(profile, env, cfg, days, *, titles=False):
    """Executed as the price reader. The password never enters argv or the release."""
    import pymysql

    keys = dict(token.split("=", 1) for token in shlex.split(env.read_text(), comments=True) if "=" in token)
    settings = read(profile)
    password = keys[settings.pop("password_env")]
    with pymysql.connect(**settings, password=password, ssl={"check_hostname": False},
                         connect_timeout=10, read_timeout=120, cursorclass=pymysql.cursors.SSCursor) as db:
        with db.cursor() as cursor:
            cursor.execute("SHOW SESSION STATUS LIKE 'Ssl_cipher'")
            require(cursor.fetchall()[0][1], "TLS required")
            query = daily_sql(cfg, days)
            if titles:
                query = query.replace("'source','checker',", "'source','checker','title',goods_name,")
                require(query.count("'title',goods_name") == 1, "Missing listing title")
            for statement in query.split(";"):
                if statement.strip():
                    cursor.execute(statement)
                    if cursor.description:
                        for row, in cursor:
                            yield json.loads(row)


def effective(rows, skip):
    return sorted({canonical({k: v for k, v in r.items() if k not in skip}) for r in rows})


def merge_daily(old, incoming, days, floor):
    """Replace complete feed/day partitions. Preserve late, missing or partial ones for retry."""
    def group(rows):
        result = defaultdict(list)
        for r in rows:
            require(r["source"] in FEEDS, "Unexpected price source")
            result[r["source"], r["day"]].append(r)
        return result

    prior, new = group(old), group(incoming)
    pending, delta = [], []
    for day in days:
        for feed in FEEDS:
            key = feed, day
            rows = new.get(key, [])
            before = prior.get(key, [])
            baseline = before or next((prior[k] for k in sorted(prior, reverse=True)
                                      if k[0] == feed and k[1] < day), [])
            if not rows or len(rows) < floor * len(baseline) or (
                    feed == "market_order" and not {str(r["hour"]) for r in baseline} <=
                    {str(r["hour"]) for r in rows}):
                pending.append([feed, day])
                continue
            ids = {r["id"] for r in rows}
            require(len(ids) == len(rows), "Duplicate price row id")
            if effective(rows, {"written", "id"}) != effective(before, {"written", "id"}):
                delta.append([feed, day])
                prior[key] = rows
    return [r for k in sorted(prior) for r in prior[k]], pending, delta


def fingerprints(scope, material, *, business=False):
    """Hashes exclude write timestamps. Preserve original rows separately for evidence."""
    result = {}
    groups = defaultdict(lambda: defaultdict(list))
    for r in material:
        groups[r["row"]["model_code"]][r["source"]].append(r["row"])
    for item in scope:
        sku = item["model_code"]
        source = groups[sku]
        roles = [r for r in source["manufacturer"] if any(k.startswith("slot1_") for k in r)]
        # Keep the original protocol for signed v1 checkpoints. Compare content
        # separately. A renumbered source must never authorize unattended publication.
        ignore = {"id"} if business else set()
        positions = [{k: v for k, v in r.items()
                      if k.startswith(("slot1_", "slot2_", "slot3_")) or k == "id"
                      or (business and k == "data_period")} for r in roles]
        result[sku] = dict(
            scope=hash_of([item[k] for k in ("model_name", "brand_name", "own", "in_pool")]),
            attributes=hash_of(effective(source["attributes"], {"write_time"})),
            manufacturer=hash_of(effective(source["manufacturer"], ignore | {"updated_at"} |
                {k for r in roles for k in r if k.startswith(("slot1_", "slot2_", "slot3_"))})),
            positioning=hash_of(effective(positions, ignore)))
    return result
