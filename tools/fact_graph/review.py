"""Build a private review graph for the SKUs in one category's selling-point table."""

import argparse
import csv
import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path


def merge(base, overrides):
    result = dict(base)
    for key, value in overrides.items():
        result[key] = merge(result[key], value) if isinstance(result.get(key), dict) and isinstance(value, dict) else value
    return result


def load_config(path):
    overlay = json.loads(path.read_text())
    cfg = merge(json.loads((path.parent / overlay.pop("extends")).read_text()), overlay)
    model = json.loads((path.parent / cfg["graph_model"]).read_text())
    for edge in model["edges"].values():
        if {edge["from"], edge["to"]} - model["nodes"].keys():
            raise ValueError("Unknown graph edge endpoint")
    return cfg, model


def ident(name):
    parts = name.split(".")
    if not parts or any(not re.fullmatch("[a-z_][a-z0-9_]*", p) for p in parts):
        raise ValueError(f"Invalid SQL identifier: {name!r}")
    return ".".join(f'"{p}"' for p in parts)


def literal(value):
    return "'" + str(value).replace("'", "''") + "'"


def approved_rows(cfg):
    selection = cfg["sku_scope"].get("manufacturer_rows")
    if selection is not None and (not isinstance(selection, dict) or not selection or
            not all(isinstance(sku, str) and sku.strip() and isinstance(row, dict)
                    and row.get("row_id") is not None and isinstance(row.get("period"), str)
                    and row["period"].strip() for sku, row in selection.items())):
        raise ValueError("Invalid explicit manufacturer row selection")
    return selection


def review_sql(cfg, *, selected=None, roster_codes=None):
    """Select the configured inputs in one source-local read-only transaction."""
    inputs, periods = cfg["inputs"], cfg["periods"]
    sp, dim, week = (inputs[k] for k in ("sku_selling_points", "sku_attributes", "weekly_retail"))
    categories = ", ".join(literal(v) for v in sp["category_filter"]["values"])
    sku = ident(sp["sku_field"])
    period = ident(sp["period_filter"]["field"])
    selection = approved_rows(cfg)
    condition = f"{period} = {literal(periods['manufacturer'])}"
    if selection is not None:
        keys = ", ".join("(" + ", ".join(map(literal, (code, row["row_id"], row["period"]))) + ")"
                         for code, row in sorted(selection.items()))
        condition = f"({sku}, {ident(sp['row_id'])}, {period}) in ({keys})"
    roster = (f"select * from {ident(sp['table'])} where {ident(sp['category_filter']['field'])} in ({categories}) "
              f"and {condition}")
    chosen = (f" in (select {sku} from roster)" if roster_codes is None else
              " in (" + ", ".join(literal(code) for code in sorted(roster_codes)) + ")")
    week_terms = [f"{ident(col)}::integer = {int(periods['weekly'][key])}" for key, col in week["period_fields"].items()]
    fields = cfg["field_groups"]["retail"]
    data = {
        "sku_selling_points": "select * from roster",
        "sku_attributes": f"select * from {ident(dim['table'])} where {ident(dim['sku_field'])}{chosen}",
        "weekly_retail": f"select * from {ident(week['table'])} where {ident(fields['sku'])}{chosen} and " + " and ".join(week_terms),
    }
    if set(data) != set(cfg["review_scope"]["inputs"]):
        raise ValueError("Review extraction and configured review scope differ")
    if roster_codes is not None and (not roster_codes or "sku_selling_points" in (selected or data)):
        raise ValueError("An external SKU roster requires a nonempty list and attribute/retail inputs")
    selects = [f"select json_build_object('input',{literal(k)},'table',{literal(inputs[k]['table'])},"
               f"'row',row_to_json(r))::text from ({data[k]}) r" for k in (selected or data)]
    prefix = "WITH roster AS (" + roster + ")\n" if roster_codes is None else ""
    return ("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;\n"
            "SET LOCAL statement_timeout='120s';\n" + prefix
            + "\nUNION ALL\n".join(selects) + ";\nCOMMIT;\n")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True, allow_nan=False)


def hash_of(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def snapshot_dir(cfg):
    storage = cfg["snapshot"]
    leaf = Path(storage["directory_template"].format(
        project_id=cfg["project_id"], category_code=cfg["category"]["code"],
        manufacturer_period=cfg["periods"]["manufacturer"], weekly_label=cfg["periods"]["weekly"]["label"],
        batch_version=cfg["batch_version"]))
    if leaf.is_absolute() or ".." in leaf.parts:
        raise ValueError("Snapshot directory template must be relative to its configured root")
    return Path(os.environ[storage["root_env"]]) / leaf


class ReviewGraph:
    def __init__(self, cfg, model, scope=None):
        self.cfg, self.model = cfg, model
        self.nodes, self.edges, self.selling_point_rows = {}, {}, []
        self.common = {"project_id": cfg["project_id"], "category_code": cfg["category"]["code"],
                       "category_name": cfg["category"]["name"], "graph_name": cfg["publish"]["graph_name"]}
        self.scope = scope or cfg["review_scope"]["name"]
        batch = {**self.common, "weekly_label": cfg["periods"]["weekly"]["label"],
                 "manufacturer_period": cfg["periods"]["manufacturer"], "batch_version": cfg["batch_version"]}
        self.common["batch_key"] = hash_of([batch[k] for k in cfg["publish"]["batch_key_fields"]])
        self.missing = cfg["fact_rules"]["unknown_values"]

    def known(self, value):
        return (value.strip() if isinstance(value, str) else value) not in self.missing

    def node(self, kind, values, evidence=None):
        data = {**self.common, **values}
        spec = self.model["nodes"][kind]
        key = [data[k] for k in spec["key"]]
        if any(not self.known(v) for v in key):
            raise ValueError(f"Missing {kind} identity")
        uid = kind + "-" + hash_of(key)
        record = {"id": uid, "kind": kind, "key": key, "title": spec["title"].format_map(data), "data": values}
        if evidence is not None:
            record["evidence"] = evidence
        if uid in self.nodes and self.nodes[uid] != record:
            raise ValueError(f"Conflicting records for {kind} key {key}")
        self.nodes[uid] = record
        return uid

    def link(self, event, ends, evidence):
        for kind, spec in self.model["edges"].items():
            if spec["on"] == event:
                a, b = ends[spec["from"]], ends[spec["to"]]
                edge = self.edges.setdefault((kind, a, b), {"kind": kind, "name": spec["name"],
                                                             "from": a, "to": b, "evidence": []})
                if evidence not in edge["evidence"]:
                    edge["evidence"].append(evidence)

    def build(self, inputs):
        cfg = self.cfg["inputs"]
        sp, dim = cfg["sku_selling_points"], cfg["sku_attributes"]
        rows = defaultdict(list)
        selection = approved_rows(self.cfg)
        for r in inputs["sku_selling_points"]:
            sku = r[sp["sku_field"]]
            period = r[sp["period_filter"]["field"]]
            if selection is not None:
                if selection.get(sku) != {"row_id": r[sp["row_id"]], "period": period} or sku in rows:
                    raise ValueError("Selling-point record differs from the selected row")
            if r[sp["category_filter"]["field"]] not in sp["category_filter"]["values"] or (selection is None and period != self.cfg["periods"]["manufacturer"]):
                raise ValueError("Selling-point record outside configured category/period")
            rows[sku].append(r)
        if selection is not None and rows.keys() != selection.keys():
            raise ValueError("Incomplete selected manufacturer SKU roster")
        if not rows:
            raise ValueError("Empty selling-point cohort")
        attrs = {}
        for r in inputs["sku_attributes"]:
            sku = r[dim["sku_field"]]
            if sku not in rows or sku in attrs:
                raise ValueError(f"Unexpected or duplicate attribute row: {sku}")
            attrs[sku] = r
        batch = self.node("batch", {"scope": self.scope})
        category = self.node("category", {"category_name": self.cfg["category"]["name"]})
        products = {}
        for sku, statements in sorted(rows.items()):
            attr = attrs.get(sku)
            model = attr[dim["model_field"]] if attr and self.known(attr[dim["model_field"]]) else statements[0][sp["model_field"]]
            ref = {"table": sp["table"], "row_ids": sorted(r[sp["row_id"]] for r in statements)}
            product_data = {"model_code": sku, "model_name": model}
            if attr:
                product_data["registered_brand"] = {key: attr[col] for key, col in dim["brand_columns"].items()}
                product_data["brand_source"] = {"table": dim["table"], "model_code": sku}
            product = self.node("sku", product_data, ref)
            products[sku] = product
            self.link("sku", {"batch": batch, "category": category, "sku": product}, ref)
            if attr:
                self.attributes(sku, product, attr, dim)
            for r in statements:
                self.selling_points(sku, product, r, sp)
        self.retail(inputs["weekly_retail"], products)
        return products

    def attributes(self, sku, product, row, spec):
        ref = {"table": spec["table"], "model_code": sku, "source_time": row[spec["source_time_field"]]}
        brand = {k: row[v] for k, v in spec["brand_columns"].items()}
        ends = {"sku": product}
        if self.known(brand["brand_code"]) and self.known(brand["brand_name"]):
            ends["brand"] = self.node("brand", {k: brand[k] for k in ("brand_code", "brand_name")})
            self.link("registered_brand", ends, ref)
            if self.known(brand["sub_brand_code"]) and self.known(brand["sub_brand_name"]):
                ends["sub_brand"] = self.node("sub_brand", brand)
                self.link("registered_sub_brand", ends, ref)
        for field in spec["parameter_fields"]:
            value = row[field]
            if self.known(value):
                ends["parameter"] = self.node("parameter", {"model_code": sku, "field": field, "raw": value}, ref)
                self.link("parameter", ends, ref)

    def selling_points(self, sku, product, row, spec):
        for group in spec["slot_groups"]:
            for i, slot in enumerate(group["slots"]):
                texts = {key: row[template.format(slot=slot)] for key, template in spec["slot_columns"].items()}
                if not any(self.known(v) for v in texts.values()):
                    continue
                kind = group["output_kind"]
                ref = {"source_table": spec["table"], "row_id": row[spec["row_id"]], "slot": slot}
                data = {**ref, **texts, "model_code": sku, "role": group["role"],
                        "period": row[spec["period_filter"]["field"]], "source_category": row[spec["category_filter"]["field"]],
                        "source_brand": row[spec["brand_field"]], "source_time": row[spec["source_time_fields"][-1]]}
                if "display_ranks" in group:
                    data["display_rank"] = group["display_ranks"][i]
                node = self.node(kind, data, ref)
                self.link(kind, {"sku": product, kind: node}, ref)
                self.selling_point_rows.append({**data, "kind": kind, "id": node})

    def retail(self, rows, products):
        spec, fields = self.cfg["inputs"]["weekly_retail"], self.cfg["field_groups"]["retail"]
        period = self.cfg["periods"]["weekly"]
        identity = spec.get("row_identity", "source_id")
        if identity not in ("source_id", "snapshot_content"):
            raise ValueError("Unknown weekly retail row identity")
        grouped, seen = defaultdict(dict), {}
        occurrences = Counter()
        for r in rows:
            sku, channel = (r[fields[k]] for k in ("sku", "channel"))
            if (sku not in products or not self.known(channel)
                    or any(int(r[col]) != period[k] for k,col in spec["period_fields"].items())):
                raise ValueError("Unexpected weekly retail row")
            # Count a complete frozen source row once for both measures, retaining its multiplicity.
            digest = hash_of(r)
            if identity == "source_id":
                rid = r[fields["row_id"]]
                if not self.known(rid) or (rid in seen and seen[rid] != digest):
                    raise ValueError("Missing or duplicate weekly retail row identity")
                seen[rid] = digest
            occurrences[digest] += 1
            grouped[sku, channel][digest] = r
        for (sku, channel), unique in grouped.items():
            group = unique.values()
            excluded = sum(occurrences[key] - 1 for key in unique)
            ref = {"table": spec["table"]}
            if excluded:
                ref["excluded_duplicate_rows"] = excluded
            if identity == "snapshot_content":
                ref["content_sha256_counts"] = {key: occurrences[key] for key in sorted(unique)}
            else:
                ref["row_ids"] = sorted(r[fields["row_id"]] for r in group)
                if excluded:
                    ref["repeated_row_ids"] = sorted(
                        [row[fields["row_id"]], occurrences[key]] for key, row in unique.items() if occurrences[key] > 1
                    )
            data = {"model_code": sku, "period_label": period["label"], "channel": channel}
            for key in ("quantity_units", "amount_cny"):
                values = [r[fields[key]] for r in group]
                data[key] = str(sum(Decimal(str(v)) for v in values)) if all(self.known(v) for v in values) else None
            qty, amt = data["quantity_units"], data["amount_cny"]
            data["average_price_cny"] = str(Decimal(amt) / Decimal(qty)) if qty and amt and Decimal(qty) > 0 else None
            node = self.node("weekly_retail", data, ref)
            self.link("weekly_retail", {"sku": products[sku], "weekly_retail": node}, ref)


def materialize(config, source, dest, *, price_snapshot=None, reviewed_manifest=None):
    cfg, model = load_config(config)
    inputs = {k: [] for k in cfg["review_scope"]["inputs"]}
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for line in stream:
            obj = json.loads(line, parse_float=str)
            kind = obj["input"]
            if kind not in inputs or obj["table"] != cfg["inputs"][kind]["table"]:
                raise ValueError("Source does not match input mapping")
            inputs[kind].append(obj["row"])
            digest.update(line)
    if reviewed_manifest:
        previous = json.loads(reviewed_manifest.read_text())
        if previous["category"] != cfg["category"]["code"] or previous["source_sha256"] != digest.hexdigest():
            raise ValueError("Core snapshot differs from reviewed input")
    scope = cfg["publication_scope"]["name"] if price_snapshot else cfg["review_scope"]["name"]
    graph = ReviewGraph(cfg, model, scope)
    products = graph.build(inputs)
    excluded = sum(n["evidence"].get("excluded_duplicate_rows", 0)
                   for n in graph.nodes.values() if n["kind"] == "weekly_retail")
    if reviewed_manifest:
        if previous.get("weekly_excluded_duplicate_rows", 0) != excluded:
            raise ValueError("Weekly duplicate count differs from reviewed graph")
        core_nodes = dict(Counter(n["kind"] for n in graph.nodes.values()))
        if core_nodes != previous["nodes"] or len(graph.selling_point_rows) != previous["selling_point_table_rows"]:
            raise ValueError("SKU roster or fact totals differ from reviewed graph")
    stats = {k: len(v) for k, v in inputs.items()}
    supplement = {}
    if price_snapshot:
        from prices import attach_prices
        supplement = attach_prices(graph, products, price_snapshot, stats)
    if dest.exists():
        raise ValueError("Use a fresh directory for each review")
    dest.parent.mkdir(parents=True, exist_ok=True)
    files = cfg["outputs"]
    manifest = {"category": cfg["category"]["code"], "scope": scope, "batch_key": graph.common["batch_key"],
                "source_sha256": digest.hexdigest(), "config_sha256": hash_of([cfg, model]),
                "weekly_excluded_duplicate_rows": excluded,
                "input_rows": stats, "omitted_inputs": sorted(cfg["inputs"].keys()-stats.keys()), **supplement,
                "nodes": dict(Counter(n["kind"] for n in graph.nodes.values())),
                "edges": dict(Counter(e["kind"] for e in graph.edges.values())), "output_sha256": {}}
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        out = Path(tmp) / "graph"
        out.mkdir()
        records = {"nodes": [graph.nodes[k] for k in sorted(graph.nodes)],
                   "edges": [graph.edges[k] for k in sorted(graph.edges)],
                   "selling_points": sorted(graph.selling_point_rows, key=lambda r:(r["model_code"], r["row_id"], r["slot"]))}
        for k, items in records.items():
            path = out / files[k]
            with path.open("w", encoding="utf-8") as f:
                for row in items:
                    f.write(canonical(row) + "\n")
            manifest["output_sha256"][k] = hashlib.sha256(path.read_bytes()).hexdigest()
        columns = {"model_code": "型号编码", "period": "资料期次", "source_category": "品类原值",
                   "source_brand": "品牌原值", "role": "栏目", "slot": "原槽位", "display_rank": "商详顺序",
                   "tag": "标签", "title": "标题", "description": "说明", "source_table": "原表", "row_id": "原表行ID"}
        path = out / files["selling_points_review"]
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(columns.values())
            writer.writerows([r.get(k) for k in columns] for r in records["selling_points"])
        manifest["output_sha256"]["selling_points_review"] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest["selling_point_table_rows"] = len(records["selling_points"])
        (out / files["manifest"]).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        out.rename(dest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sql, build = sub.add_parser("sql"), sub.add_parser("build")
    for p in (sql, build):
        p.add_argument("--config", type=Path, required=True)
    build.add_argument("--input", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "sql":
        print(review_sql(load_config(args.config)[0]))
    else:
        print(canonical(materialize(args.config, args.input, args.out)))


if __name__ == "__main__":
    main()
