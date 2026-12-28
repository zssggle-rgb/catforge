"""Fixed specification and price cells. Separate comparison cohorts from weekly turnover."""
from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import re
from typing import NamedTuple

from intake_check import require
from market_policy import limits, target
from run import fingerprint


class Observation(NamedTuple):
    sku: str
    week: str
    channel: str
    units: Decimal | None
    amount: Decimal | None


def _number(raw):
    text = "" if raw is None else str(raw).strip()
    if text.casefold() in ("", "-", "null", "未知"):
        return None
    try:
        n = Decimal(text)
    except InvalidOperation as err:
        raise ValueError("量价数值无效") from err
    require(n.is_finite(), "量价数值非有限")
    return n


def _week(label):
    require(isinstance(label, str) and re.fullmatch(r"\d{2}W\d{2}", label), "业务周格式无效")
    return date.fromisocalendar(2000 + int(label[:2]), int(label[3:]), 1)


def calendar(cfg, rows):
    """A gap in reporting must not pull an older week into the current window."""
    weeks = {row["period_label"] for row in rows}
    channels = {str(row["channel"]) for row in rows}
    history = sorted(cfg.get("periods", weeks))
    allowed = sorted(map(str, cfg.get("channels", channels)))
    require(len(set(history)) == len(history) and weeks <= set(history)
            and len(set(allowed)) == len(allowed) and channels <= set(allowed), "周次或渠道重复、越界")
    recent = cfg.get("recent_weeks", 4)
    require(type(recent) is int and recent > 0, "近期窗口无效")
    start = _week(history[-1]) - timedelta(weeks=recent - 1) if history else None
    periods = dict(history=history, recent=[w for w in history if _week(w) >= start], channels=allowed)
    if history and history[0][:2] != history[-1][:2]:
        periods["ytd"] = [w for w in history if w[:2] == history[-1][:2]]
    return periods


def _cuts(raw):
    cuts = [_number(v) for v in raw]
    require(all(v is not None and v > 0 for v in cuts) and cuts == sorted(set(cuts)), "档位界值须为递增正数")
    return cuts


def specification(params, cfg, sku=None):
    parts = []
    for field in cfg["spec_fields"]:
        raw = params.get(field)
        text = "" if raw is None else str(raw).strip()
        alias = cfg.get("spec_aliases", {}).get(field, {}).get(text, text)
        if not alias or str(alias).strip().casefold() in ("", "-", "null", "未知"):
            parts = []
            break
        parts.append(str(alias).strip())
    if "base_markets" in cfg:
        name = target(sku, params, cfg, cfg.get("overrides", []))
        parts = [name] if name else []
    capacity = None
    if cfg.get("capacity_field"):
        raw = str(params.get(cfg["capacity_field"]) or "").strip()
        unit = cfg.get("capacity_unit")
        if unit and raw.casefold().endswith(unit.casefold()):
            raw = raw[:-len(unit)].strip()
        if re.fullmatch(r"\d+(?:\.\d+)?", raw) and Decimal(raw) > 0:
            capacity = Decimal(raw)
    return parts, capacity


def _bounds(cuts, band):
    if band is None:
        return None
    return [str(cuts[band - 1]) if band else None, str(cuts[band]) if band < len(cuts) else None]


def cell(scope, cfg, parts, capacity_band, price_band):
    """Identity is independent of sales, run, brand, sample order and unrelated cells."""
    capacity = _bounds(cfg.get("capacity_cuts", []), capacity_band)
    cuts = cfg["price_cuts"]
    price = _bounds(cuts[parts[0]] if isinstance(cuts, dict) else cuts, price_band)
    fields = [scope["project_id"], scope["category_code"], cfg["spec_fields"], parts,
              cfg.get("capacity_field"), capacity, price]
    code = "MS-" + fingerprint(fields)[:20]
    spec = " · ".join(parts)
    labels = [spec]
    for bounds, unit in ((capacity, cfg.get("capacity_unit", "")), (price, "元")):
        if bounds is price and isinstance(cuts, dict) and not cuts[spec]:
            labels.append("按实价比较")
        elif bounds:
            labels.append(f"[{bounds[0] or '0'}, {bounds[1] or '∞'}){unit}")
    return code, dict(name=" · ".join(labels), spec=spec, capacity_band=capacity_band,
                      price_band=price_band, capacity_bounds=capacity, price_bounds=price)


def _adjustment(r):
    return (r.units is not None and r.units < 0) or (r.amount is not None and r.amount < 0)


def _summary(rows):
    qty = [r.units for r in rows if r.units is not None]
    amt = [r.amount for r in rows if r.amount is not None]
    paid = [r for r in rows if r.units and r.units > 0 and r.amount and r.amount > 0]
    units = sum(r.units for r in paid)
    amount = sum(r.amount for r in paid)
    return dict(rows=len(rows), units=int(sum(qty)) if qty else None, amount=str(sum(amt)) if amt else None,
                reported_units=len(qty), reported_amount=len(amt), priced_rows=len(paid),
                priced_units=int(units) if paid else None, priced_amount=str(amount) if paid else None,
                price=str(amount / units) if units else None)


def _reason(r):
    if _adjustment(r):
        return "adjustment"
    if r.units is None or r.amount is None:
        return "incomplete"
    if not r.units and not r.amount:
        return "zero"
    if not r.units or not r.amount:
        return "unpaired_zero"
    return None


def generate(data, ask, workers):
    """No model calls. Weekly SKU/channel rows are the sole unit of turnover allocation."""
    cfg, roster, scope = data["config"]["market"], data["roster"], data["scope"]
    periods = calendar(cfg, data["weekly"])
    recent = set(periods["recent"])
    annual = set(periods.get("ytd", []))
    cuts = cfg["price_cuts"]
    if isinstance(cuts, dict):
        require(set(cuts) == {row["name"] for row in cfg["base_markets"]}, "基础市场与价带不符")
        for name in cuts:
            limits(cuts, name)
    else:
        _cuts(cuts)
    sizes = _cuts(cfg.get("capacity_cuts", []))
    require(cfg["spec_fields"] and len(set(cfg["spec_fields"])) == len(cfg["spec_fields"])
            and (not sizes or cfg.get("capacity_field")), "规格维度无效")
    semantic = set(data["skus"])
    require(len(semantic) == len(data["skus"]) and semantic <= roster.keys(), "语义名单重复或越界")
    grouped, seen = defaultdict(list), set()
    for row in data["weekly"]:
        sku, week, channel = row["model_code"], row["period_label"], str(row["channel"])
        key = sku, week, channel
        require(sku in roster and key not in seen and row["channel"] is not None and channel.strip(),
                "周成交机型、渠道越界或重复")
        seen.add(key)
        qty = _number(row["quantity_units"])
        require(qty is None or qty == qty.to_integral_value(), "销量须为整数")
        grouped[sku].append(Observation(sku, week, channel, qty, _number(row["amount_cny"])))

    members, segments, weekly = {}, {}, defaultdict(list)
    transactions, ledger = defaultdict(list), defaultdict(list)
    for sku, info in sorted(roster.items()):
        require(info["model_code"] == sku, "名单标识不符")
        parts, capacity = specification(data["params"].get(sku, {}), cfg, sku)
        prices = None if not parts and isinstance(cuts, dict) else limits(cuts, next(iter(parts), None))
        scale = bisect_right(sizes, capacity) if sizes and capacity is not None else None
        gap = "missing_spec" if not parts else "missing_capacity" if sizes and scale is None else None

        def place(price):
            band = bisect_right(prices, Decimal(price)) if price is not None and prices is not None else None
            if gap or band is None:
                return None, band
            code, definition = cell(scope, cfg, parts, scale, band)
            segments.setdefault(code, dict(definition, skus=[], history_skus=[]))
            return code, band

        rows = sorted(grouped[sku])
        available = [r for r in rows if not _adjustment(r)]
        current = _summary([r for r in available if r.week in recent])
        history = _summary(available)
        segment, band = place(current["price"])
        past, past_band = place(history["price"])
        if segment:
            segments[segment]["skus"].append(sku)
        if past:
            segments[past]["history_skus"].append(sku)
        members[sku] = dict(semantic=sku in semantic, spec=" · ".join(parts) or None,
                            capacity=float(capacity) if capacity is not None else None, capacity_band=scale,
                            segment=segment, price=current["price"], price_band=band, recent=current,
                            history_segment=past, history_price_band=past_band, history=history,
                            reason=gap or ("no_recent_price" if not segment else None),
                            adjustments=_summary([r for r in rows if _adjustment(r)]))
        if annual:
            members[sku]["ytd"] = _summary([r for r in available if r.week in annual])
        for r in rows:
            reason = _reason(r) or gap
            code = None if reason else place(r.amount / r.units)[0]
            weekly[r.week, r.channel, code or "", reason or ""].append(r)
            if code:
                transactions[code].append(r)
            bucket = "allocated" if code else "adjustments" if _adjustment(r) else "unallocated"
            for window in ("history", "recent", "ytd"):
                if window != "history" and r.week not in (recent if window == "recent" else annual):
                    continue
                ledger[window, "reported"].append(r)
                ledger[window, bucket].append(r)

    details = [dict(period_label=week, channel=channel, segment=code or None, reason=reason or None,
                    skus=[r.sku for r in rows], **_summary(rows))
               for (week, channel, code, reason), rows in sorted(weekly.items())]
    for code, node in segments.items():
        rows = transactions[code]
        node.update(recent=_summary([r for r in rows if r.week in recent]), history=_summary(rows))
        if annual:
            node["ytd"] = _summary([r for r in rows if r.week in annual])
    totals = {w: {b: _summary(ledger[w, b]) for b in ("reported", "allocated", "unallocated", "adjustments")}
              for w in ("recent", "history", "ytd") if w in periods}
    return dict(schema="category-segments-v1", scope=scope, rules_sha256=fingerprint(cfg), periods=periods,
                full_market=False, review_status="candidate", confidence="仅统计名单中已上报的机型、周和渠道。",
                members=members, segments=segments, weekly=details, totals=totals)
