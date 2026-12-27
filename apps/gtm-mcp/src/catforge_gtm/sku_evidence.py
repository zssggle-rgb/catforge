"""Read only authorised, non-disputed product parameters and adjacent offers."""
from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
import re

from .catalog import Record, Text, canonical_hash, known
from .evidence_scope import available, scope_for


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
    shared_topics: tuple[Text, ...]
    reasons: tuple[Text, ...]
    evidence: Text


class Context(Record):
    specifications: dict[Text, tuple[Specification, ...]]
    contrasts: tuple[Contrast, ...]
    alternatives: tuple[Alternative, ...]


def specs(snap, sku):
    pack = snap.category_pack
    grant = snap.catalog.grant
    if not grant.evidence or sku not in grant.own | grant.competitors or not available(pack.cards[sku]):
        return ()
    rule = scope_for(pack.cards[sku])
    if rule and rule["sku"] != sku:
        return ()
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


def adjacent(snap, products, book):
    """Authorised segment plus shared positioning within the observed budget range. Do not change the report roster."""
    pack = snap.category_pack
    own = products[0]
    segment = pack.cards[own.sku].get("segment")
    if not segment or not snap.catalog.grant.evidence:
        return ()
    current = book.trades[0]
    excluded = {p.sku for p in products}
    budget = [t.price for t in book.trades if t.price and not t.missing]
    picks = {}
    ranking = {}
    for sku in sorted((snap.catalog.grant.competitors & pack.cards.keys()) - excluded):
        card = pack.cards[sku]
        same_segment = card.get("segment") == segment
        if not card.get("segment") or not available(card):
            continue
        rows = sorted((r for r in snap.catalog.retail.get(sku, ())
                       if r.channel == book.channel and r.week in book.weeks), key=lambda r: r.week)
        if tuple(r.week for r in rows) != tuple(book.weeks) or any(
                r.sku != sku or r.quantity is None or r.amount is None for r in rows):
            continue
        units = tuple(r.quantity for r in rows)
        previous, recent = sum(units[:4]), sum(units[4:])
        if recent <= 0:
            continue
        price = (sum(r.amount for r in rows[4:]) / recent).quantize(Decimal("0.01"), ROUND_HALF_UP)
        if price <= 0:
            continue
        common = tuple(sorted(set(own.lead) & {pack.topics[k] for k, v in card["fields"].items()
                                               if v["level"] == "lead" and k in pack.topics}))
        reasons = {}
        if not same_segment and not (common and budget and min(budget) <= price <= max(budget)):
            continue
        if current.price is not None and current.price > 0 and not current.missing:
            if price < current.price and common:
                reasons["同卖点低价"] = (-len(common), price, -recent)
            if current.current is not None and recent > current.current:
                key = "销量领先机型中价差最小" if same_segment else "其他规格同预算替代"
                reasons[key] = (abs(current.price - price), -recent)
        if same_segment and recent > previous:
            reasons["同档销量增长"] = (previous - recent, -recent)
        if not reasons:
            continue
        p = snap.catalog.products[sku]
        picks[sku] = Alternative(sku=sku, name=f"{p.brand or ''} {p.model}".strip(),
            previous=previous, current=recent, price=price, weekly=units[4:], shared_topics=common,
            reasons=tuple(reasons), evidence=canonical_hash([pack.edition, sku, common, book.channel,
                [(v.week, str(v.quantity), str(v.amount)) for v in rows]]))
        for direction, score in reasons.items():
            ranking[direction] = min(ranking.get(direction, (score, sku)), (score, sku))
    selected = defaultdict(list)
    for direction in sorted(ranking):
        selected[ranking[direction][1]].append(direction)
    return tuple(picks[s].model_copy(update={"reasons": tuple(reasons)}) for s, reasons in selected.items())


def context(snap, products, book):
    values = {p.sku: specs(snap, p.sku) for p in products}
    return Context(specifications=values, contrasts=tuple(contrasts(products, values)),
                   alternatives=adjacent(snap, products, book))
