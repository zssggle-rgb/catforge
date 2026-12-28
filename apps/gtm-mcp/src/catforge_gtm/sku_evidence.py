"""Read only authorised, non-disputed product parameters and adjacent offers."""
from collections import defaultdict
from decimal import Decimal
import re

from .business_watch import WATCH_BAND
from .catalog import Record, Text, canonical_hash, known
from .evidence_scope import available, scope_for
from .retail import mean


class Specification(Record):
    field: Text
    label: Text
    unit: str
    boundary: str
    value: Text
    source: Text

    def display(self):
        return self.value + (self.unit if self.unit and not self.value.endswith(self.unit) else "")


class Contrast(Record):
    sku: Text
    own: Specification
    peer: Specification
    difference: Decimal | None


class Alternative(Record):
    sku: Text
    name: Text
    previous: Decimal
    current: Decimal
    price: Decimal
    weekly: tuple[Decimal, ...]
    weekly_prices: tuple[Decimal | None, ...] = ()
    passages: tuple[tuple[Text, Text], ...] = ()
    shared_topics: tuple[Text, ...]
    reasons: tuple[Text, ...]
    evidence: Text


class Offer(Record):
    trade: Alternative
    passages: tuple[tuple[Text, Text], ...]


class Context(Record):
    growing_range: tuple[Offer, ...] = ()
    specifications: dict[Text, tuple[Specification, ...]]
    contrasts: tuple[Contrast, ...]
    alternatives: tuple[Alternative, ...]


def eligible_card(snap, sku):
    grant = snap.catalog.grant
    if not grant.evidence or (sku not in grant.own and sku not in grant.competitors):
        return False
    card = snap.category_pack.cards.get(sku)
    product = snap.catalog.products.get(sku)
    if not card or not product or getattr(product, "sku", sku) != sku or not available(card):
        return False
    rule = scope_for(card)
    return not rule or rule["sku"] == sku


def complete_rows(snap, sku, channel, weeks):
    """The same eight reported channel weeks for fixed samples and extra observations."""
    if len(weeks) != 8 or len(set(weeks)) != 8 or not eligible_card(snap, sku):
        return ()
    by_week = {}
    for row in snap.catalog.retail.get(sku, ()):
        if row.channel != channel or row.week not in weeks:
            continue
        if row.sku != sku or row.week in by_week or row.quantity is None or row.amount is None:
            return ()
        by_week[row.week] = row
    return tuple(by_week[w] for w in weeks) if len(by_week) == 8 else ()


def specs(snap, sku):
    pack = snap.category_pack
    if not eligible_card(snap, sku):
        return ()
    rule = scope_for(pack.cards[sku])
    parameters = getattr(getattr(snap, "knowledge", None), "parameters", {})
    by_field = defaultdict(dict)
    # project_sources has already removed held fields (scope.fields contains blocked path IDs).
    for row in pack.decision_sources.get(sku, ()):
        if row.kind != "parameter" or not row.field or known(row.value) is None:
            continue
        if rule and (row.evidence_id in rule["disputed"]):
            continue
        unit = parameters.get(row.field, {}).get("unit") or ""
        value = row.value.strip()
        if known(value) is not None and value.lower() not in {"未知", "暂无", "未标注", "不详", "n/a", "—"}:
            by_field[row.field][value, row.label, row.boundary] = Specification(
                field=row.field, label=row.label, unit=unit, boundary=row.boundary or "",
                value=value, source=row.evidence_id)
    # Never pick one of two conflicting registrations.
    return tuple(next(iter(v.values())) for _, v in sorted(by_field.items()) if len(v) == 1)


def contrasts(products, values):
    own, *peers = products
    lookup = {s.field: s for s in values[own.sku]}
    for p in sorted(peers, key=lambda p: p.sku):
        for b in values[p.sku]:
            a = lookup.get(b.field)
            if not a or (a.label, a.unit, a.boundary) != (b.label, b.unit, b.boundary):
                continue
            if a.value == b.value:
                continue
            delta = None
            if a.unit and all(re.fullmatch(r"-?\d+(?:\.\d+)?", v) for v in (a.value, b.value)):
                delta = Decimal(a.value) - Decimal(b.value)
                if not delta:
                    continue
            yield Contrast(sku=p.sku, own=a, peer=b, difference=delta)


def concentrated_growth(previous, weekly):
    """Compare per-week volume after removing a week contributing over half the total."""
    recent = sum(weekly)
    peak = max(weekly)
    return recent > previous and peak * 2 > recent and (recent - peak) * 4 <= previous * 3


def _lead_codes(card):
    rule = scope_for(card)
    priority = set(rule["priority"]) - set(rule["holds"]) if rule else None
    return {k for k, field in card["fields"].items() if field["level"] == "lead"
            and (priority is None or priority.intersection(field.get("reasons", ())))}


def _range(snap, offers):
    """Find a cheaper brand competing at two price points with sustained period growth."""
    groups = defaultdict(list)
    for offer in offers:
        brand = snap.catalog.products[offer.sku].brand
        if brand and offer.previous > 0 and offer.current > offer.previous:
            groups[brand].append(offer)
    pairs = []
    for brand, group in groups.items():
        if len({t.price for t in group}) < 2:
            continue
        near = max(group, key=lambda t: (t.price, t.current, t.sku))
        lower = max((t for t in group if t.price < near.price),
                    key=lambda t: (t.current-t.previous, t.current, t.sku))
        pairs.append((near, lower))
    if not pairs:
        return ()
    pair = max(pairs, key=lambda pair: (pair[0].price, sum(t.current-t.previous for t in pair), pair[0].sku))
    rows = []
    for t in pair:
        sources = snap.category_pack.decision_sources.get(t.sku, ())
        proofs = [(s.evidence_id, s.value) for s in sources if s.kind == "claim" and s.links
                  and re.search(r"\d+(?:[.]\d+)?\s*(?:分钟|小时|升|厘米|毫米|公斤|千克|[Ll]|[mM]{2}|[kK][gG])", s.value)
                  and len(s.value) <= 95 and not re.search(r"[<>|\r\n]|绝对|保证安全", s.value)]
        rows.append(Offer(trade=t.model_copy(update={"reasons": ("同品牌低价增长",)}),
                          passages=tuple(dict.fromkeys(proofs))[:4]))
    return tuple(rows)


def _selected_passages(pack, sku):
    """For selected outside offers only, show at most one example per purchasing argument first."""
    rule = scope_for(pack.cards[sku])
    held = set(rule["disputed"]) if rule else set()
    leading, other = {}, {}
    for item in pack.decision_sources.get(sku, ()):
        if (item.kind != "claim" or not item.links or item.evidence_id in held
                or len(item.value) > 120 or re.search(r"[<>|\r\n]|绝对|保证安全", item.value)):
            continue
        pair = (item.evidence_id, item.value)
        label = getattr(item, "label", None) or item.evidence_id
        if label not in leading:
            leading[label] = pair
        else:
            other.setdefault(item.value, pair)
    return tuple(dict.fromkeys([*leading.values(), *other.values()]))[:24]


def adjacent(snap, products, book, *, growing=None):
    """Observe offers outside the selection without redefining the comparison group."""
    pack = snap.category_pack
    own = products[0]
    current = book.trades[0]
    grant = snap.catalog.grant
    if (own.sku not in grant.own or not eligible_card(snap, own.sku)
            or current.sku != own.sku or current.missing or current.current is None):
        return ()
    segment = pack.cards[own.sku].get("segment")
    if not segment:
        return ()
    leads = {k for k in _lead_codes(pack.cards[own.sku]) if pack.topics.get(k) in own.lead}
    excluded = {p.sku for p in products}
    picks = {}
    ranking = {}
    for sku in sorted((grant.competitors & pack.cards.keys()) - excluded - grant.own):
        card = pack.cards[sku]
        same_segment = card.get("segment") == segment
        if not card.get("segment"):
            continue
        rows = complete_rows(snap, sku, book.channel, book.weeks)
        if not rows:
            continue
        units = tuple(r.quantity for r in rows)
        previous, recent = sum(units[:4]), sum(units[4:])
        price = mean(recent, sum(r.amount for r in rows[4:]))
        if not price or price <= 0:
            continue
        common = tuple(sorted({pack.topics[k] for k in leads & _lead_codes(card)}))
        reasons = {}
        if current.price and current.price > 0:
            distance = abs(current.price - price)
            if price < current.price and common:
                reasons["同卖点低价"] = (-len(common), price, -recent)
            if not same_segment and common and distance <= current.price * WATCH_BAND:
                reasons["其他规格同预算替代"] = (distance, -len(common), -recent)
            if same_segment and recent > current.current:
                reasons["销量领先机型中价差最小"] = (distance, -recent)
        if same_segment and recent > previous:
            concentrated = concentrated_growth(previous, units[4:])
            key = "同档单周集中放量待核" if concentrated else "同档销量增长"
            reasons[key] = (previous - recent, -recent)
        if not reasons:
            continue
        p = snap.catalog.products[sku]
        picks[sku] = Alternative(sku=sku, name=f"{p.brand or ''} {p.model}".strip(),
            previous=previous, current=recent, price=price, weekly=units[4:], shared_topics=common,
            weekly_prices=tuple(mean(row.quantity, row.amount) for row in rows[4:]),
            reasons=tuple(reasons), evidence=canonical_hash([pack.edition, sku, common, book.channel,
                [(v.week, str(v.quantity), str(v.amount)) for v in rows]]))
        for direction, score in reasons.items():
            ranking[direction] = min(ranking.get(direction, (score, sku)), (score, sku))
    if growing is not None and current.price:
        growing.extend(_range(snap, (t for t in picks.values() if t.price < current.price
                                     and "同档销量增长" in t.reasons)))
    selected = defaultdict(list)
    for direction in sorted(ranking):
        selected[ranking[direction][1]].append(direction)
    return tuple(picks[s].model_copy(update={"reasons": tuple(reasons), "passages": _selected_passages(pack, s)})
                 for s, reasons in selected.items())


def context(snap, products, book):
    values = {p.sku: specs(snap, p.sku) for p in products}
    growing = []
    others = adjacent(snap, products, book, growing=growing)
    return Context(specifications=values, contrasts=tuple(contrasts(products, values)),
                   alternatives=others, growing_range=growing)
