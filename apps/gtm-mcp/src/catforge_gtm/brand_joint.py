"""Join product audience, value and observed retail on the authorized brand roster."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from .brand_opportunity import OpportunityRules, _screen
from .brand_position import BrandRow
from .catalog import Digest, ProductScope, Record, Text, canonical_hash, known, require
from .market_size import MarketSlice, Totals, Windows, market_members, observed_totals, share
from .opportunity_review import OpportunityEntry
from .retail import WeeklyEdition


class Original(Record):
    question: Text
    tool: Text
    arguments: dict[Text, str | int | bool | None]
    analysis_id: Digest
    path: Text


class Link(Record):
    sku: Text
    model: Text
    audience: Text
    question_node: Text
    task: Text | None
    audience_sources: tuple[Text, ...]
    value_source: Text
    quote: Text
    point_node: Text
    solution: Text
    scope: Text


class Support(Record):
    skus: tuple[Text, ...]
    reported: int
    positive: int
    totals: Totals
    evidence_sha256: Digest
    examples: tuple[Text, ...]


class ValueSales(Record):
    code: Text
    title: Text
    related: Support
    structure_pct: Decimal | None
    same_question: Support
    example: Link | None


class Trial(Record):
    removed: Text
    model: Text
    brand_revenue: Decimal | None
    remaining: int
    reported: int
    revenue: Decimal | None
    structure_pct: Decimal | None
    linked_revenue: Decimal | None
    first_code: Text | None
    positive: int
    unstable: bool


class ValueRange(Record):
    brand: Support
    union: Support
    values: tuple[ValueSales, ...]
    revenue_leaders: tuple[Text, ...]
    trials: tuple[Trial, ...]


class Decision(Record):
    channel: Text
    candidates: int
    relaxed_only: tuple[int, ...]
    priority: int | None
    entry: OpportunityEntry | None
    counter: OpportunityEntry | None
    scope: ValueRange | None
    category: ValueRange | None
    comparison_index: int | None
    focus_position: BrandRow | None
    peer_position: BrandRow | None
    advantage_pp: Decimal | None
    peer_positive: int | None
    peer_leaders: tuple[Text, ...]


class LeadingValue(Record):
    code: Text
    title: Text
    skus: tuple[Text, ...]


class BrandJoint(Record):
    method_version: Literal["1.0"] = "1.0"
    brand: Text
    version: Text
    market: Text | None
    channel: Text | None
    compare_brand: Text | None
    peer_status: Literal["unspecified", "unconfirmed", "available", "missing_data"]
    weekly_edition: WeeklyEdition | None
    windows: Windows | None
    mapped: int | None
    top_codes: tuple[Text, ...]
    leaders: tuple[LeadingValue, ...] = ()
    price_period: Text | None = None
    sources: tuple[Original, ...]
    channels: tuple[Decision, ...]


def verify_roster(profile, values, study):
    shared = profile.editions.keys() & values.editions.keys()
    require(profile.scope.model_dump() == values.scope.model_dump(include=set(ProductScope.model_fields))
            == study.market_map.scope.model_dump(include=set(ProductScope.model_fields))
            and profile.version == values.version == study.market_map.version and profile.brand == values.brand
            and {"battlefield", "parsed"} <= shared and all(profile.editions[k] == values.editions[k] for k in shared)
            and profile.members.keys() == values.members.keys(), "客群、价值和成交范围或原件不一致")
    official = {m.sku: m for m in study.market_map.members if known(m.brand) == profile.brand}
    require(official.keys() == profile.members.keys(), "主品牌成员不符")
    for sku, item in profile.members.items():
        product = item.product
        source = values.members[sku].member
        m = official[sku]
        require(source.market == m and source.role == item.role and
                (product.node, product.model, product.brand, product.sku) == (m.node, m.model, m.brand, sku),
                "机型节点、型号或角色不符")


def link_questions(profile, comparison, values):
    """Only a cited case for the displayed audience and a solution on that exact question count."""
    cases = defaultdict(list)
    if comparison.groups:
        first = comparison.groups[0]
        for case in profile.audiences[first.group_index].cases:
            if case.audience.source_ids:
                cases[case.sku, case.question_node].append(case)
    links = {}
    for sku, member in values.members.items():
        product = member.member
        for code, proofs in product.values.items():
            for proof in proofs:
                for point in proof.solutions:
                    for node in point.question_nodes:
                        if not cases.get((sku, node)):
                            continue
                        case = cases[sku, node][0]
                        links.setdefault((sku, code, node), Link(
                            sku=sku, model=product.market.model, audience=first.code, question_node=node,
                            task=case.tasks[0].name if case.tasks else None, audience_sources=case.audience.source_ids,
                            value_source=proof.source.evidence_id, quote=proof.quote, point_node=point.point_node,
                            solution=point.name, scope=point.evidence_scope))
    return links


def _priority(row):
    total = row.related.totals.revenue
    return (not (total and total > 0), -len(row.related.skus), -(total or 0), row.code)


def _sales(index, channel, skus):
    keys = sorted(set(skus))
    rows = [r for sku in keys for r in index.current.get((channel, sku), ())]
    totals = observed_totals(rows, len(keys) * len(index.study.windows.current))
    ids = [r.evidence_id for r in rows]
    return Support(skus=keys, totals=totals, reported=len({r.sku for r in rows if r.amount is not None}),
                   positive=len({r.sku for r in rows if r.amount}), evidence_sha256=canonical_hash(ids), examples=ids[:3])


def _trial(index, channel, profile, brand, values, sku):
    def remaining(support):
        return _sales(index, channel, set(support.skus) - {sku})

    base = remaining(brand).totals.revenue
    before = values[0]
    keep = remaining(before.related)
    linked = remaining(before.same_question).totals.revenue
    rows = [row.model_copy(update={"related": remaining(row.related)}) for row in values]
    first = min((r for r in rows if r.related.skus), key=_priority, default=None)
    revenue = keep.totals.revenue
    return Trial(removed=sku, model=profile.members[sku].product.model, brand_revenue=base,
                 remaining=len(keep.skus), positive=keep.positive, reported=keep.reported, revenue=revenue,
                 structure_pct=share(revenue, base),
                 linked_revenue=linked, first_code=first.code if first else None,
                 unstable=not first or first.code != before.code or len(keep.skus) < 2 or keep.positive < 2
                 or bool(before.same_question.totals.revenue and not linked))


def value_range(index, profile, values, links, channel, members, field=None):
    included = {m.sku: m for m in members if m.sku in profile.members}
    keys = set(included)
    brand = _sales(index, channel, keys)
    allowed = {(m.sku, q.node) for m in included.values() for f in m.fields if f.code == field for q in f.questions}
    hits = defaultdict(dict)
    for (sku, code, node), link in links.items():
        if sku in keys and (not field or (sku, node) in allowed):
            hits[code].setdefault(sku, link)
    union, rows = set(), []
    for v in values.values if values else ():
        skus = keys.intersection(v.skus)
        if not skus:
            continue
        union.update(skus)
        code = v.definition.code
        require(hits[code].keys() <= skus, "同题原文超出价值支持款")
        related = _sales(index, channel, skus)
        linked = _sales(index, channel, hits[code])
        example = min(linked.skus, key=lambda s: (not any(r.amount for r in index.current.get((channel, s), ())), s),
                      default=None)
        rows.append(ValueSales(code=code, title=v.definition.title, related=related,
                               structure_pct=share(related.totals.revenue, brand.totals.revenue),
                               same_question=linked, example=hits[code].get(example)))
    rows.sort(key=_priority)
    high = max((r.related.totals.revenue or 0 for r in rows), default=0)
    leaders = [r.code for r in rows if high and r.related.totals.revenue == high]
    amounts = {sku: sum(r.amount or 0 for r in index.current.get((channel, sku), ())) for sku in keys}
    largest = max(amounts.values(), default=0)
    trials = [_trial(index, channel, profile, brand, rows, sku) for sku in sorted(keys)
              if rows and largest and amounts[sku] == largest]
    return ValueRange(brand=brand, union=_sales(index, channel, union), values=rows,
                      revenue_leaders=leaders, trials=trials)


def _members(study, entry):
    row = entry.row.position
    selection = MarketSlice(market=row.market, fields=(row.field,) if row.field else ())
    members = market_members(study, selection)
    require(canonical_hash(sorted(m.sku for m in members)) == entry.members_sha256, "品牌筛选市场成员不符")
    return members


def _peer(review, order, peer_rows, layout):
    result = dict(comparison_index=None, focus_position=None, peer_position=None, advantage_pp=None,
                  peer_positive=None, peer_leaders=())
    if not layout:
        return result
    for i in order:
        p = review.entries[i].row.position
        other = peer_rows[p.channel, p.market, p.field]
        require(p.denominator == other.denominator and p.weekly_evidence_sha256 == other.weekly_evidence_sha256,
                "对手比较须使用相同周行与分母")
        if not p.brand or not other.brand or p.brand.revenue_share_pct is None or other.brand.revenue_share_pct is None:
            continue
        group = next(row for row in layout.channels if row.channel == p.channel)
        result.update(comparison_index=i, focus_position=p, peer_position=other,
                      advantage_pp=p.brand.revenue_share_pct - other.brand.revenue_share_pct,
                      peer_positive=len(group.positive_skus), peer_leaders=group.leaders)
        break
    return result


def decide(index, profile, values, links, landscape, review, group, peer_rows, layout):
    channel = group.channel
    study = index.study
    lines = {(line.row.market, line.row.field): line for line in landscape.lines
             if line.row.channel == channel and not line.row.band}
    indices = [i for i, x in enumerate(review.entries) if x.row.position.channel == channel]
    relaxed = OpportunityRules(min_matched_pct=60)
    added = []
    for i in indices:
        entry = review.entries[i]
        p = entry.row.position
        line = lines[p.market, p.field]
        require(line.row == p and line.members_sha256 == entry.members_sha256, "品牌地位与机会原件不符")
        if i not in group.candidates and _screen(p, group.capacity_floor, len(study.windows.current),
                                                relaxed).status == "growth_candidate":
            added.append(i)
    order = list(dict.fromkeys((*group.selected, *indices)))
    chosen = order[0] if order else None
    first = review.entries[chosen] if order else None
    counter = next((review.entries[i] for i in (*group.losing_share, *group.strong_slow, *added, *group.incomplete)
                    if first and review.entries[i].members_sha256 != first.members_sha256), None)
    category = None if review.market else value_range(index, profile, values, links, channel, study.market_map.members)
    scope = None
    if first:
        p = first.row.position
        scope = value_range(index, profile, values, links, channel, _members(study, first), p.field)
        require(scope.brand.totals.revenue == (p.brand.revenue if p.brand else None) and
                scope.brand.totals.units == (p.brand.units if p.brand else None), "品牌量额与同场授权范围不符")
    return Decision(channel=channel, candidates=len(group.candidates), relaxed_only=added, priority=chosen,
                    entry=first, counter=counter, scope=scope, category=category,
                    **_peer(review, order, peer_rows, layout))
