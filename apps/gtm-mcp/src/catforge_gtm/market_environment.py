"""BA-03 compares markets, demand-linked products and rivals on a matched ledger."""

from collections import defaultdict
from decimal import Decimal
from typing import Literal

from .catalog import ProductScope, Record, Text, Weekly, canonical_hash, require
from .consumer_map import ConsumerMap
from .market_competition import ComparableCompetition, battlefield_competition
from .market_size import (ChannelSize, CoverageCounts, MarketSlice, MarketStudy, Totals, Windows,
                          battlefield_intersections, channel_sizes, comparable_skus, coverage_counts,
                          market_members, share)
from .release import Snapshot
from .retail import WeeklyEdition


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


class ShiftChannel(Record):
    channel: Text
    observed: ChannelSize
    market: Movement
    own: Movement
    own_position: Literal["gained_share", "lost_share", "stable_share", "unknown"]
    gaining_rivals: tuple[Rival, ...]
    competition: ComparableCompetition | None
    evidence_ids: tuple[Text, ...]


class Shift(Record):
    kind: Literal["scope", "market", "battlefield", "need", "unclassified_need"]
    key: Text
    label: Text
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


def _channel(observed, rows, current_weeks, scope_current, scope_previous, owned, brands, competition):
    own = [row for row in rows if row.sku in owned]
    rivals = defaultdict(list)
    for row in rows:
        if brands.get(row.sku) and row.sku not in owned:
            rivals[brands[row.sku]].append(row)
    market = _movement(rows, current_weeks, scope_current, scope_previous)
    own_move = _movement(own, current_weeks, market.current_revenue, market.previous_revenue)
    r_moves = (Rival(brand=brand, movement=_movement(r, current_weeks, market.current_revenue, market.previous_revenue))
               for brand, r in rivals.items())
    rising = sorted((r for r in r_moves if r.movement.revenue_delta is not None and r.movement.revenue_delta > 0),
                    key=lambda r: (-r.movement.revenue_delta, r.brand))
    delta = own_move.share_delta_pp
    state = "unknown" if delta is None else "gained_share" if delta > 0 else "lost_share" if delta < 0 else "stable_share"
    return ShiftChannel(channel=observed.channel, observed=observed, market=market, own=own_move, own_position=state,
                        gaining_rivals=rising, competition=competition, evidence_ids=[r.evidence_id for r in rows])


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
    weeks = set(study.windows.current)
    channel_rows = defaultdict(list)
    for row in study.observations:
        if row.sku in by_sku and (channel is None or channel == row.channel):
            channel_rows[row.channel].append(row)
    matched_rows, denominators = {}, {}
    for key, rows in channel_rows.items():
        now = [row for row in rows if row.week in weeks]
        before = [row for row in rows if row.week not in weeks]
        matched = comparable_skus(now, before, study.windows)
        matched_rows[key] = [row for row in rows if row.sku in matched]
        denominators[key] = (sum(r.amount for r in now if r.sku in matched),
                             sum(r.amount for r in before if r.sku in matched))
    results = []
    brands = {m.sku: m.brand for m in members}
    for kind, key, label, skus, evidence, market_name in _definitions(study, consumer, members):
        included = set(skus)
        comp = {}
        if market_name and not selection.fields and selection.coverage == "all":
            cr = battlefield_competition(study, market=market_name, field=key, channel=channel)
            comp = {item.channel_size.channel: item.comparable for item in cr.channels}
        parts = []
        for observed in channel_sizes(study, tuple(by_sku[sku] for sku in skus)):
            if channel and channel != observed.channel:
                continue
            name = observed.channel
            current, previous = denominators.get(name, (None, None))
            rows = [row for row in matched_rows.get(name, ()) if row.sku in included]
            parts.append(_channel(observed, rows, weeks, current, previous, owned, brands, comp.get(name)))
        results.append(Shift(kind=kind, key=key, label=label, members=skus, channels=parts,
                             member_evidence_sha256=canonical_hash(evidence)))
    snapshot.check_current()
    return Environment(scope=scope, version=snapshot.version, weekly_edition=study.weekly_edition,
                       market_edition=study.market_map.edition.manifest_sha256, windows=study.windows,
                       selection=selection, coverage=coverage_counts(members), own_members=len(owned & by_sku.keys()),
                       source_methods={"MR-04": study.method_version, "CI-03": consumer.method_version, "CR-03": "1.0"},
                       overlap_pairs=len(battlefield_intersections(members)),
                       demand_overlap_pairs=sum(any(s in by_sku for s in pair.skus) for pair in consumer.intersections),
                       unclassified_demand_members=len(set(consumer.ungrouped) & by_sku.keys()), shifts=results)
