"""CR-04. Reconcile all matched fields before the existing detail page is sliced."""

from collections import Counter, defaultdict
from decimal import Decimal
from typing import Literal

from .battlefield_strength import (MIN_SHARE_GAP_PP, MIN_SIDE_MODELS, BattlefieldStrength,
                                   StrengthMap, ValueLayout, _layouts, _roles)
from .catalog import Digest, Record, Text, Weekly, canonical_hash, require
from .market_size import MarketStudy, Totals, observed_totals, share
from .product_value import ProductValueMap
from .retail import price_band


class Citation(Record):
    sku: Text
    value: Text
    source_id: Text
    quote: Text
    question: Text | None = None
    solution: Text | None = None
    point: Text | None = None


class FieldReview(Record):
    market: Text
    code: Text
    name: Text
    own_skus: tuple[Text, ...]
    competitor_skus: tuple[Text, ...]
    pending_review: tuple[Text, ...]
    without_value: tuple[Text, ...]
    questions: dict[Text, tuple[Text, ...]]
    values: tuple[ValueLayout, ...]
    citations: tuple[Citation, ...]
    page_sha256: Digest


class BandRules(Record):
    cuts: tuple[int, ...]
    labels: tuple[Text, ...]


class Baseline(Record):
    field_index: int
    channel: Text
    own: Totals
    competitors: Totals
    own_share_pct: Decimal | None
    unpriced: Totals
    no_observed_price_skus: tuple[Text, ...]
    positions: tuple[int, ...]


class Position(Record):
    baseline_index: int
    band: Text
    own_skus: tuple[Text, ...]
    competitor_skus: tuple[Text, ...]
    own_amount: Decimal | None
    competitor_amount: Decimal | None
    own_units: Decimal | None
    competitor_units: Decimal | None
    own_share_pct: Decimal | None
    gap_pp: Decimal | None
    at_three: Text
    at_five: Text
    at_ten: Text
    four_each: Text
    opposite: tuple[int, ...]
    evidence_sha256: Digest


class RepeatedGroup(Record):
    channel: Text
    position: Text
    own_skus: tuple[Text, ...]
    positions: tuple[int, ...]


class PositionReview(Record):
    version: Literal["1.1"] = "1.1"
    market: Text | None
    field: Text | None
    channels: tuple[Text, ...]
    price_channels: tuple[Text, ...]
    rules: dict[Text, BandRules]
    models: dict[Text, Text]
    observations: tuple[Weekly, ...]
    fields: tuple[FieldReview, ...]
    baselines: tuple[Baseline, ...]
    positions: tuple[Position, ...]
    counts: dict[Text, dict[Text, int]]
    priority: tuple[int, ...]
    repeated: tuple[RepeatedGroup, ...]


HIGH = "own_overrepresented"
LOW = "competitor_overrepresented"


def classify(own, other, gap, threshold=MIN_SHARE_GAP_PP, minimum=MIN_SIDE_MODELS):
    if not own and not other:
        return "none_observed"
    if not own:
        return "own_not_observed"
    if not other:
        return "competitor_not_observed"
    if min(len(own), len(other)) < minimum or gap is None:
        return "insufficient"
    return HIGH if gap >= threshold else LOW if gap <= -threshold else "balanced"


def _field_review(field: BattlefieldStrength, members, own, names):
    skus = set(field.member_skus)
    left, right = _roles(skus, own)
    questions, citations = {}, []
    for sku in sorted(skus):
        product = members[sku]
        entry, = (f for f in product.market.fields if f.code == field.code)
        nodes = {q.node for q in entry.questions}
        questions[sku] = tuple(sorted(nodes))
        for code, proofs in sorted(product.values.items()):
            before = len(citations)
            for proof in proofs:
                for item in proof.solutions:
                    linked = nodes.intersection(item.question_nodes)
                    if linked:
                        citations.append(Citation(sku=sku, value=code, source_id=proof.source.evidence_id,
                                                  quote=proof.quote, solution=item.solution_id,
                                                  question=min(linked), point=item.point_node))
            if len(citations) == before:
                # A sourced value without a path to this field is not a same-task solution.
                citations.append(Citation(sku=sku, value=code, source_id=proofs[0].source.evidence_id,
                                          quote=proofs[0].quote))
    missing = sorted(s for s in skus if not members[s].values)
    require(missing == list(field.no_value_evidence_skus), "战场价值缺证名单不一致")
    return FieldReview(market=field.market, code=field.code, name=field.name, own_skus=left, competitor_skus=right,
                       pending_review=sorted(s for s in missing if members[s].coverage == "claim_review_missing"),
                       without_value=missing, questions=questions, citations=citations,
                       values=_layouts(skus, own, field.code, members, names),
                       page_sha256=canonical_hash(field.model_dump(mode="json")))


def _position(index, cell, rows, own, baseline):
    left = [r for r in rows if r.sku in own]
    right = [r for r in rows if r.sku not in own]
    a, b = observed_totals(left, len(left)), observed_totals(right, len(right))
    pct = share(a.revenue, (a.revenue or 0) + (b.revenue or 0))
    gap = pct - baseline if pct is not None and baseline is not None else None
    one, two = _roles({r.sku for r in rows}, own)
    state = classify(one, two, gap)
    digest = canonical_hash(sorted(r.evidence_id for r in rows))
    require((one, two, a.revenue, b.revenue, pct, gap, digest) ==
            (cell.own_skus, cell.competitor_skus, cell.own_revenue, cell.competitor_revenue,
             cell.own_revenue_share_pct, cell.share_gap_pp, cell.evidence_sha256)
            and cell.position == ("insufficient" if state == "none_observed" else state),
            "价带成员、份额或观察成交证据不一致")
    return Position(baseline_index=index, band=cell.band, own_skus=one, competitor_skus=two,
                    own_amount=a.revenue, competitor_amount=b.revenue, own_units=a.units, competitor_units=b.units,
                    own_share_pct=pct, gap_pp=gap, at_three=classify(one, two, gap, 3), at_five=state,
                    at_ten=classify(one, two, gap, 10), four_each=classify(one, two, gap, minimum=4),
                    opposite=(), evidence_sha256=digest)


def _channel(field_index, field, channel, rows, own, rule, baselines, positions, weeks):
    one = [r for r in rows if r.sku in own]
    two = [r for r in rows if r.sku not in own]
    a = observed_totals(one, len(field.own_skus) * weeks)
    b = observed_totals(two, len(field.competitor_skus) * weeks)
    baseline = share(a.revenue, (a.revenue or 0) + (b.revenue or 0))
    require(channel.own_battlefield_revenue_share_pct == baseline and
            tuple(c.band for c in channel.price_cells) == (rule.labels if rule else ()), "战场分母或发布价带不一致")
    assigned = defaultdict(list)
    for row in rows:
        assigned[price_band(row, rule.cuts, rule.labels) if rule else None].append(row)
    start = len(positions)
    for cell in channel.price_cells:
        positions.append(_position(len(baselines), cell, assigned[cell.band], own, baseline))
    ids = tuple(range(start, len(positions)))
    placed = {r.sku for band, group in assigned.items() if band for r in group}
    pending = tuple(sorted(field.questions.keys() - placed))
    require(pending == channel.no_observed_price_skus, "未分档机型名单不一致")
    baselines.append(Baseline(field_index=field_index, channel=channel.channel, own=a, competitors=b,
                              own_share_pct=baseline, unpriced=observed_totals(assigned[None], len(assigned[None])),
                              no_observed_price_skus=pending, positions=ids))
    for i in ids:
        opposite = tuple(j for j in (i - 1, i + 1) if j in ids and
                         {positions[i].at_five, positions[j].at_five} == {HIGH, LOW})
        if opposite:
            positions[i] = positions[i].model_copy(update={"opposite": opposite})


def group_overlapping_positions(positions, baselines):
    groups = defaultdict(list)
    for i, p in enumerate(positions):
        if p.at_five in (HIGH, LOW):
            groups[baselines[p.baseline_index].channel, p.at_five, p.own_skus].append(i)
    return tuple(RepeatedGroup(channel=channel, position=label, own_skus=skus, positions=ids)
                 for (channel, label, skus), ids in groups.items() if len(ids) > 1)


def _priority(i, positions, baselines, fields):
    p = positions[i]
    b = baselines[p.baseline_index]
    f = fields[b.field_index]
    if p.opposite:
        bucket = 0
    elif p.at_five in (HIGH, LOW):
        bucket = 1 if p.at_ten == p.four_each == p.at_five else 2
    elif p.at_five == "balanced":
        bucket = 3
    else:
        bucket = 4
    revenue = (p.own_amount or 0) + (p.competitor_amount or 0)
    return bucket, -abs(p.gap_pp or 0) if bucket < 4 else 0, -revenue, f.code, f.market, b.channel, i


def contrast_price_cells(study: MarketStudy, values: ProductValueMap, data: StrengthMap, *,
                         market: str | None, field: str | None, channel: str | None) -> PositionReview:
    catalog = study.market_map
    require(values.version == data.version == catalog.version and data.scope == values.scope and
            data.windows == study.windows == values.windows and data.weekly_edition == study.weekly_edition ==
            values.weekly_edition and data.price_period == values.price_period == catalog.price_period and
            values.editions == data.value_editions, "全图强弱与价值、周窗或版本不一致")
    channels = (channel,) if channel else tuple(study.channels)
    matched = [r for r in data.battlefields if not field or field == r.code]
    expected = {(m.name, f.code): f.name for m in catalog.markets if not market or m.name == market
                for f in m.fields if not field or f.code == field}
    require(len(matched) == len(expected) and {(f.market, f.code): f.name for f in matched} == expected and
            all(ch in study.channels for ch in channels) and len(set(channels)) == len(channels),
            "全图强弱战场或成交渠道范围不一致")
    names = {v.definition.code: v.definition.title for v in values.values}
    members = {m.market.sku: m for m in values.members}
    own = {s for s, m in members.items() if m.role == "own"}
    skus = {s for f in matched for s in f.member_skus}
    rows = tuple(r for r in study.observations if r.channel in channels and r.week in study.windows.current
                 and r.sku in skus)
    require(len({(r.sku, r.channel, r.week) for r in rows}) == len(rows), "强弱对照的机型周成交重复")
    rules = {m.name: BandRules(cuts=m.cuts_cny, labels=m.labels) for m in catalog.markets
             if m.cuts_cny and m.labels and any(f.market == m.name for f in matched)}
    fields, baselines, positions = [], [], []
    for i, f in enumerate(matched):
        ids = {s for s, m in members.items() if m.market.market == f.market
               and any(x.code == f.code for x in m.market.fields)}
        require(ids == set(f.member_skus) and len(ids) == len(f.member_skus) and
                tuple(x.channel for x in f.channels) == channels, "全图战场成员或渠道缺失")
        fields.append(_field_review(f, members, own, names))
        for ch in f.channels:
            selected = [r for r in rows if r.sku in ids and r.channel == ch.channel]
            rule = rules.get(f.market) if ch.channel in catalog.channels else None
            _channel(i, fields[-1], ch, selected, own, rule, baselines, positions, len(study.windows.current))
    counts = {k: dict(Counter(getattr(p, k) for p in positions))
              for k in ("at_three", "at_five", "at_ten", "four_each")}
    order = sorted(range(len(positions)), key=lambda i: _priority(i, positions, baselines, fields))
    return PositionReview(market=market, field=field, channels=channels, price_channels=catalog.channels,
                          rules=rules, models={s: members[s].market.model for s in sorted(skus)}, observations=rows,
                          fields=fields, baselines=baselines, positions=positions, counts=counts, priority=order,
                          repeated=group_overlapping_positions(positions, baselines))
