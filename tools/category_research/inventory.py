"""Summarize an approved fact release for a research worker, without database access."""
import argparse
import hashlib
import json
from bisect import bisect_right
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

from research import dump, read, require


def product_inputs(nodes):
    params = defaultdict(dict)
    values = defaultdict(Counter)
    for node in nodes["parameter"]:
        code, field, raw = node["model_code"], node["field"], node["raw"]
        params[code][field] = raw
        values[field][raw] += 1
    products = {}
    brands = Counter()
    for sku in nodes["sku"]:
        code = sku["model_code"]
        brand = (sku.get("registered_brand") or {}).get("brand_name") or "未知"
        brands[brand] += 1
        sub_brand = (sku.get("registered_brand") or {}).get("sub_brand_name")
        products[code] = dict(model=sku["model_name"], brand=brand, sub_brand=sub_brand,
                              parameters=params[code], statements=[])
    for kind in ("positioning", "audience_text", "selling_point"):
        for item in nodes[kind]:
            products[item["model_code"]]["statements"].append(
                dict(kind=kind, **{k: item.get(k) for k in ("row_id", "slot", "title", "description", "role")}))
    for product in products.values():
        product["statements"].sort(key=lambda x: x["slot"])
    return products, values, brands


def summarize(folder, config):
    manifest = read(folder / "manifest.json")
    require(manifest["category"] == config["category"], "事实包与字段配置品类不一致")
    nodes = defaultdict(list)
    hasher = hashlib.sha256()
    with (folder / "nodes.jsonl").open("rb") as stream:
        for line in stream:
            hasher.update(line)
            node = json.loads(line)
            nodes[node["kind"]].append(node["data"])
    require(hasher.hexdigest() == manifest["output_sha256"]["nodes"], "节点摘要不符")
    products, values, brands = product_inputs(nodes)
    # Keep separate periods, channels and explicitly configured analytical breakdowns.
    groups = defaultdict(list)
    band_specs = config.get("price_bands", [])
    bands = {}
    for spec in band_specs:
        edges = [Decimal(str(v)) for v in spec["edges"]]
        require(edges and all(v.is_finite() and v > 0 for v in edges) and
                edges == sorted(set(edges)) and spec["id"] not in bands, "价格档边界或编号错误")
        bands[spec["id"]] = (edges, defaultdict(list))
    excluded = Counter()
    for row in nodes["weekly_retail"]:
        if row["quantity_units"] is None or row["amount_cny"] is None:
            excluded["缺数量或金额"] += 1
            continue
        code = row["model_code"]
        qty, amount = Decimal(row["quantity_units"]), Decimal(row["amount_cny"])
        if qty <= 0 or amount < 0:
            excluded["非正销量或负销额"] += 1
            continue
        product = products[code]
        axes = {"全部": "全部", "渠道": row["channel"], "品牌": product["brand"]}
        axes.update({field: product["parameters"].get(field, "未知") for field in config["breakdowns"]})
        for axis, value in axes.items():
            groups[(row["period_label"], axis, value)].append((amount / qty, qty, amount, code))
        for spec in band_specs:
            if all(product["parameters"].get(k) == v for k, v in spec["filters"].items()):
                edges, periods = bands[spec["id"]]
                periods[row["period_label"]].append((bisect_right(edges, amount / qty), amount, code))
    stats = []
    for (period, axis, value), rows in sorted(groups.items()):
        qty = sum(r[1] for r in rows)
        amount = sum(r[2] for r in rows)
        quantiles = []
        cumulative = 0
        for price, units, _, _ in sorted(rows):
            cumulative += units
            while len(quantiles) < 3 and cumulative * 4 >= qty * (len(quantiles) + 1):
                quantiles.append(str(round(price, 2)))
        stats.append(dict(period=period, axis=axis, value=value, models=len({r[3] for r in rows}),
                          rows=len(rows), units=str(qty), amount=str(amount), mean=str(round(amount/qty, 2)),
                          unit_weighted_quartiles=quantiles))
    price_bands = []
    for spec in band_specs:
        edges, periods = bands[spec["id"]]
        for period, entries in sorted(periods.items()):
            amounts = [Decimal(0)] * (len(edges) + 1)
            for band, amount, _ in entries:
                amounts[band] += amount
            total = sum(amounts)
            price_bands.append(dict(**spec, period=period, sku_count=len({c for _, _, c in entries}),
                                    total_cny=str(total), amounts_cny=list(map(str, amounts)),
                                    shares_pct=[str(round(100 * a / total, 2)) if total else None for a in amounts]))
    return dict(snapshot=manifest["batch_key"], brand_roster=dict(brands), products=products, price_bands=price_bands,
                field_counts={k: dict(v) for k, v in values.items()}, weekly=stats, excluded=dict(excluded),
                prices=manifest.get("price_match_counts", {}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("config", type=Path)
    args = parser.parse_args()
    print(dump(summarize(args.folder, read(args.config)["inventory"])), end="")
