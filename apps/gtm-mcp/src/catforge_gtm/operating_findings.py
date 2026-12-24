"""Observable BA-05 / CR-07 facts, scoped to one immutable release. No narrative parsing."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from itertools import combinations, pairwise
from typing import Literal

from .business_performance import BusinessPerformance, ChannelTrend
from .catalog import Record, Text
from .competitor_dynamics import _quotes
from .diagnosis_context import BrandChange, MarketChange, brand_change, market_change
from .market_size import share
from .product_diagnosis import comparison_context
from .retail import monday


def delta(a, b):
    return None if None in (a, b) else b - a


def direction(change):
    if change is None:
        return "待核"
    return "增加" if change > 0 else "减少" if change < 0 else "持平"


def progression(values):
    if len(values) < 2 or None in values:
        return "缺周"
    signs = [direction(b-a) for a, b in pairwise(values)]
    if len(set(signs)) == 1:
        return "连续" + signs[0]
    if signs == ["增加", "增加", "减少"] or signs == ["增加", "减少", "减少"]:
        return "先增后降"
    if signs == ["减少", "减少", "增加"] or signs == ["减少", "增加", "增加"]:
        return "先降后增"
    return "波动"


def observation(values):
    if values[-1] is None:
        return "末周缺报"
    if values[-1] == 0:
        if values[-2] == 0:
            return "连续零成交"
        return "由正转零" if values[-2] else "末周零成交"
    if values[-2] == 0:
        return "由零起量"
    if all(v is None for v in values[:-1]):
        return "窗口首次见成交"
    return "末周有成交"


def movement(change):
    return "、".join((
        "销量" + direction(delta(change.previous.units, change.current.units)),
        "均价" + direction(change.average_change_cny),
        "销额" + direction(delta(change.previous.revenue, change.current.revenue)),
    ))


class Channel(Record):
    # S01–S11, B03–B05. Raw precision retained until display.
    name: Text
    trend: ChannelTrend
    unit_delta: Decimal | None
    revenue_delta: Decimal | None
    recent_units: tuple[Decimal | None, ...]
    movement: Text
    volume_and_share: Text
    trajectory: Text
    status: Text
    peak_week: Text | None
    peak_weight: Decimal | None
    excluding_peak_delta: Decimal | None
    long_short: Text
    market_name: str | None
    market: MarketChange | None
    market_growth: Decimal | None
    brand: BrandChange | None
    price_position: Text
    significance: Literal["核查", "跟踪", "机会", "常规", "补证"]
    timing: Text


def classify(market):
    if not market or market.signal == "unknown":
        return "补证", "先补可比口径"
    u, r = market.units, market.revenue
    if (u.delta_pp < 0 and r.delta_pp < 0 and u.recovery == r.recovery == "below"):
        return "核查", "本轮经营复盘"
    if min(u.delta_pp, r.delta_pp) < 0 or "below" in (u.recovery, r.recovery):
        return "跟踪", "下一完整周"
    if max(u.delta_pp, r.delta_pp) > 0:
        return "机会", "例行复盘"
    return "常规", "例行复盘"


def channels(snapshot, p: BusinessPerformance, selected=None):
    position, study, brands = comparison_context(snapshot, p, selected)
    result = []
    for name, t in p.channel_trends.items():
        m = market_change(study, position, name, t) if position else None
        b = brand_change(study, position, brands[name]) if name in brands else None
        significance, timing = classify(m)
        points = p.retail.channels.get(name, ())
        days = {monday(r.week): r.units for r in points}
        end = monday(t.recent.current.last_week)
        values = tuple(days.get(end - timedelta(weeks=i)) for i in reversed(range(8)))
        now = values[4:]
        cur, prev = t.recent.current, t.recent.previous
        peak = now.index(max(now)) if cur.units and None not in now else None
        net = delta(prev.units, cur.units)
        prices = [r.average_cny for r in points if r.average_cny is not None]
        last = t.latest.current.average_cny
        price_position = "待核"
        if last is not None and len(prices) >= 2:
            price_position = ("持平" if min(prices) == max(prices) else "最低" if last == min(prices)
                              else "最高" if last == max(prices) else "区间内")
        long = delta(t.long_term.previous.units, t.long_term.current.units)
        growth = None
        if m:
            place = next(x for x in position.places if x.field is None and x.size.channel == name)
            g = place.size.growth
            growth = share(g.current_units - g.previous_units, g.previous_units)
        result.append(Channel(
            name=name, trend=t, unit_delta=net, revenue_delta=delta(prev.revenue, cur.revenue),
            recent_units=now, trajectory=progression(now), status=observation(values),
            movement=movement(t.recent),
            volume_and_share=f"销量{direction(net)}，销量份额{direction(m.units.delta_pp if m else None)}",
            peak_week=(end - timedelta(weeks=3-peak)).strftime("%gW%V") if peak is not None else None,
            peak_weight=share(now[peak], cur.units) if peak is not None else None,
            excluding_peak_delta=(net-now[peak]+values[peak] if peak is not None and net is not None
                                  and values[peak] is not None else None),
            long_short=f"十三周{direction(long)}，四周{direction(net)}",
            price_position=price_position, market_name=position.product.market if position else None,
            market=m, market_growth=growth, brand=b, significance=significance, timing=timing))
    return tuple(result)


class PriceContrast(Record):
    previous: Decimal
    current: Decimal
    own_change: Decimal
    other_change: Decimal
    reversed: bool
    main: Literal["own", "other", "equal"]


def contrast(a, b):
    if None in (a.average_change_cny, b.average_change_cny):
        return None
    old = a.previous.average_cny - b.previous.average_cny
    new = a.current.average_cny - b.current.average_cny
    x, y = a.average_change_cny, b.average_change_cny
    return PriceContrast(previous=old, current=new, own_change=x, other_change=y,
                         reversed=old*new < 0,
                         main="own" if abs(x) > abs(y) else "other" if abs(y) > abs(x) else "equal")


class Overview(Record):
    # B01 / B02 / B06. No cross-channel transaction totals.
    maxima: dict[Text, tuple[Text, ...]]
    directions: dict[Text, tuple[Text, ...]]
    prices: tuple[tuple[Text, Text, PriceContrast], ...]


def overview(rows):
    measures = {
        "units": lambda t: t.current.units, "revenue": lambda t: t.current.revenue,
        "units_change": lambda t: delta(t.previous.units, t.current.units),
        "revenue_change": lambda t: delta(t.previous.revenue, t.current.revenue),
        "units_growth": lambda t: t.units_growth_pct, "revenue_growth": lambda t: t.revenue_growth_pct,
        "price_change": lambda t: t.average_change_cny,
    }
    maxima, directions = {}, {}
    for field, get in measures.items():
        observed = {c.name: value for c in rows if (value := get(c.trend.recent)) is not None}
        if observed:
            top = max(map(abs, observed.values()))
            maxima[field] = tuple(k for k, v in observed.items() if abs(v) == top)
        if field.endswith("_change"):
            directions[field] = tuple(k + direction(v) for k, v in observed.items())
    return Overview(maxima=maxima, directions=directions, prices=tuple(
        (a.name, b.name, diff) for a, b in combinations(rows, 2)
        if (diff := contrast(a.trend.recent, b.trend.recent))))


class QuoteStudy(Record):
    # S12–14 / B07–08. No channel mapping or live price policy in this release.
    change_count: int
    last_change: Text | None
    hit_days: int
    low_runs: int
    later_higher: bool | None
    missing_days: int
    shops: int
    low_shops: int
    median: Decimal | None
    evidence: tuple[Text, ...]
    alignment: Literal["渠道映射或同条件成交证据不足"] = "渠道映射或同条件成交证据不足"


def condition(o):
    return (o.platform, o.day, o.hour or o.collected_at.time(), o.goods_promotion,
            o.shop_discounts, o.plat_discounts, o.is_in_stock, o.link_on_off)


def quote_study(p):
    listing = next((g for g in p.offers if g.low_runs), None)
    if not listing:
        return None
    obs = [o for o in listing.observations if o.day not in listing.conflicting_days]
    low = min((o for o in obs if o.low_hand_price_cny == listing.low_cny), key=lambda o: o.collected_at)
    later = [o for o in obs if o.day > low.day and condition(o)[2:] == condition(low)[2:]]
    stores = defaultdict(list)
    for group in p.offers:
        if not group.shop or group.feed != listing.feed:
            continue
        for row in group.observations:
            if row.day not in group.conflicting_days and condition(row) == condition(low):
                stores[group.shop].append(row)
    minima = sorted(min(o.low_hand_price_cny for o in rows) for rows in stores.values())
    half = len(minima)//2
    changes = tuple(c for c in _quotes(p) if condition(c.previous)[2:] == condition(c.current)[2:])
    last = None
    if changes:
        a, b = changes[-1].previous, changes[-1].current
        last = (f"{b.platform}·{b.shop} 链接{b.goods_id or b.platform_sku}，"
                f"{a.day} {a.low_hand_price_cny} 元到 {b.day} {b.low_hand_price_cny} 元")
    return QuoteStudy(change_count=len(changes), last_change=last,
                      hit_days=sum(r.observed_days for r in listing.low_runs), low_runs=len(listing.low_runs),
                      later_higher=any(o.low_hand_price_cny > listing.low_cny for o in later) if later else None,
                      missing_days=listing.unobserved_days_in_span, shops=len(minima),
                      low_shops=minima.count(listing.low_cny),
                      median=(minima[half]+minima[-half-1])/2 if minima else None,
                      evidence=tuple(dict.fromkeys([o.evidence_id for o in obs] +
                          [o.evidence_id for rows in stores.values() for o in rows] +
                          [o.evidence_id for c in changes for o in (c.previous, c.current)])))
