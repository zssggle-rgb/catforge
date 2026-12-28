"""Bounded, read-only evidence for SKU codes observed in daily checker data."""
from datetime import date, timedelta
import json
import re

from tools.fact_graph.review import ident, literal
from tools.metric_graph.sources import configuration, parse_week, require
from .sources import pg


def records(site, statement):
    sql = ("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;SET LOCAL statement_timeout='90s';\n"
           + statement + ";\nROLLBACK;")
    return [json.loads(x, parse_float=str) for x in pg(site, sql).splitlines()]


def pool(site):
    project, = {configuration(c).project for c in site["markets"]}
    return records(site, "SELECT row_to_json(s) FROM public.sku_pool s WHERE project_id="
                   + literal(project) + " ORDER BY category_code,model_code")


def images(site, ids):
    if not ids:
        return {}
    require(all(type(k) is int and k > 0 for k in ids), "Invalid manufacturer reference")
    # The normal market reader has no image access. Return counts only, never URLs.
    rows = records(dict(site, reader="postgres"), """
SET LOCAL ROLE catforge_app;
SELECT json_build_array(m.id,count(*),min(i.id))
FROM public.model_point_comparison m JOIN public.model_point_comparison_image i
ON m.id=i.mpc_id AND m.model_code=i.model_code AND m.data_period=i.data_period
WHERE m.id IN (""" + ",".join(map(str, ids)) + ") GROUP BY m.id")
    return {k: [count, first] for k, count, first in rows}


def periods(day, through):
    year, month = divmod(day.year * 12 + day.month - 1 - 3, 12)
    stop = date.fromisocalendar(*parse_week(through), 1)
    weeks = [(stop - timedelta(weeks=i)).isocalendar()[:2] for i in range(4)]
    return f"{year:04}-{month + 1:02}", weeks


def fetch(site, code, keys, day, through):
    if not keys:
        return {}
    require(all(re.fullmatch("[A-Z]{2}[0-9]{8}", k) for k in keys), "Invalid price SKU")
    cfg = configuration(code)
    earliest, weeks = periods(day, through)
    values = ",".join(map(literal, sorted(keys)))
    period = ",".join(f"('{y}','{n}')" for y, n in weeks)
    channels = ",".join(map(literal, site["channels"]))
    columns = ["model_code", "brand_name", "sub_brand_name", "model_name",
               *cfg.facts["inputs"]["sku_attributes"]["parameter_fields"]]
    query = f"""
WITH attrs AS (SELECT {','.join(map(ident, columns))} FROM {ident(cfg.tables['attributes'])}
              WHERE model_code IN ({values})),
materials AS (SELECT m.*, dense_rank() OVER (PARTITION BY model_code ORDER BY data_period DESC) AS rank
              FROM {ident(cfg.tables['manufacturer'])} m WHERE model_code IN ({values})
              AND data_period BETWEEN {literal(earliest)} AND {literal(day.isoformat()[:7])}),
sales AS (SELECT DISTINCT dt_year,dt_week,channel_type,model_code,sale_num,sale_amt,price,write_time
          FROM {ident(cfg.tables['retail'])} WHERE model_code IN ({values})
          AND (dt_year, dt_week) IN ({period}) AND channel_type IN ({channels})),
sold AS (SELECT model_code,sum(sale_num) AS units,sum(sale_amt) AS revenue FROM sales
         GROUP BY model_code HAVING sum(sale_num)>0 AND sum(sale_amt)>0)
SELECT json_build_array(a.model_code,row_to_json(a),row_to_json(m),row_to_json(s))
FROM attrs a LEFT JOIN materials m ON a.model_code=m.model_code AND m.rank=1
LEFT JOIN sold s ON s.model_code=a.model_code ORDER BY a.model_code,m.id"""
    data = records(site, query)
    counts = images(site, [m["id"] for _, _, m, _ in data if m])
    result = {}
    for sku, attrs, material, sales in data:
        m = material or {}
        result.setdefault(sku, []).append((attrs, m, sales, counts.get(m.get("id"))))
    return result
