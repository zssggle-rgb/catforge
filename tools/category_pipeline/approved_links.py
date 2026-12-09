"""Replay reviewed evidence only for the exact original slots selected for this graph."""
import csv
import json
from collections import defaultdict
from pathlib import Path

from run import digest


def workbook_brand_pairs(scope, products):
    pairs = {}
    eligible = set(scope["anchors"]) | set(scope["candidates"])
    for rows in scope["source_rows"].values():
        for sku, entry in rows.items():
            if sku not in eligible:
                continue
            product = products[sku]
            if (entry["model"] == product["model"] and entry["brand"] == product.get("sub_brand")
                    and entry["brand"] != product["brand"]):
                pairs[sku] = (entry["brand"], product["brand"])
    return pairs


def reviewed_assignments(seed, seed_path, originals, brand_pairs=None):
    folder = seed_path.parent / "claim-catalogue-review"
    receipt = folder / "核对.json"
    if digest(receipt) != seed["review_sha256"]:
        raise ValueError("确认记录与卖点目录不一致")
    audit = json.loads(receipt.read_bytes())
    if any(audit[k] != seed[k] for k in ("project_id", "category_code", "snapshot")):
        raise ValueError("确认的品类或原文批次与卖点目录不一致")

    def read_review(name):
        path = folder / name
        if digest(path) != audit["files"][name]:
            raise ValueError("已确认的卖点原文或关联发生变化")
        with path.open(encoding="utf-8-sig",newline="") as stream:
            return list(csv.DictReader(stream))

    key = lambda row:(row["SKU"],row["原表证据"])
    fields = ("条目","型号","原文标题","原文说明")
    slots = {key(r):r for r in read_review("逐栏核对.csv")}
    eligible = {key(r) for r in originals}
    for row in originals:
        approved = slots.get(key(row))
        if approved is None or any(approved[f] != row[f] for f in fields):
            raise ValueError("入图卖点原文发生变化，请重新核对 " + row["SKU"] + "/" + row["条目"])
        if (approved["品牌"] != row["品牌"] and
                (brand_pairs or {}).get(row["SKU"]) != (approved["品牌"],row["品牌"])):
            raise ValueError("入图卖点品牌与本款原文不符 " + row["SKU"])
    selected, edits = defaultdict(set), []
    for row in read_review("原文关联.csv"):
        if key(row) not in eligible:
            continue
        uid = row["SKU"] + "/" + row["原文编号"]
        code = row["编码"]
        selected[code].add(uid)
        edits.append(dict(row=uid,code=code,field=row["字段"],quote=row["证据原句"],reason=row["判据"],action="add"))
    return selected, edits
