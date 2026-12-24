"""Resolve the workbook's home and pool worksheets against CatForge source facts."""

import argparse
import json
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import load_workbook

from run import digest, write_state

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fact_graph"))
from review import ident, literal, load_config


def normalized(value):
    return "".join(unicodedata.normalize("NFKC", str(value or "")).split()).casefold()


def read_rosters(workbook, category, anchors_sheet, pool_sheet):
    rows = defaultdict(dict)
    with workbook.open("rb") as source:
        book = load_workbook(source, read_only=True, data_only=True)
        try:
            for title in (anchors_sheet, pool_sheet):
                table = book[title].values
                columns = {value: offset for offset, value in enumerate(next(table))}
                for number, row in enumerate(table, 2):
                    if normalized(row[columns["品类"]]) != normalized(category):
                        continue
                    code, brand, model = (str(row[columns[key]] or "").strip() for key in ("机型编码", "品牌", "标准机型"))
                    if not re.fullmatch(r"[A-Za-z0-9_-]+", code) or not brand or not model:
                        raise ValueError(f"Incomplete model identity at {title} row {number}")
                    record = rows[title].setdefault(code, {"brand": brand, "model": model, "rows": []})
                    if (normalized(brand), normalized(model)) != (normalized(record["brand"]), normalized(record["model"])):
                        raise ValueError(f"Conflicting workbook model identity: {code}")
                    record["rows"].append(number)
        finally:
            book.close()
    if not rows[anchors_sheet] or not rows[pool_sheet]:
        raise ValueError("The selected category must contain both home models and a candidate pool")
    return dict(rows)


def source_rows(cfg, kind, skus):
    spec = cfg["inputs"][kind]
    terms = [ident(spec["sku_field"]) + " IN (" + ",".join(map(literal, sorted(skus))) + ")"]
    if "category_filter" in spec:
        filt = spec["category_filter"]
        terms.append(ident(filt["field"]) + " IN (" + ",".join(map(literal, filt["values"])) + ")")
    query = ("BEGIN READ ONLY; SELECT row_to_json(source)::text FROM " + ident(spec["table"])
             + " source WHERE " + " AND ".join(terms) + "; COMMIT;")
    dsn = os.environ[cfg["connections"][spec["connection"]]["dsn_env"]]
    proc = subprocess.run(["psql", "-XqAt", "-v", "ON_ERROR_STOP=1"], input=query, text=True,
                          stdout=subprocess.PIPE, env={**os.environ, "PGDATABASE": dsn}, check=True, timeout=180)
    grouped = defaultdict(list)
    for line in proc.stdout.splitlines():
        row = json.loads(line)
        grouped[row[spec["sku_field"]]].append(row)
    return grouped


def latest_statement(record, statements, sp):
    slots = [i for spec in sp["slot_groups"] if spec["output_kind"] == "selling_point" for i in spec["slots"]]
    claim_columns = [sp["slot_columns"][k].format(slot=i) for i in slots for k in ("title", "description")]
    period = sp["period_filter"]["field"]
    ignored = {"", "-", "—", "无", "暂无", "nan", "null", "未提供"}
    claims = [r for r in statements if normalized(r[sp["model_field"]]) == normalized(record["model"])
              and normalized(r[sp["brand_field"]]) == normalized(record["brand"])
              and re.fullmatch(r"\d{4}-\d{2}", r[period] or "")
              and any(normalized(r[col]) not in ignored for col in claim_columns)]
    return max(claims, key=lambda r: (r[period], r[sp["row_id"]]), default=None)


def resolve(cohorts, cfg, attributes, statements, required_parameters, home_brands):
    sp, dim = (cfg["inputs"][k] for k in ("sku_selling_points", "sku_attributes"))
    period = sp["period_filter"]["field"]
    ignored = {"", "-", "—", "无", "暂无", "nan", "null", "未提供"}
    accepted, gaps = {}, {}
    for code, record in sorted(cohorts.items()):
        brand, model = normalized(record["brand"]), normalized(record["model"])
        attrs = [r for r in attributes[code] if normalized(r[dim["model_field"]]) == model
                 and brand in {normalized(r[col]) for col in dim["brand_columns"].values()}]
        row = latest_statement(record, statements[code], sp)
        problems = []
        if len(attrs) != 1 or len(attributes[code]) != 1:
            problems.append("属性缺失、型号品牌不符或属性源有重复行")
        elif any(normalized(attrs[0].get(name)) in ignored for name in required_parameters):
            problems.append("缺少可比规格")
        if row is None:
            problems.append("缺少有正文且身份一致的厂家卖点")
        if problems:
            gaps[code] = problems
        elif record.get("home") or brand not in home_brands:
            accepted[code] = {"row_id": row[sp["row_id"]], "period": row[period]}
    return accepted, gaps


def run_scope(options):
    base = Path(options["fact_config"]).resolve()
    cfg, _ = load_config(base)
    book = Path(options["workbook"])
    anchors_sheet, pool_sheet = options["home_sheet"], options["pool_sheet"]
    sheets = read_rosters(book, cfg["category"]["name"], anchors_sheet, pool_sheet)
    home, pool = sheets[anchors_sheet], sheets[pool_sheet]
    entries = dict(pool)
    for sku, record in home.items():
        if sku in pool and any(normalized(record[key]) != normalized(pool[sku][key]) for key in ("brand", "model")):
            raise ValueError(f"Home and pool disagree about model identity: {sku}")
        entries[sku] = {**record, "home": True}
    own = {normalized(record["brand"]) for record in home.values()}
    attrs = source_rows(cfg, "sku_attributes", entries)
    claims = source_rows(cfg, "sku_selling_points", entries)
    approved, gaps = resolve(entries, cfg, attrs, claims, options.get("required_parameters", []), own)
    anchors, candidates = sorted(home.keys() & approved.keys()), sorted(approved.keys() - home.keys())
    if not anchors or not candidates:
        raise ValueError("Workbook scope yielded no usable home or external candidate models")
    original = json.loads(base.read_text())
    original["extends"] = str(base.parent / original["extends"])
    original.update(batch_version=options["batch_version"], graph_model=str(base.parent / cfg["graph_model"]))
    original["sku_scope"] = dict(original.get("sku_scope", {}), manufacturer_rows=approved)
    original["category"]["price_labels"] = []
    original["publish"]["expected_target_name"] = options["target_name"]
    write_state(Path(options["output_fact_config"]), original)
    report = dict(workbook_sha256=digest(book), category=cfg["category"]["name"], source_rows=sheets, anchors=anchors,
                  candidates=candidates, gaps=gaps, periods=dict(Counter(row["period"] for row in approved.values())))
    write_state(Path(options["output_scope"]), report)
    return {"home_in_excel": len(home), "pool_in_excel": len(pool), "anchors": len(anchors),
            "candidates": len(candidates), "source_periods": report["periods"], "incomplete": len(gaps)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    print(json.dumps(run_scope(json.loads(parser.parse_args().config.read_bytes())), ensure_ascii=False))
