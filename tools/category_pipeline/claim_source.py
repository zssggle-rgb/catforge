"""Freeze the workbook cohort's original selling-point slots before taxonomy or graph writes."""
import argparse
import json
from pathlib import Path

from run import digest, fingerprint, write_state
from scope import latest_statement, load_config, normalized, read_rosters, resolve, source_rows


def from_intake(doc):
    """Keep the signed slot key, text offsets, and local identities. No inferred SKU links."""
    g = doc["groups"]
    facts = g["facts"]["value"]
    points = g["product"]["value"]["points"]
    directions = g["demand"]["value"]["directions"]
    rows = g["links"]["value"]["rows"]
    for key, item in sorted(facts["source_slots"].items()):
        if item["kind"] != "selling_point":
            continue
        ref = (doc["identity"]["sku"] + "/" + key)
        origin = facts["origins"][key]
        quotes = {str(i): quote for i, (_, _, _, quote) in enumerate(origin["anchors"], 1)}
        anchors = {key + "." + i for i in quotes}
        linked = {s: p for s, p in points.items() if anchors.intersection(p["basis"])}
        questions = {r: rows[r]["state"] for r, q in directions.items() if anchors.intersection(q["refs"])}
        yield ref, dict(identity=doc["identity"], slot=key, evidence=item, origin=origin, quotes=quotes,
                        points=linked, questions=questions, input_sha256=doc["source_sha256"])


def freeze(options, destination):
    cfg, _ = load_config(Path(options["fact_config"]))
    if "inventory" in options:
        inventory = json.loads(Path(options["inventory"]).read_bytes())
        scope = json.loads(Path(options["scope"]).read_bytes())
        accepted = set(scope["anchors"]) | set(scope["candidates"])
        if not accepted or accepted != inventory["products"].keys() or scope["category"] != cfg["category"]["name"]:
            raise ValueError("事实图和 Excel 合格名单不一致")
        table = cfg["inputs"]["sku_selling_points"]["table"].split(".")[-1]
        products = {}
        for sku, product in inventory["products"].items():
            slots = {}
            for row in product["statements"]:
                if row["kind"] != "selling_point":
                    continue
                key = f"E{row['slot']}"
                if key in slots:
                    raise ValueError(f"{sku}/{key} 重复原文栏目")
                slots[key] = dict(row,title=(row["title"] or "").strip(),description=(row["description"] or "").strip(),
                                  evidence_id=f"{table}:{row['row_id']}:{row['slot']}")
            products[sku] = dict(sku=sku,brand=product["brand"],model=product["model"],source_slots=slots)
        payload = dict(project_id=cfg["project_id"],category_code=cfg["category"]["code"],products=products,
                       workbook_sha256=scope["workbook_sha256"],fact_snapshot=inventory["snapshot"],gaps=scope["gaps"])
        write_state(destination,dict(payload,snapshot=fingerprint(payload)))
        return
    book = Path(options["workbook"])
    home_sheet, pool_sheet = options["home_sheet"], options["pool_sheet"]
    sheets = read_rosters(book, cfg["category"]["name"], home_sheet, pool_sheet)
    home, pool = sheets[home_sheet], sheets[pool_sheet]
    for sku in home.keys() & pool.keys():
        if any(normalized(home[sku][k]) != normalized(pool[sku][k]) for k in ("brand", "model")):
            raise ValueError("本品与机型池型号身份冲突 " + sku)
    brands = {normalized(r["brand"]) for r in home.values()}
    candidates = {k:v for k,v in pool.items() if normalized(v["brand"]) not in brands and k not in home}
    records = {**home, **candidates}
    statements = source_rows(cfg, "sku_selling_points", records)
    eligibility_gaps = {}
    if "required_parameters" in options:
        attributes = source_rows(cfg, "sku_attributes", records)
        cohorts = {k:dict(v,home=k in home) for k,v in records.items()}
        _, eligibility_gaps = resolve(cohorts,cfg,attributes,statements,options["required_parameters"],brands)
    sp = cfg["inputs"]["sku_selling_points"]
    products, gaps = {}, {}
    for sku, record in sorted(records.items()):
        if sku in eligibility_gaps:
            gaps[sku] = dict(record,cohort="本品" if sku in home else "外牌",reason="；".join(eligibility_gaps[sku]))
            continue
        row = latest_statement(record, statements[sku], sp)
        if row is None:
            gaps[sku] = dict(record, cohort="本品" if sku in home else "外牌", reason="缺少身份一致且有正文的厂家卖点")
            continue
        rid = row[sp["row_id"]]
        slots = {}
        for group in sp["slot_groups"]:
            if group["output_kind"] != "selling_point":
                continue
            for i in group["slots"]:
                values = {k:(row[col.format(slot=i)] or "").strip() for k,col in sp["slot_columns"].items()
                          if k in ("title","description")}
                if any(normalized(v) not in ("", "-", "—","无","暂无","nan","null","未提供") for v in values.values()):
                    slots[f"E{i}"] = dict(values, slot=i, role=group["role"], kind="selling_point",
                                          evidence_id=f"{sp['table'].split('.')[-1]}:{rid}:{i}")
        products[sku] = dict(sku=sku, model=record["model"], brand=record["brand"], rows=record["rows"],
                             cohort="本品" if sku in home else "外牌", period=row[sp["period_filter"]["field"]],
                             source_slots=slots)
    if not products:
        raise ValueError("本批没有可追溯的厂家卖点")
    payload = dict(project_id=cfg["project_id"], category_code=cfg["category"]["code"],
                   workbook_sha256=digest(book), products=products, gaps=gaps,
                   home_count=len(home), pool_count=len(pool), external_count=len(candidates))
    write_state(destination, dict(payload, snapshot=fingerprint(payload)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    freeze(json.loads(args.config.read_bytes()), args.output)
