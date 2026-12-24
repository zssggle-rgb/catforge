"""BA-03 compares markets, demand-linked products and rivals on a matched ledger."""

from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from typing import Literal

from .catalog import Digest, ProductScope, Record, Text, Weekly, canonical_hash, known, require
from .consumer_map import ConsumerMap, _basis
from .environment_changes import (Direction, Reporting, WindowContrast, group_direction, period_ledgers,
                                  reporting_effect, window_contrast)
from .market_competition import ComparableCompetition, HeadChanges, battlefield_competition, rank_battlefields
from .market_size import (ChannelSize, CoverageCounts, MarketSlice, MarketStudy, Windows,
                          battlefield_intersections, channel_sizes, coverage_counts,
                          market_members, share)
from .release import Snapshot
from .retail import WeeklyEdition
from .review_scope import market_week


class Movement(Record):
    comparable_skus: int
    current_units: Decimal | None
    previous_units: Decimal | None
    units_delta: Decimal | None
    current_revenue: Decimal | None
    previous_revenue: Decimal | None
    revenue_delta: Decimal | None
    current_share_pct: Decimal | None
    previous_share_pct: Decimal | None
    share_delta_pp: Decimal | None


class Rival(Record):
    brand: Text
    movement: Movement


class ComparisonRow(Record):
    channel: Text
    observed: ChannelSize
    market: Movement
    own: Movement
    own_position: Literal["gained_share", "lost_share", "stable_share", "unknown"]
    rivals: tuple[Rival, ...]
    unbranded: Movement
    competition: ComparableCompetition | None
    head_changes: HeadChanges | None
    direction: Direction
    reporting: Reporting
    contrast: WindowContrast | None


class ShiftChannel(ComparisonRow):
    gaining_rivals: tuple[Rival, ...]
    evidence_ids: tuple[Text, ...]


class Shift(Record):
    kind: Literal["scope", "market", "battlefield", "need", "unclassified_need"]
    key: Text
    label: Text
    market_name: Text | None
    members: tuple[Text, ...]
    member_evidence_sha256: Text
    channels: tuple[ShiftChannel, ...]


class Environment(Record):
    question_id: Literal["BA-03"] = "BA-03"
    method_version: Literal["1.0"] = "1.0"
    confidence: Literal["conditional"] = "conditional"
    scope: ProductScope
    version: Text
    weekly_edition: WeeklyEdition
    market_edition: Text
    market_week_sha256: dict[Text, Digest]
    source_methods: dict[Text, Text]
    windows: Windows
    selection: MarketSlice
    coverage: CoverageCounts
    own_members: int
    overlap_pairs: int
    demand_overlap_pairs: int
    unclassified_demand_members: int
    shifts: tuple[Shift, ...]


def _movement(rows: list[Weekly], current_weeks: set[str], now_total, previous_total) -> Movement:
    now = [r for r in rows if r.week in current_weeks]
    before = [r for r in rows if r.week not in current_weeks]
    units = sum(r.quantity for r in now) if now else None
    units_before = sum(r.quantity for r in before) if before else None
    revenue = sum(r.amount for r in now) if now else None
    revenue_before = sum(r.amount for r in before) if before else None
    a, b = share(revenue, now_total), share(revenue_before, previous_total)
    return Movement(comparable_skus=len({r.sku for r in rows}), current_units=units, previous_units=units_before,
                    units_delta=units - units_before if units is not None and units_before is not None else None,
                    current_revenue=revenue, previous_revenue=revenue_before,
                    revenue_delta=revenue - revenue_before if revenue is not None and revenue_before is not None else None,
                    current_share_pct=a, previous_share_pct=b,
                    share_delta_pp=a - b if a is not None and b is not None else None)


def _channel(observed, members, periods, windows, short, owned, brands, standing):
    raw, fixed, recent = periods
    current_weeks = fixed.current
    rows = [r for r in fixed.rows if r.sku in members]
    matched = fixed.matched & members
    scope_current = sum(r.amount for r in fixed.rows if r.week in current_weeks)
    scope_previous = sum(r.amount for r in fixed.rows if r.week not in current_weeks)
    own = [row for row in rows if row.sku in owned]
    rivals = defaultdict(list)
    for row in rows:
        if brands.get(row.sku) and row.sku not in owned:
            rivals[brands[row.sku]].append(row)
    market = _movement(rows, current_weeks, scope_current, scope_previous)
    own_move = _movement(own, current_weeks, market.current_revenue, market.previous_revenue)
    r_moves = tuple(Rival(brand=brand, movement=_movement(rivals[brand], current_weeks, market.current_revenue,
                                                         market.previous_revenue)) for brand in sorted(rivals))
    unbranded = _movement([r for r in rows if r.sku not in owned and not brands.get(r.sku)],
                         current_weeks, market.current_revenue, market.previous_revenue)
    reporting = reporting_effect(members, [r for r in raw if r.sku in members], matched, windows, observed)
    require(observed.growth.matched_skus == market.comparable_skus and
            reporting.matched_delta.units == market.units_delta and reporting.matched_delta.revenue == market.revenue_delta,
            "同款量额与市场不符")
    direction = group_direction(market.revenue_delta, market.share_delta_pp, matched == fixed.matched)
    contrast = window_contrast(members, fixed, recent, short, market, direction)
    if standing and (set(standing.result.matched.member_skus) != matched or
                     standing.result.channel_size != observed):
        standing = None
    rising = sorted((r for r in r_moves if r.movement.revenue_delta is not None and r.movement.revenue_delta > 0),
                    key=lambda r: (-r.movement.revenue_delta, r.brand))
    delta = own_move.share_delta_pp
    state = "unknown" if delta is None else "gained_share" if delta > 0 else "lost_share" if delta < 0 else "stable_share"
    return ShiftChannel(channel=observed.channel, observed=observed, market=market, own=own_move, own_position=state,
                        rivals=r_moves, unbranded=unbranded, gaining_rivals=rising, reporting=reporting,
                        competition=standing.result.comparable if standing else None,
                        head_changes=standing.head_changes if standing else None, direction=direction,
                        contrast=contrast, evidence_ids=[r.evidence_id for r in rows])


def _definitions(study, consumer, members):
    by_sku = {m.sku: m for m in members}
    yield "scope", "scope", "选择范围", tuple(by_sku), [m.node for m in members], None
    for s in study.market_map.markets:
        in_market = tuple(m for m in members if m.market == s.name)
        if not in_market:
            continue
        yield "market", s.name, s.name, tuple(m.sku for m in in_market), [m.node for m in in_market], None
        for f in s.fields:
            links = [(m.sku, p.node) for m in in_market for p in m.fields if p.code == f.code]
            if links:
                yield "battlefield", f.code, f.name, tuple(sorted({sku for sku, _ in links})), links, s.name
    for g in consumer.groups:
        skus = tuple(sku for sku in g.skus if sku in by_sku)
        if skus:
            yield "need", g.key, g.label, skus, [(l.sku, l.node) for l in g.links if l.sku in by_sku], None
    unknown = tuple(sku for sku in consumer.ungrouped if sku in by_sku)
    if unknown:
        yield "unclassified_need", "unclassified_need", "需求联系待核", unknown, [by_sku[sku].node for sku in unknown], None


def _check_links(snapshot, study, consumer, scope):
    links, labels = defaultdict(list), {}
    for m in study.market_map.members:
        profile = consumer.members[m.sku]
        item = snapshot.catalog.view(m.sku)
        require((m.node, m.model, m.brand) == (item.node, item.model, item.brand)
                and profile.product.node == m.node and profile.product.sku == m.sku
                and all(getattr(profile.scope, k) == getattr(scope, k) for k in ProductScope.model_fields)
                and profile.version == snapshot.version, "市场与需求主体不一致")
        for need in profile.needs:
            basis, tags = _basis(need)
            for code, tag in tags.items():
                key = f"{basis}:{code}"
                links[key].append((m.sku, need.node))
                labels[key] = tag.name
    require([g.key for g in consumer.groups] == sorted(links)
            and consumer.category_channels == channel_sizes(study, study.market_map.members), "需求与市场范围不符")
    assigned = defaultdict(list)
    for group in consumer.groups:
        require(sorted(links[group.key]) == sorted((r.sku, r.node) for r in group.links)
                and labels[group.key] == group.label
                and tuple(sorted({r.sku for r in group.links})) == group.skus, "需求关联或成员不符")
        for sku in group.skus:
            assigned[sku].append(group.key)
    overlaps = defaultdict(list)
    for sku, keys in sorted(assigned.items()):
        for pair in combinations(keys, 2):
            overlaps[pair].append(sku)
    require([(p.left, p.right, p.skus) for p in consumer.intersections] ==
            [(a, b, tuple(skus)) for (a, b), skus in sorted(overlaps.items())], "需求交集不符")
    require(tuple(sorted(consumer.members.keys() - assigned.keys())) == consumer.ungrouped, "未归组成员不符")


def read_environment(snapshot: Snapshot, study: MarketStudy, consumer: ConsumerMap,
                     selection: MarketSlice = MarketSlice(), *, channel: str | None = None) -> Environment:
    snapshot.check_current()
    scope = ProductScope(**snapshot.scope.model_dump(include=set(ProductScope.model_fields)))
    require(snapshot.version == consumer.version == study.market_map.version
            and scope == consumer.scope
            and snapshot.weekly_edition == consumer.weekly_edition == study.weekly_edition
            and consumer.windows == study.windows, "经营分析上游范围、周窗或版本不一致")
    members = market_members(study, selection)
    by_sku = {m.sku: m for m in members}
    owned = snapshot.catalog.grant.own
    allowed = owned | snapshot.catalog.grant.competitors
    require(consumer.members.keys() == allowed == {m.sku for m in study.market_map.members}, "经营分析名单不一致")
    require(snapshot.scope == study.market_map.scope and len(study.market_map.members) == len(allowed)
            and len(set(study.channels)) == len(study.channels) and (not channel or channel in study.channels),
            "经营分析授权范围或渠道不一致")
    _check_links(snapshot, study, consumer, scope)
    channels = (channel,) if channel else study.channels
    ledgers, short = period_ledgers(snapshot, study, by_sku.keys(), channels)
    results = []
    brands = {m.sku: known(m.brand) for m in members}
    for kind, key, label, skus, evidence, market_name in _definitions(study, consumer, members):
        included = set(skus)
        comp = {}
        if market_name and not selection.fields and selection.coverage == "all":
            cr = battlefield_competition(study, market=market_name, field=key, channel=channel)
            comp = {name: rank_battlefields((cr,), name).rows[0] for name in channels}
        parts = []
        for observed in channel_sizes(study, tuple(by_sku[sku] for sku in skus)):
            if channel and channel != observed.channel:
                continue
            name = observed.channel
            parts.append(_channel(observed, included, ledgers[name], study.windows, short, owned, brands, comp.get(name)))
        results.append(Shift(kind=kind, key=key, label=label, market_name=market_name, members=skus, channels=parts,
                             member_evidence_sha256=canonical_hash(evidence)))
    snapshot.check_current()
    return Environment(scope=scope, version=snapshot.version, weekly_edition=study.weekly_edition,
                       market_week_sha256={name: market_week(study, members, owned, name) for name in channels},
                       market_edition=study.market_map.edition.manifest_sha256, windows=study.windows,
                       selection=selection, coverage=coverage_counts(members), own_members=len(owned & by_sku.keys()),
                       source_methods={"MR-04": study.method_version, "CI-03": consumer.method_version, "CR-03": "1.1"},
                       overlap_pairs=len(battlefield_intersections(members)),
                       demand_overlap_pairs=sum(any(s in by_sku for s in pair.skus) for pair in consumer.intersections),
                       unclassified_demand_members=len(set(consumer.ungrouped) & by_sku.keys()), shifts=results)
