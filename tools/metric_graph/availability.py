"""Describe usable evidence per SKU. A gap is scoped to one source and window."""
from collections import Counter, defaultdict
from dataclasses import dataclass

from tools.fact_graph.review import hash_of, ident, literal
from .sources import _key, parse_week, require, week


def inventory_sql(cfg, through):
    """Presence checks only. Never copy sales totals, descriptions or price estimates."""
    year, cutoff = parse_week(through)
    spec = cfg.facts["inputs"]["sku_selling_points"]
    slots = [s for group in spec["slot_groups"] if group["output_kind"] == "selling_point" for s in group["slots"]]
    fields = [ident(spec["slot_columns"][k].format(slot=s)) for s in slots for k in ("title", "description")]
    require(fields, "Missing claim field mapping")
    return f"""BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL statement_timeout='60s';
WITH pool AS (
 SELECT project_id,category_code,version,model_code,brand_name,model_name
 FROM {ident(cfg.tables["scope"])}
 WHERE project_id={literal(cfg.project)} AND category_code={literal(cfg.category)}
), history AS (
 SELECT model_code, array_agg(DISTINCT dt_week::int ORDER BY dt_week::int) AS observed,
        array_agg(DISTINCT dt_week::int ORDER BY dt_week::int) FILTER (WHERE sale_num>0) AS positive
 FROM {ident(cfg.tables["retail"])}
 WHERE model_code IN (SELECT model_code FROM pool)
   AND dt_year::int={year} AND dt_week::int BETWEEN 1 AND {cutoff}
 GROUP BY model_code
), materials AS (
 SELECT model_code, json_agg(json_build_object('id',id,'period',data_period,'category',category,
   'brand',brand,'model',model_name,'filled',EXISTS (
       SELECT 1 FROM unnest(ARRAY[{','.join(fields)}]) t(v)
       WHERE trim(coalesce(v,'')) NOT IN ('','-'))) ORDER BY id) AS claims
 FROM {ident(cfg.tables["manufacturer"])} WHERE model_code IN (SELECT model_code FROM pool)
 GROUP BY model_code
)
SELECT row_to_json(r) FROM (
 SELECT p.*, {literal(through)} AS through, coalesce(h.observed,'{{}}') AS observed,
        coalesce(h.positive,'{{}}') AS positive, coalesce(m.claims,'[]'::json) AS claims
 FROM pool p LEFT JOIN history h USING(model_code) LEFT JOIN materials m USING(model_code)
) r ORDER BY model_code;
ROLLBACK;"""


@dataclass(frozen=True)
class Inventory:
    project_id: str
    category_code: str
    version: str
    model_code: str
    brand_name: str | None
    model_name: str | None
    through: str
    observed: list[int]
    positive: list[int]
    claims: list[dict]

    def validate(self, item):
        require(all(getattr(self, k) == item[k] for k in
                    ("project_id", "category_code", "version", "model_code", "model_name", "brand_name")),
                "Inventory identity mismatch")
        year, end = parse_week(self.through)
        for numbers in (self.observed, self.positive):
            require(numbers == sorted(set(numbers)) and all(type(n) is int and 1 <= n <= end for n in numbers),
                    "Invalid inventory weeks")
        require(set(self.positive) <= set(self.observed), "Positive week without observation")
        return year

    def material(self, labels):
        if not self.claims:
            return "no_source_row", []
        exact = [r for r in self.claims if r["category"] in labels and _key(self.model_name)
                 and _key(self.brand_name) and _key(r["model"]) == _key(self.model_name)
                 and _key(r["brand"]) == _key(self.brand_name)]
        if not exact:
            return "identity_review", []
        require(all(type(r["filled"]) is bool for r in exact), "Unknown claim presence")
        refs = [dict(row_id=r["id"], period=r["period"]) for r in exact if r["filled"]]
        return ("available" if refs else "empty_claim_fields"), refs


def attach_availability(graph, cfg, roster, ledger, rows, weeks, domain_loaded):
    inventory = [Inventory(**r) for r in rows]
    require(len(inventory) == len(roster) and {r.model_code for r in inventory} == roster.keys(),
            "Incomplete or duplicated inventory")
    require({r.through for r in inventory} == {max(weeks)}, "Inventory cutoff mismatch")
    by_sku, weekly = defaultdict(Counter), defaultdict(list)
    for edge in graph.edges.values():
        if edge["from"].startswith("sku:"):
            by_sku[edge["from"][4:]][edge["kind"]] += 1
    for r in ledger:
        weekly[r["sku"]].append(r)
    digest = hash_of(rows)
    graph.node("snapshot:inventory", through=max(weeks), digest=digest,
               claim_table=cfg.tables["manufacturer"], weekly_table=cfg.tables["retail"])
    for source in ("scope", "manufacturer", "retail"):
        graph.link("snapshot:inventory", "checks_source", "source:" + source)
    totals = Counter()
    for row in inventory:
        code = row.model_code
        item = roster[code]
        year = row.validate(item)
        raw, refs = row.material(cfg.facts["category"]["price_labels"])
        counts = by_sku[code]
        if item["status"] != "matched":
            product = "identity_review"
        elif not domain_loaded:
            product = "graph_not_checked"
        elif counts["has_product_group"]:
            product = "linked"
        elif counts["has_profile"] and raw == "available":
            product = "manufacturer_only"
        elif raw == "available":
            product = "pending_graph"
        else:
            product = raw
        totals[product] += 1
        metric_weeks = {k: sorted({r["week"] for r in weekly[code] if r[k] is not None})
                        for k in ("units", "revenue", "average_cny")}
        if item["status"] == "matched":
            actual = {r["week"] for r in weekly[code] if parse_week(r["week"])[0] == year}
            history = {week(year, n) for n in row.observed}
            require(history.intersection(weeks) == actual, "Weekly window changed since freeze")
        ref = "availability:" + code
        graph.node(ref, sku=code, identity=item["status"], product=product, raw_claims=raw, claim_refs=refs,
                   graph_claims=counts["has_claim"] if domain_loaded else None,
                   approved_choices=counts["compares_to"] if domain_loaded else None,
                   memberships=counts["member_of"] if domain_loaded else None,
                   requested_weeks=weeks, metric_weeks=metric_weeks, history_through=row.through,
                   observed_weeks_ytd=len(row.observed), positive_weeks_ytd=len(row.positive),
                   last_positive_week=week(year, row.positive[-1]) if row.positive else None,
                   evidence_id=hash_of(vars(row)))
        graph.link("sku:" + code, "has_availability", ref)
        graph.link(ref, "checked_in", "snapshot:inventory")
    return dict(rows=len(rows), cutoff=max(weeks), digest=digest, product=dict(totals))
