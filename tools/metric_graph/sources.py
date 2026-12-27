"""Freeze a scoped read-only extract and resolve roster identities before aggregation."""

import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from tools.fact_graph.review import canonical, hash_of, ident, literal, load_config
from tools.sku_profiles.sku_identity import registered, same

CONFIG = Path(__file__).resolve().parents[2] / "configs"
CATALOG = CONFIG / "metric-graph/catalog.json"
ACTIVE = ("scope", "attributes", "retail")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def week(year, number):
    year, number = int(year), int(number)
    require(2000 <= year < 2100, "Invalid business year")
    date.fromisocalendar(year, number, 1)
    return f"{year % 100:02d}W{number:02d}"


def parse_week(label):
    require(isinstance(label, str) and re.fullmatch(r"\d{2}W\d{2}", label), "Expected YYWww")
    year, number = 2000 + int(label[:2]), int(label[3:])
    require(week(year, number) == label, "Invalid week")
    return year, number


def year_to_date(through):
    year, end = parse_week(through)
    return [week(year, i) for i in range(1, end + 1)]


def calendar_weeks(first, through):
    """Inclusive ISO sequence. December 28 is always in the final ISO week."""
    start, lo = parse_week(first)
    end, hi = parse_week(through)
    require(first <= through, "Reversed week window")
    return [week(y, w) for y in range(start, end + 1)
            for w in range(lo if y == start else 1,
                           (hi if y == end else date(y, 12, 28).isocalendar().week) + 1)]


def roster_filter(cfg):
    return (f"project_id={literal(cfg.project)} AND category_code={literal(cfg.category)} "
            "AND (own IS TRUE OR in_pool IS TRUE)")


def eligible_peer(item):
    return bool(item) and item["in_pool"] is True and item["own"] is False


@dataclass(frozen=True)
class Config:
    catalog: dict
    facts: dict
    model: dict
    tables: dict[str, str]

    @property
    def category(self):
        return self.facts["category"]["code"]

    @property
    def project(self):
        return self.facts["project_id"]


def configuration(category):
    catalog = json.loads(CATALOG.read_text())
    require(category in catalog["categories"], "Unknown category")
    facts, model = load_config(CONFIG / "fact-graph" / (catalog["categories"][category] + ".json"))
    require(facts["category"]["code"] == category, "Wrong category mapping")
    tables = {}
    for key, source in catalog["sources"].items():
        if "binding" in source:
            binding = source["binding"]
            tables[key] = binding if key == "scope" else facts["inputs"][binding]["table"]
            ident(tables[key])
    return Config(catalog, facts, model, tables)


def export_sql(cfg, weeks, *, models=()):
    """Use psql -XqAt -v ON_ERROR_STOP=1. No credentials, paths or mutable SQL in the extract."""
    require(weeks and len(set(weeks)) == len(weeks), "Missing or duplicate week")
    labels = sorted(weeks)
    periods = ",".join(f"({y},{w})" for y, w in map(parse_week, labels))
    tables = {k: ident(cfg.tables[k]) for k in ACTIVE}
    fields = {k: ", ".join(ident(f) for f in cfg.catalog["sources"][k]["fields"]) for k in ACTIVE}
    pool = f"SELECT {fields['scope']} FROM {tables['scope']} WHERE {roster_filter(cfg)}"
    if models:
        pool += " AND model_code IN (" + ",".join(map(literal, sorted(models))) + ")"
    where = f"model_code IN (SELECT model_code FROM ({pool}) roster)"
    weekly = (f"SELECT * FROM {tables['retail']} WHERE {where} AND "
              f"(dt_year::int, dt_week::int) IN ({periods})")
    queries = {
        "scope": pool,
        "attributes": f"SELECT {fields['attributes']} FROM {tables['attributes']} WHERE {where}",
        "retail": weekly,
        # An independent control, using all original columns prior to projection.
        "control": f"""SELECT model_code, dt_year::int AS year, dt_week::int AS week, channel_type,
            count(*) AS rows, CASE WHEN count(sale_num)=count(*) THEN sum(sale_num) END AS units,
            CASE WHEN count(sale_amt)=count(*) THEN sum(sale_amt) END AS revenue
            FROM (SELECT DISTINCT * FROM ({weekly}) raw) counted GROUP BY 1,2,3,4""",
    }
    header = {"project_id": cfg.project, "category_code": cfg.category, "weeks": labels,
              "tables": {k: cfg.tables[k] for k in ACTIVE}, "kind": "header"}
    sql = ["BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;", "SET LOCAL statement_timeout = '60s';",
           f"SELECT {literal(canonical(header))};"]
    for key, query in queries.items():
        sql.append(f"SELECT json_build_object('kind','{key}','row',r) FROM ({query}) r ORDER BY row_to_json(r)::text;")
    sql.extend([f"SELECT {literal(canonical({'kind': 'end'}))};", "ROLLBACK;"])
    return "\n".join(sql) + "\n"


@dataclass(frozen=True)
class Extract:
    weeks: list[str]
    digest: str
    roster: list[dict]
    attributes: list[dict]
    retail: list[dict]
    controls: list[dict]


def read_extract(path, cfg):
    raw = path.read_bytes()
    header, *body, tail = [json.loads(line, parse_float=str) for line in raw.splitlines()]
    require(tail == {"kind": "end"} and header["kind"] == "header", "Incomplete extract")
    require(header["project_id"] == cfg.project and header["category_code"] == cfg.category
            and header["tables"] == {k: cfg.tables[k] for k in ACTIVE}, "Extract scope mismatch")
    weeks = header["weeks"]
    require(weeks and weeks == sorted(set(weeks)), "Invalid week window")
    for label in weeks:
        parse_week(label)
    rows = {k: [] for k in (*ACTIVE, "control")}
    for entry in body:
        key, row = entry["kind"], entry["row"]
        require(key in rows and isinstance(row, dict), "Invalid extract record")
        if key in ACTIVE:
            require(set(cfg.catalog["sources"][key]["fields"]) <= row.keys(), f"Missing {key} column")
        require(isinstance(row["model_code"], str) and row["model_code"].strip(), "Missing model code")
        if key == "scope":
            require(row["project_id"] == cfg.project and row["category_code"] == cfg.category,
                    "Roster outside scope")
            require(all(v is None or type(v) is bool for v in (row["own"], row["in_pool"])),
                    "Invalid roster flags")
        if key == "retail":
            require(week(row["dt_year"], row["dt_week"]) in weeks, "Week outside scope")
        rows[key].append(row)
    versions = {row["version"] for row in rows["scope"]}
    require(len(versions) == 1 and all(versions), "Empty or mixed roster")
    codes = {row["model_code"] for row in rows["scope"]}
    require(len(codes) == len(rows["scope"]), "Duplicate roster key")
    require(all(row["model_code"] in codes for k in ("retail", "attributes", "control") for row in rows[k]),
            "Unexpected SKU")
    return Extract(weeks, hashlib.sha256(raw).hexdigest(), rows["scope"], rows["attributes"],
                   rows["retail"], rows["control"])


def _key(value):
    if not isinstance(value, str) or value.strip() in ("", "-"):
        return None
    return unicodedata.normalize("NFKC", value).strip().casefold()


def identities(extract):
    attributes = defaultdict(list)
    for row in extract.attributes:
        attributes[row["model_code"]].append(row)
    result = {}
    for item in sorted(extract.roster, key=lambda r: r["model_code"]):
        code = item["model_code"]
        candidates = attributes[code]
        name, brand = _key(item["model_name"]), _key(item["brand_name"])
        if item["own"] is False and item["in_pool"] is False:
            status = "archive_only"
        elif not candidates:
            status = "missing_attributes"
        elif not (name and brand) or None in (item["own"], item["in_pool"]):
            status = "unknown"
        elif not all(same(r["model_name"], name) and registered(brand, r) for r in candidates):
            status = "conflict"
        else:
            status = "matched"
        result[code] = {**item, "status": status, "evidence_id": hash_of(item),
                        "attribute_evidence": sorted(map(hash_of, candidates))}
    return result
