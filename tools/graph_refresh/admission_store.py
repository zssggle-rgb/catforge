"""Guarded pool membership writes, tied to the signed edition's exact membership delta."""
from pathlib import Path

from tools.fact_graph.review import canonical, literal
from tools.metric_graph.sources import require
from .admission import norm, own_brands
from .admission_source import pool
from .engine import digest
from .sources import pg, read


def additions(roster, decisions, source, stamp, first, last, *, allow_own=False):
    require(source.is_file(), "Missing admission source")
    pin = digest(source)
    rows = {}
    existing = {r["model_code"] for r in roster}
    brands = own_brands(roster)
    for key, item in sorted(decisions.items()):
        if item["reasons"]:
            continue
        require(item["own"] is (norm(item["brand"]) in brands), "Unexpected ownership")
        if item["own"] and not allow_own:
            continue
        code = item["category_code"]
        (project, label, version), = {(r["project_id"], r["category"], r["version"])
                                      for r in roster if r["category_code"] == code}
        require(key not in existing and key == item["model_code"]
                and item["price_rows"] and item["source_row"] and item["images"]
                and item["brand"] and item["model"], "Invalid pool addition")
        row = dict(project_id=project, category_code=code, category=label, version=version, model_code=key,
                   model_name=item["model"], brand_name=item["brand"], own=item["own"], in_pool=True,
                   source_file_id=pin, source_file_name=source.name, imported_at=stamp.isoformat(),
                   source_sheet=("direct-" if item["own"] else "checker-") + first.replace("-", "") + "-" + last.replace("-", ""))
        rows.setdefault(code, []).append(row)
    return rows


def verify(rows, expected):
    keys = set()
    for row in rows:
        sku = row["model_code"]
        item = expected[row["category_code"]]["members"][sku]
        require(type(row["own"]) is bool and row["in_pool"] is True and sku not in keys and
                item == {k: row[k] for k in ("brand_name", "model_name", "own", "in_pool")},
                "Unsigned pool addition")
        keys.add(sku)
    require(keys and len(rows) == sum(len(v.get("members", {})) for v in expected.values()),
            "Admission scope mismatch")


def payload(value):
    return "convert_from(decode('" + canonical(value).encode().hex() + "','hex'),'UTF8')::json"


def statement(before, rows, reverse=False, dry=False):
    project, = {r["project_id"] for r in before + rows}
    brands = own_brands(before)
    require(before and rows and len({r["model_code"] for r in rows}) == len(rows)
            and all(r["own"] is (norm(r["brand_name"]) in brands) and r["in_pool"] is True for r in rows)
            and not {r["model_code"] for r in before}.intersection(r["model_code"] for r in rows),
            "Only new monitored models with the correct brand role can be inserted")
    table = "public.sku_pool"
    check = f"""DO $guard$ BEGIN
IF EXISTS ((SELECT * FROM {table} WHERE project_id={literal(project)} EXCEPT ALL TABLE pg_temp.expected)
 UNION ALL (TABLE pg_temp.expected EXCEPT ALL SELECT * FROM {table} WHERE project_id={literal(project)}))
THEN RAISE EXCEPTION 'Concurrent SKU pool change'; END IF; END $guard$;"""
    extend = "INSERT INTO pg_temp.expected TABLE pg_temp.new_rows;"
    revert = f"DELETE FROM {table} s USING pg_temp.new_rows n WHERE s IS NOT DISTINCT FROM n;"
    update = f"INSERT INTO {table} TABLE pg_temp.new_rows;"
    return f"""BEGIN;
SET LOCAL ROLE catforge_app;
SET LOCAL lock_timeout='5s';
SET LOCAL statement_timeout='45s';
CREATE TEMP TABLE expected ON COMMIT DROP AS SELECT * FROM json_populate_recordset(NULL::{table},{payload(before)});
CREATE TEMP TABLE new_rows ON COMMIT DROP AS SELECT * FROM json_populate_recordset(NULL::{table},{payload(rows)});
LOCK TABLE {table} IN SHARE ROW EXCLUSIVE MODE;
{extend if reverse else ''}
{check}
{revert if reverse else update}
{'DELETE FROM pg_temp.expected s USING pg_temp.new_rows n WHERE s IS NOT DISTINCT FROM n;' if reverse else extend}
{check}
{'ROLLBACK' if dry else 'COMMIT'};"""


def change(site, path, pin, *, reverse=False, dry=False):
    path = Path(path)
    require(digest(path) == pin, "Admission journal changed")
    data = read(path)
    original = data["before"]
    if reverse:
        wanted = {r["model_code"] for r in data["rows"]}
        if all(r["model_code"] not in wanted for r in pool(site)):
            return
    sql = statement(original, data["rows"], reverse, dry)
    pg(dict(site, reader="postgres"), sql)
