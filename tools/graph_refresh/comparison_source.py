"""Read candidate evidence independently from the two monitoring feeds."""
from collections import Counter
from datetime import date
from decimal import Decimal
import json
import re

from tools.fact_graph.review import ident, literal, hash_of
from tools.metric_graph.sources import configuration, parse_week, require, week
from .admission import own_brands, norm, missing
from .admission_source import pool, periods
from .sources import pg


def read_market(site, code, weeks):
    """Return attributes, optional product material and deduplicated weekly channels, one snapshot."""
    cfg = configuration(code)
    dim, retail, materials = (ident(cfg.tables[k]) for k in ("attributes", "retail", "manufacturer"))
    last = date.fromisocalendar(*parse_week(weeks[-1]), 7)
    start, _ = periods(last, weeks[-1])
    dates = ",".join(f"('{year}','{w}')" for year, w in map(parse_week, weeks))
    channel = ",".join(map(literal, site["channels"]))
    sql = f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
    SET LOCAL statement_timeout='90s';
    WITH raw AS (SELECT DISTINCT * FROM {retail}
          WHERE (dt_year,dt_week) IN ({dates}) AND channel_type IN ({channel})),
    sales AS (SELECT model_code,dt_year,dt_week,channel_type,
          CASE WHEN count(sale_num)=count(*) THEN sum(sale_num)::text END qty,
          CASE WHEN count(sale_amt)=count(*) THEN sum(sale_amt)::text END amt
          FROM raw GROUP BY 1,2,3,4),
    channels AS (SELECT model_code, json_agg(json_build_array(dt_year,dt_week,channel_type,qty,amt)
          ORDER BY dt_year,dt_week,channel_type) obs FROM sales GROUP BY 1),
    publication AS (SELECT *,dense_rank() OVER (PARTITION BY model_code ORDER BY data_period DESC) pos
          FROM {materials} WHERE data_period BETWEEN {literal(start)} AND {literal(last.isoformat()[:7])})
    SELECT json_build_array(row_to_json(d),row_to_json(p),c.obs)
    FROM {dim} d LEFT JOIN channels c USING(model_code)
    LEFT JOIN publication p ON p.model_code=d.model_code AND p.pos=1
    WHERE c.obs IS NOT NULL OR p.id IS NOT NULL ORDER BY d.model_code,p.id;
    ROLLBACK;"""
    return [json.loads(line) for line in pg(site, sql).splitlines()]


def observations(code, sku, series, weeks):
    table = configuration(code).tables["retail"]
    weekly, cells = [], {}
    amount = units = Decimal(0)
    for y, w, ch, qty, amt in series:
        label = week(int(y), int(w))
        require(label in weeks, "Unexpected comparison week")
        q, a = Decimal(qty or "0"), Decimal(amt or "0")
        if q <= 0 or a <= 0:
            continue
        weekly.append(dict(sku=sku, week=label, channel=ch, quantity=qty, amount=amt,
                           evidence_id=hash_of([table, sku, label, ch, qty, amt]), source=table))
        if label in weeks[-4:]:
            cells[label, ch] = float(a/q)
            units += q
            amount += a
    return weekly, dict(cells=cells, mean=float(amount/units) if units else None)


def candidates(data, records, brands):
    """Identity and buyer-facing product evidence, without inventing missing readings."""
    scope = data["graph"]["scope"]
    code = scope["category_code"]
    weeks = data["graph"]["tracking"]["weeks"]
    copies = Counter(a["model_code"] for a, _, _ in records)
    known = {(norm(a["brand_name"]), norm(a["model_name"])) for a in data["attributes"].values()}
    keys = Counter((norm(a["brand_name"]), norm(a["model_name"])) for a, _, _ in records)
    for attrs, source, series in records:
        sku = attrs["model_code"]
        brand, model = attrs["brand_name"], attrs["model_name"]
        pair = norm(brand), norm(model)
        if (sku in data["scope"] or copies[sku] != 1 or not re.fullmatch("[A-Z]{2}[0-9]{8}", sku or "")
                or missing(brand) or missing(model) or norm(model).isdigit() or pair in known or keys[pair] != 1):
            continue
        try:
            capacity = float(attrs[data["capacity"]])
        except (TypeError, ValueError):
            continue
        if not 0 < capacity < float("inf"):
            continue
        if source and (norm(source["model_name"]) != norm(model)
                       or norm(source["brand"]) not in (norm(brand), norm(attrs.get("sub_brand_name")))):
            continue
        doc = source or {}
        text = {f"E{i}.{n}": doc[f"slot{i}_{field}"] for i in range(1, 14)
                for n, field in enumerate(("title", "desc"), 1) if not missing(doc.get(f"slot{i}_{field}"))}
        weekly, prices = observations(code, sku, series or [], weeks)
        if not weekly and not text:
            continue
        # The commercial brand can differ from the parent manufacturer.
        # Use the same validated label as admission when a publication exists.
        brand = doc.get("brand") or brand
        own = norm(brand) in brands
        evidence = hash_of([scope, attrs, doc, weekly])
        identity = dict(model=model, brand=brand, own=own, in_pool=False, evidence=evidence, weekly=weekly)
        yield sku, identity, attrs, text, prices, doc.get("id")


def market(site, data):
    code = data["graph"]["scope"]["category_code"]
    weeks = data["graph"]["tracking"]["weeks"]
    records = read_market(site, code, weeks)
    return candidates(data, records, own_brands(pool(site)))
