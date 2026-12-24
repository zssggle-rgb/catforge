"""Comparable product markets derived from audited weekly retail facts."""

import hashlib
import json
import math
from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from statistics import median


def require(ok, message):
    if not ok:
        raise ValueError(message)


def positive(value):
    if value in (None, "", "-"):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def read_market_facts(folder, scope, skus, cfg):
    manifest = json.loads((folder / "manifest.json").read_bytes())
    require(manifest["category"] == scope["category_code"] and manifest["batch_key"] == scope["snapshot"],
            "事实快照或品类不符")
    blob = (folder / "nodes.jsonl").read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    require(digest == manifest["output_sha256"]["nodes"], "事实文件摘要不符")
    attrs, prices, brands, ids = defaultdict(dict), {}, {}, {}
    quantities = {}
    for line in blob.splitlines():
        n = json.loads(line)
        data = n["data"]
        sku = data.get("model_code")
        if sku not in skus:
            continue
        if n["kind"] == "sku":
            require(sku not in brands, "重复型号事实")
            brands[sku] = (data.get("registered_brand") or {}).get("brand_name") or ""
        elif n["kind"] == "parameter" and data["field"] in [*cfg["spec_fields"], cfg["capacity_field"]]:
            key = data["field"]
            require(key not in attrs[sku], "本款规格重复")
            attrs[sku][key] = str(data["raw"]).strip() if data.get("raw") is not None else ""
        elif n["kind"] == "weekly_retail" and data["period_label"] == cfg["period"] and data["channel"] in cfg["channels"]:
            key = (sku, data["channel"])
            require(key not in ids, "同款同周同渠道有重复聚合")
            ids[key] = n["id"]
            amount, qty = positive(data["amount_cny"]), positive(data["quantity_units"])
            if amount and qty:
                prices[key] = amount / qty
                quantities[key] = qty
    require(set(brands) == set(skus), "事实型号与画像名单不符")
    return attrs, prices, brands, ids, digest, quantities


def load_facts(folder, scope, skus, cfg):
    return read_market_facts(folder, scope, skus, cfg)[:5]


def percentile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lo = int(position)
    return ordered[lo] + (ordered[math.ceil(position)] - ordered[lo]) * (position - lo)


def cutpoints(series, cfg):
    # Each sufficiently sampled channel contributes equally; each SKU occurs once per channel.
    rich = [v for v in series if len(v) >= cfg["quartile_min"]]
    if len(rich) == len(series) and rich:
        usable, fractions = rich, (.25, .5, .75)
    elif any(len(v) >= cfg["median_min"] for v in series):
        usable = [v for v in series if len(v) >= cfg["median_min"]]
        fractions = (.5,)
    else:
        return []
    center = median(median(v) for v in usable)
    step = max((base, step) for base, step in cfg["round_steps"] if base <= center)[1]
    result = []
    for q in fractions:
        raw = median(percentile(v, q) for v in usable)
        cut = int(Decimal(str(raw / step)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)) * step
        if all(min(v) < cut <= max(v) for v in usable):
            result.append(cut)
    return sorted(set(result))


def band_name(cuts, index):
    if not cuts:
        return "按实价比较"
    if index == 0:
        return f"低于{cuts[0]}"
    if index == len(cuts):
        return f"{cuts[-1]}及以上"
    return f"{cuts[index-1]}至低于{cuts[index]}"


def compatible(a, b, cuts, cfg, broad):
    # a and b are (channel price, rated capacity, registered brand).
    pa, ca, ba = a
    pb, cb, bb = b
    if not ba or not bb or ba == bb:
        return ""
    if broad and (not ca or not cb or max(ca, cb) / min(ca, cb) - 1 > cfg["capacity_gap"] + 1e-10):
        return ""
    gap = max(pa, pb) / min(pa, pb) - 1
    delta = abs(bisect_right(cuts, pa) - bisect_right(cuts, pb))
    if delta == 0 and gap <= cfg["price_gap"] + 1e-10:
        return "同带"
    if delta == 1 and gap <= cfg["boundary_gap"] + 1e-10:
        return "相邻带"
    return ""
