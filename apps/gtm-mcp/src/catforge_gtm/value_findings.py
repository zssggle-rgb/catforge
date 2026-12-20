"""Product value priorities on the complete map, independent of directory pagination."""

from collections import Counter, defaultdict
from decimal import Decimal
from itertools import combinations, groupby
from typing import Literal

from .catalog import Record, Text, require
from .categories import RoutingError
from .market_size import ChannelSize, Component, MarketStudy, Totals, channel_sizes, price_basis_available
from .product_value import ProductValueMap, SolutionProof, ValueRetail
from .retail import price_band

Metric = Literal["revenue", "units", "members"]


class Group(Record):
    key: Text
    title: Text
    skus: tuple[Text, ...]
    solution_count: int
    solution_unknown: tuple[Text, ...]


class ScopeSales(Record):
    skus: tuple[Text, ...]
    channels: tuple[ChannelSize, ...]


class Overlap(Record):
    left: Text
    right: Text
    intersection: ScopeSales
    union: ScopeSales
    left_only: ScopeSales
    right_only: ScopeSales


class Example(Record):
    sku: Text
    model: Text
    value_code: Text
    evidence_id: Text
    quote: Text
    solution: SolutionProof | None
    band: Text | None
    sales_evidence: tuple[Text, ...]


class BandEvidence(Record):
    available: bool
    leading: tuple[Component, ...]
    second: Component | None
    unassigned: Component | None
    sensitive: bool | None


class Detail(Record):
    bands: BandEvidence
    example: Example | None
    exception: Example | None


class Increment(Record):
    skus: tuple[Text, ...]
    current: Totals
    evidence_sha256: Text
    evidence_examples: tuple[Text, ...]


class RankedValue(Record):
    key: Text
    rank: int | None
    score: Decimal | None
    channel: ChannelSize
    added: Increment
    opposite: tuple[Literal["units", "revenue"], ...]
    detail: Detail | None


class ChannelRanking(Record):
    channel: Text
    rows: tuple[RankedValue, ...]


class ValueAnalysis(Record):
    rank_by: Metric
    number_literals: dict[Text, Text] = {}
    offset: int
    limit: int
    view: Literal["solutions", "members"]
    authorized_skus: tuple[Text, ...]
    review_missing: ScopeSales
    no_value: ScopeSales
    parent_skus: tuple[Text, ...]
    solution_unknown: ScopeSales | None
    groups: tuple[Group, ...]
    rankings: tuple[ChannelRanking, ...]
    overlap: Overlap | None


def overlap_retail(groups, codes, sales):
    """Use requested order or the largest co-occurrence. Never allocate by SKU ratios."""
    keys = {g.key: set(g.skus) for g in groups}
    if codes and (len(set(codes)) != 2 or not set(codes) <= keys.keys()):
        raise RoutingError("请使用当前目录内两个不同的编码。")
    if len(keys) < 2:
        return None
    if not codes:
        by_sku = defaultdict(list)
        for key in sorted(keys):
            for sku in keys[key]:
                by_sku[sku].append(key)
        pairs = Counter(pair for entries in by_sku.values() for pair in combinations(entries, 2))
        codes = min(pairs, key=lambda pair: (-pairs[pair], pair)) if pairs else sorted(keys)[:2]
    a, b = codes
    left, right = keys[a], keys[b]
    return Overlap(left=a, right=b, intersection=sales(left & right), union=sales(left | right),
                   left_only=sales(left - right), right_only=sales(right - left))


def _opposite(ch):
    fields = []
    for name in ("units", "revenue"):
        current, previous = getattr(ch.current, name), getattr(ch.previous, name)
        before, after = getattr(ch.growth, "previous_" + name), getattr(ch.growth, "current_" + name)
        if None not in (current, previous, before, after) and (current - previous) * (after - before) < 0:
            fields.append(name)
    return tuple(fields)


def _bands(study, members, retail):
    available = price_basis_available(study, members, retail.channel.channel)
    unassigned = next((c for c in retail.bands if c.key is None), None)
    if not available:
        totals = retail.channel.current
        unassigned = Component(key=None, label="未分档", members=len(members), observed_cells=totals.observed_cells,
                               units=totals.units, revenue=totals.revenue, units_share_pct=None, revenue_share_pct=None)
    known = [c for c in retail.bands if available and c.key and c.revenue is not None and c.revenue > 0]
    leading = tuple(c for c in known if c.revenue == known[0].revenue)
    second = known[len(leading)] if len(leading) < len(known) else None
    sensitive = None
    if leading and unassigned and unassigned.revenue is not None and unassigned.revenue > 0:
        gap = 0 if len(leading) > 1 else leading[0].revenue - (second.revenue if second else 0)
        sensitive = unassigned.revenue >= gap
    return BandEvidence(available=available, leading=leading, second=second, unassigned=unassigned, sensitive=sensitive)


def describe_solution(group, retail: ValueRetail, selected, study, members, records, markets):
    """Only a positively observed model can represent a leading band. Keep a counterexample separately."""
    rows = [members[sku] for sku in group.skus]
    bands = _bands(study, tuple(m.market for m in rows), retail)
    lead = {x.key for x in bands.leading}
    examples, exceptions = [], []
    priority = {"linked_parameters": 0, "manufacturer_only": 1, "check_parameters": 2}
    for member in rows:
        m = member.market
        code = selected or group.key
        candidates = [(p, s) for p in member.values[code] for s in p.solutions
                      if not selected or s.solution_id == group.key]
        if candidates:
            proof, point = min(candidates, key=lambda x: (priority[x[1].evidence_scope], x[1].point_node))
        else:
            proof, point = member.values[code][0], None
        paid_by_band = defaultdict(list)
        for row in records[retail.channel.channel, m.sku]:
            if not row.quantity or not row.amount:
                continue
            label = None
            segment = markets.get(m.market)
            if bands.available and segment and segment.cuts_cny and segment.labels:
                cut = price_band(row, segment.cuts_cny, segment.labels)
                label = f"{m.market} · {cut}" if cut else None
            if lead and label not in lead:
                continue
            if not lead and label:
                continue
            paid_by_band[label].append(row)
        # A single SKU can move between tied leading bands over the window.
        # Compare its paid amount in each band, independently of week order.
        band = min(paid_by_band, key=lambda k: (-sum(r.amount for r in paid_by_band[k]), k or ""), default=None)
        paid = paid_by_band.get(band, ())
        sample = Example(sku=m.sku, model=m.model, value_code=code, evidence_id=proof.source.evidence_id,
                         quote=proof.quote, solution=point, band=band, sales_evidence=tuple(r.evidence_id for r in paid))
        if paid and point:
            examples.append((priority[point.evidence_scope], -sum(r.amount for r in paid), m.sku, sample))
        if not point or point.evidence_scope != "linked_parameters" or not paid:
            exceptions.append((0 if not point else 1 if point.evidence_scope == "check_parameters" else 2,
                               m.sku, sample))
    example = min(examples)[-1] if examples else None
    exception = next((x for _, _, x in sorted(exceptions) if not example or example.sku != x.sku), None)
    return Detail(bands=bands, example=example, exception=exception)


def _rank(entries, metric, channel, sales, detail, visible):
    def score(group):
        if metric == "members":
            return Decimal(len(group.skus))
        return getattr(entries[group.key][1].channel.current, metric)

    def order(group):
        totals = entries[group.key][1].channel.current
        cells = totals.observed_cells if metric == "members" else getattr(totals, metric + "_cells")
        return score(group) is None, -(score(group) or 0), -cells, group.key

    covered, rows = set(), []
    ordered = sorted((g for g, _ in entries.values()), key=order)
    for amount, items in groupby(ordered, key=score):
        tied = list(items)
        rank = len(rows) + 1 if amount is not None else None
        for group in tied:
            retail = entries[group.key][1]
            delta = sales(set(group.skus) - covered)
            observed = next(c for c in delta.channels if c.channel == channel)
            extra = Increment(skus=delta.skus, current=observed.current, evidence_sha256=observed.evidence_sha256,
                              evidence_examples=observed.evidence_examples)
            opposite = _opposite(retail.channel)
            show = len(rows) < 2 or group.key in visible or (opposite and not any(r.opposite for r in rows))
            rows.append(RankedValue(key=group.key, rank=rank, score=amount, channel=retail.channel, added=extra,
                                    opposite=opposite, detail=detail(group, retail) if show else None))
        # Tied groups use the same prior union. The coverage of a tie is its union, never a sum.
        for group in tied:
            covered.update(group.skus)
    return ChannelRanking(channel=channel, rows=rows)


def rank_values(data: ProductValueMap, study: MarketStudy, query) -> ValueAnalysis:
    roster = {m.market.sku: m for m in data.members}
    require(len(roster) == len(data.members) == study.market_map.authorized and
            tuple(m.market for m in data.members) == study.market_map.members and data.windows == study.windows
            and data.weekly_edition == study.weekly_edition and data.version == study.market_map.version
            and data.band_basis == study.market_map.band_basis and data.scope == study.market_map.scope,
            "价值地图与成交范围不同")
    mapped = {k for k, m in roster.items() if m.coverage == "mapped"}
    missing = {k for k, m in roster.items() if m.coverage == "claim_review_missing"}
    unconfirmed = {k for k, m in roster.items() if m.coverage == "no_confirmed_value"}
    require((len(mapped), len(missing), len(unconfirmed)) ==
            (data.mapped, data.claim_review_missing, data.no_confirmed_value), "价值覆盖总数不符")
    for group in data.values:
        bound = {sku for s in group.solutions for sku in s.skus}
        unknown = set(group.solution_unknown)
        require(not bound & unknown and bound | unknown == set(group.skus) and
                set(group.skus) == {sku for sku, m in roster.items() if group.definition.code in m.values},
                "价值与方案成员未对齐")
    require(mapped == {k for v in data.values for k in v.skus}, "价值成员有遗漏")
    selected = next((g for g in data.values if g.definition.code == query.value_code), None)
    if query.value_code and not selected:
        raise RoutingError("未找到当前授权价值项，请先查询目录。")
    parent = selected.skus if selected else tuple(roster)
    entries = selected.solutions if selected else data.values
    groups = tuple(Group(key=g.solution_id if selected else g.definition.code,
                         title=g.name if selected else g.definition.title, skus=g.skus,
                         solution_count=1 if selected else len(g.solutions),
                         solution_unknown=() if selected else g.solution_unknown) for g in entries)
    require(len(set(g.key for g in groups)) == len(groups), "目录编码重复")
    cache = {}

    def sales(skus):
        key = tuple(sorted(skus))
        if key not in cache:
            members = tuple(roster[sku].market for sku in key)
            cache[key] = ScopeSales(skus=key, channels=channel_sizes(study, members))
        return cache[key]

    records = defaultdict(list)
    for w in study.observations:
        if w.week in study.windows.current:
            records[w.channel, w.sku].append(w)
    markets = {m.name: m for m in study.market_map.markets}

    def detail(group, retail):
        return describe_solution(group, retail, query.value_code, study, roster, records, markets)

    visible = {g.key for g in groups[query.offset:query.offset + query.limit]} if query.view == "solutions" else set()
    visible.update(query.compare_codes)
    rankings = []
    for j, channel in enumerate(study.channels):
        items = {g.key: (g, source.retail[j]) for g, source in zip(groups, entries, strict=True)}
        rankings.append(_rank(items, query.rank_by, channel, sales, detail, visible))
    return ValueAnalysis(rank_by=query.rank_by, offset=query.offset, limit=query.limit, view=query.view,
                         authorized_skus=tuple(roster), review_missing=sales(missing), no_value=sales(unconfirmed),
                         parent_skus=parent, solution_unknown=sales(selected.solution_unknown) if selected else None,
                         groups=groups, rankings=rankings, overlap=overlap_retail(groups, query.compare_codes, sales))
