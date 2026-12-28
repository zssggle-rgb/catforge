"""Reconcile market cells against unique source keys, not a regenerated graph."""
from collections import Counter, defaultdict
from decimal import Decimal

from intake_check import require
from run import fingerprint
from segment_market import calendar, cell, specification


def _value(raw):
    if raw is None or str(raw).strip().casefold() in ("", "-", "未知", "null"):
        return None
    number = Decimal(str(raw).strip())
    require(number.is_finite(), "不可用的成交数值")
    return number


def _check(summary, rows):
    """Independent accounting by raw columns. Averages must not use partially observed pairs."""
    units = [q for q, _ in rows if q is not None]
    amounts = [a for _, a in rows if a is not None]
    valid = [(q, a) for q, a in rows if (q or 0) > 0 and (a or 0) > 0]
    qty = sum(q for q, _ in valid)
    amount = sum(a for _, a in valid)
    price = amount / qty if qty else None
    require(summary["rows"] == len(rows) and summary["reported_units"] == len(units)
            and summary["reported_amount"] == len(amounts)
            and summary["units"] == (sum(units) if units else None)
            and _value(summary["amount"]) == (sum(amounts) if amounts else None), "量额或缺失口径不符")
    require(summary["priced_rows"] == len(valid) and summary["priced_units"] == (qty if qty else None)
            and _value(summary["priced_amount"]) == (amount if qty else None)
            and _value(summary["price"]) == price, "配对成交或加权均价不符")
    return price


def _status(q, a):
    if min(q or 0, a or 0) < 0:
        return "adjustment"
    if None in (q, a):
        return "incomplete"
    if q * a == 0:
        return "zero" if q == a else "unpaired_zero"
    return None


def verify(result, data):
    cfg, scope, roster = data["config"]["market"], data["scope"], data["roster"]
    require(result["schema"] == "category-segments-v1" and result["scope"] == scope
            and result["rules_sha256"] == fingerprint(cfg) and result["full_market"] is False
            and result["review_status"] == "candidate" and result["confidence"]
            and result["periods"] == calendar(cfg, data["weekly"]), "市场版本、范围或期间不符")
    members, segments = result["members"], result["segments"]
    semantic = set(data["skus"])
    require(members.keys() == roster.keys() and len(semantic) == len(data["skus"]) and semantic <= roster.keys(),
            "市场名单不符")
    recent = set(result["periods"]["recent"])
    windows = {k: set(v) for k, v in result["periods"].items() if k in ("history", "recent", "ytd")}
    if "ytd" in windows:
        require(windows["ytd"] == {w for w in windows["history"] if w[:2] == max(windows["history"])[:2]},
                "年度窗口越界")
    cuts = cfg["price_cuts"]
    scales = cuts if isinstance(cuts, dict) else {None: cuts}
    if isinstance(cuts, dict):
        require(set(scales) == {row["name"] for row in cfg["base_markets"]}, "价格规则不完整")
    prices = {key: [Decimal(str(c)) for c in values] for key, values in scales.items()}
    sizes = [Decimal(str(c)) for c in cfg.get("capacity_cuts", [])]
    require(all(all(c.is_finite() and c > 0 for c in ls) and ls == sorted(set(ls))
                for ls in [sizes, *prices.values()]), "界值异常")
    raw, by_sku = {}, defaultdict(list)
    for row in data["weekly"]:
        key = row["model_code"], row["period_label"], str(row["channel"])
        require(key[0] in roster and key not in raw and row["channel"] is not None and key[2].strip(),
                "原始周交易越界或重复")
        q, a = _value(row["quantity_units"]), _value(row["amount_cny"])
        require(q is None or q == int(q), "销量非整数")
        raw[key] = q, a
        by_sku[key[0]].append(key)

    definitions, cohorts, locations = {}, defaultdict(list), {}

    def locate(sku, price):
        parts, size, gap = locations[sku]
        if not parts and isinstance(cuts, dict):
            return None, None
        limits = prices[parts[0] if isinstance(cuts, dict) else None]
        band = sum(cut <= price for cut in limits) if price is not None else None
        if gap or band is None:
            return None, band
        code, description = cell(scope, cfg, parts, size, band)
        definitions[code] = description
        return code, band

    counts = Counter(skus=len(roster), semantic=len(semantic), rows=len(raw), segments=len(segments))
    for sku, info in sorted(roster.items()):
        item = members[sku]
        parts, capacity = specification(data["params"].get(sku, {}), cfg, sku)
        size = sum(c <= capacity for c in sizes) if sizes and capacity is not None else None
        gap = "missing_spec" if not parts else "missing_capacity" if sizes and size is None else None
        locations[sku] = parts, size, gap
        require(info["model_code"] == sku and item["semantic"] is (sku in semantic)
                and item["spec"] == (" · ".join(parts) or None) and item["capacity_band"] == size
                and item["capacity"] == (float(capacity) if capacity is not None else None), "规格或语义名单错位")
        adjustments = [key for key in by_sku[sku] if _status(*raw[key]) == "adjustment"]
        _check(item["adjustments"], [raw[k] for k in adjustments])
        normal = set(by_sku[sku]) - set(adjustments)
        if "ytd" in windows:
            _check(item["ytd"], [raw[k] for k in normal if k[1] in windows["ytd"]])
        for window, prefix in (("recent", ""), ("history", "history_")):
            price = _check(item[window], [raw[k] for k in normal if prefix or k[1] in recent])
            code, band = locate(sku, price)
            require(item[prefix + "segment"] == code and item[prefix + "price_band"] == band, "比较名单分档错误")
            if code:
                cohorts[code, prefix + "skus"].append(sku)
            if not prefix:
                require(item["price"] == item["recent"]["price"]
                        and item["reason"] == (gap or ("no_recent_price" if not code else None)), "近期口径不符")
                counts["unassigned"] += int(code is None)
                counts["no_recent_price"] += int(price is None)

    # Invert the weekly membership once. A SKU must occur exactly once per week and channel.
    covered, groups, buckets, trades = set(), set(), defaultdict(list), defaultdict(list)
    for item in result["weekly"]:
        group = (item["period_label"], item["channel"], item["segment"], item["reason"])
        require(group not in groups and item["skus"] and sorted(set(item["skus"])) == item["skus"],
                "明细分组重复或成员异常")
        groups.add(group)
        rows = []
        for sku in item["skus"]:
            key = sku, group[0], group[1]
            require(key in raw and key not in covered, "周成交越界或重复分摊")
            covered.add(key)
            q, a = raw[key]
            reason = _status(q, a) or locations[sku][2]
            expected = None if reason else locate(sku, a / q)[0]
            require((item["segment"], item["reason"]) == (expected, reason), "成交档位或未归原因错误")
            rows.append(raw[key])
            bucket = "adjustments" if reason == "adjustment" else "unallocated" if reason else "allocated"
            counts[bucket] += 1
            for window in windows:
                if key[1] not in windows[window]:
                    continue
                buckets[window, bucket].append(raw[key])
                if expected:
                    trades[window, expected].append(raw[key])
        _check(item, rows)
    require(covered == raw.keys() and definitions.keys() == segments.keys(), "周成交或市场条目有遗漏增补")
    for code, expected in definitions.items():
        segment = segments[code]
        require(all(segment[k] == v for k, v in expected.items())
                and all(segment[k] == cohorts[code, k] for k in ("skus", "history_skus")), "市场定义或反向名单不符")
        for window in windows:
            _check(segment[window], trades[window, code])
    for window in windows:
        totals = result["totals"][window]
        _check(totals["reported"], [v for k, v in raw.items() if k[1] in windows[window]])
        for bucket in ("allocated", "unallocated", "adjustments"):
            _check(totals[bucket], buckets[window, bucket])
    return dict(counts)
