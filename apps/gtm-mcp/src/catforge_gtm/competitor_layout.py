"""CR-01. Compare brand supply and reported turnover within each published channel."""

from collections import defaultdict
from decimal import Decimal
from typing import TYPE_CHECKING

from .catalog import ProductScope, Record, Text, Weekly, require
from .market_size import MarketStudy, channel_sizes, composition, share
from .retail import price_band

if TYPE_CHECKING:
    from .competitor_profile import CompetitorProfile


class BandRule(Record):
    cuts: tuple[int, ...]
    labels: tuple[Text, ...]


class LayoutGroup(Record):
    market: Text
    code: Text
    name: Text
    skus: tuple[Text, ...]
    cells: tuple[int, ...]
    positive_skus: tuple[Text, ...]
    leaders: tuple[Text, ...]
    units: Decimal | None
    revenue: Decimal | None
    share_pct: Decimal | None


class Standing(Record):
    first: tuple[int, ...]
    second: tuple[int, ...]
    first_pct: Decimal | None
    second_pct: Decimal | None
    lead_pp: Decimal | None


class Removal(Record):
    sku: Text
    brand_leader: bool
    leading_bands: tuple[int, ...]
    remaining_revenue: Decimal | None
    bands: Standing
    fields: Standing


class ChannelRanking(Record):
    channel: Text
    rows: tuple[Weekly, ...]
    reported_skus: tuple[Text, ...]
    complete_skus: tuple[Text, ...]
    positive_skus: tuple[Text, ...]
    leaders: tuple[Text, ...]
    bands: tuple[LayoutGroup, ...]
    unpriced_skus: tuple[Text, ...]
    unpriced_cells: tuple[int, ...]
    unpriced_revenue: Decimal | None
    fields: tuple[LayoutGroup, ...]
    overlapping_skus: tuple[Text, ...]
    band_ranking: Standing
    field_ranking: Standing
    removals: tuple[Removal, ...]


class SharedQuestion(Record):
    market: Text
    field: Text
    audience: Text
    value: Text
    skus: tuple[Text, ...]
    example: Text
    question_node: Text
    proof_index: int
    solution_index: int


class LayoutComparison(Record):
    price_period: Text | None
    band_basis: Text | None
    price_channels: tuple[Text, ...]
    rules: dict[Text, BandRule]
    channels: tuple[ChannelRanking, ...]
    both_skus: tuple[Text, ...]
    value_only: tuple[Text, ...]
    audience_only: tuple[Text, ...]
    shared: tuple[SharedQuestion, ...]


def _sum(values):
    present = [x for x in values if x is not None]
    return sum(present, Decimal(0)) if present else None


def _sales(rows):
    sales = defaultdict(Decimal)
    for row in rows:
        if row.amount is not None:
            sales[row.sku] += row.amount
    return sales


def _leaders(sales):
    top = max(sales.values(), default=None)
    return tuple(sorted(s for s, value in sales.items() if value == top and value > 0))


def _group(key, name, skus, cells, rows, total):
    selected = [rows[i] for i in cells]
    sales = _sales(selected)
    revenue = _sum(sales.values())
    return LayoutGroup(market=key[0], code=key[1], name=name, skus=sorted(skus), cells=cells,
                       positive_skus=sorted(s for s, v in sales.items() if v > 0), leaders=_leaders(sales),
                       units=_sum(r.quantity for r in selected), revenue=revenue, share_pct=share(revenue, total))


def _standing(groups, rows, total, removed=None):
    levels = defaultdict(list)
    if total:
        for i, group in enumerate(groups):
            revenue = _sum(rows[j].amount for j in group.cells if rows[j].sku != removed)
            if revenue and revenue > 0:
                levels[revenue].append(i)
    amounts = sorted(levels, reverse=True)
    first = amounts[0] if amounts else None
    second = amounts[1] if len(amounts) > 1 else None
    gap = None
    if first is not None:
        if len(levels[first]) > 1:
            gap = Decimal(0)
        elif second is not None:
            gap = share(first - second, total)
    return Standing(first=levels.get(first, ()), second=levels.get(second, ()),
                    first_pct=share(first, total), second_pct=share(second, total), lead_pp=gap)


def _rank_channel(study, products, layout, rules):
    channel = layout.totals.channel
    rows = tuple(r for r in study.observations if r.sku in products and r.channel == channel
                 and r.week in study.windows.current)
    require(len({(r.sku, r.week) for r in rows}) == len(rows), "品牌同一渠道同款同周重复")
    sales = _sales(rows)
    total = _sum(sales.values())
    require(total == layout.totals.current.revenue, "品牌内观察销额分母不一致")
    fields, assigned, field_cells, names = defaultdict(set), defaultdict(list), defaultdict(list), {}
    for sku, m in products.items():
        for field in m.fields:
            key = m.market, field.code
            require(m.market and names.setdefault(key, field.name) == field.name and sku not in fields[key],
                    "同市场战场定义或机型归属不一致")
            fields[key].add(sku)
    unpriced = []
    complete = defaultdict(int)
    for i, row in enumerate(rows):
        m = products[row.sku]
        rule = rules.get(m.market) if channel in study.market_map.channels else None
        band = price_band(row, rule.cuts, rule.labels) if rule else None
        if band is None:
            unpriced.append(i)
        else:
            assigned[m.market, band].append(i)
        if row.quantity is not None and row.amount is not None:
            complete[row.sku] += 1
        for field in m.fields:
            field_cells[m.market, field.code].append(i)
    bands = tuple(_group(k, k[1], {rows[i].sku for i in cells}, cells, rows, total)
                  for k, cells in sorted(assigned.items()))
    battles = tuple(_group(k, names[k], group, field_cells[k], rows, total) for k, group in sorted(fields.items()))
    band_rank = _standing(bands, rows, total)
    field_rank = _standing(battles, rows, total)
    leaders = _leaders(sales)
    tested = set(leaders)
    for i in band_rank.first:
        tested.update(bands[i].leaders)
    trials = []
    for sku in sorted(tested):
        remaining = _sum(v for k, v in sales.items() if k != sku)
        trials.append(Removal(sku=sku, brand_leader=sku in leaders,
                              leading_bands=[i for i in band_rank.first if sku in bands[i].leaders],
                              remaining_revenue=remaining, bands=_standing(bands, rows, remaining, sku),
                              fields=_standing(battles, rows, remaining, sku)))
    missing = (products.keys() - {r.sku for r in rows}) | {rows[i].sku for i in unpriced}
    return ChannelRanking(channel=channel, rows=rows, reported_skus=sorted(sales),
                          complete_skus=sorted(s for s, n in complete.items() if n == len(study.windows.current)),
                          positive_skus=sorted(s for s, v in sales.items() if v > 0), leaders=leaders,
                          bands=bands, unpriced_skus=sorted(missing), unpriced_cells=unpriced,
                          unpriced_revenue=_sum(rows[i].amount for i in unpriced), fields=battles,
                          overlapping_skus=sorted(s for s, m in products.items() if len(m.fields) > 1),
                          band_ranking=band_rank, field_ranking=field_rank, removals=trials)


def _linked(data):
    audience = defaultdict(set)
    for group in data.audience_groups:
        for ref in group.evidence:
            if ref.evidence_ids:
                audience[ref.sku, ref.question_node].add(group.code)
    hits = defaultdict(dict)
    for member in data.members:
        sku = member.market.sku
        for field in member.market.fields:
            questions = {q.node for q in field.questions}
            for code, proofs in member.values.items():
                for i, proof in enumerate(proofs):
                    for j, point in enumerate(proof.solutions):
                        for node in sorted(questions.intersection(point.question_nodes)):
                            for target in audience[sku, node]:
                                key = (member.market.market, field.code, target, code)
                                hits[key].setdefault(sku, (node, i, j))
    for key, matches in sorted(hits.items(), key=lambda item: (-len(item[1]), item[0])):
        sku = min(matches)
        node, i, j = matches[sku]
        yield SharedQuestion(market=key[0], field=key[1], audience=key[2], value=key[3], skus=sorted(matches),
                             example=sku, question_node=node, proof_index=i, solution_index=j)


def rank_brand_layouts(data: "CompetitorProfile", study: MarketStudy) -> LayoutComparison:
    catalog = study.market_map
    products = {m.market.sku: m.market for m in data.members}
    expected = {m.sku: m for m in catalog.members if m.brand == data.brand and (not data.market or m.market == data.market)}
    require(products and products == expected and len(products) == len(data.members)
            and data.scope.model_dump(include=set(ProductScope.model_fields)) ==
            catalog.scope.model_dump(include=set(ProductScope.model_fields))
            and study.windows == data.windows and data.version == catalog.version
            and data.weekly_edition == study.weekly_edition, "竞争品牌成员或版本不一致")
    rules = {m.name: BandRule(cuts=m.cuts_cny, labels=m.labels) for m in catalog.markets
             if m.cuts_cny and m.labels and m.name in {v.market for v in products.values()}}
    members = tuple(products.values())
    totals = {s.channel: s for s in channel_sizes(study, members)}
    channels = []
    for layout in data.layouts:
        require(totals.get(layout.totals.channel) == layout.totals
                and composition(study, members, layout.totals, "price_band") == layout.price_mix
                and composition(study, members, layout.totals, "market") == layout.market_mix,
                "竞争品牌分母与市场或价带构成不一致")
        channels.append(_rank_channel(study, products, layout, rules))
    values = {m.market.sku for m in data.members if m.values}
    audiences = {s for g in data.audience_groups for s in g.skus}
    return LayoutComparison(price_period=catalog.price_period, band_basis=catalog.band_basis,
                            price_channels=catalog.channels, rules=rules, channels=channels,
                            both_skus=sorted(values & audiences), value_only=sorted(values - audiences),
                            audience_only=sorted(audiences - values), shared=tuple(_linked(data)))
