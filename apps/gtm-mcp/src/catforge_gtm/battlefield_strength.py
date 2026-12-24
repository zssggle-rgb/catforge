"""CR-04: compare observed assortment on the same battlefield and fixed price band."""

from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from typing import Literal

from .catalog import ProductScope, Record, Text, canonical_hash, require
from .market_competition import Concentration, battlefield_competition
from .market_size import (CoverageCounts, MarketSlice, MarketStudy, Windows, band_study, battlefield_intersections,
                          coverage_counts, market_members, share)
from .product_value import ProductValueMap, ValueIntersection
from .retail import WeeklyEdition
from .semantic import Edition

MIN_SIDE_MODELS = 3
MIN_SHARE_GAP_PP = Decimal(5)


class Scheme(Record):
    solution_id: Text
    name: Text
    own_skus: tuple[Text, ...]
    competitor_skus: tuple[Text, ...]
    evidence_sha256: Text


class ValueLayout(Record):
    code: Text
    name: Text
    own_skus: tuple[Text, ...]
    competitor_skus: tuple[Text, ...]
    linked_schemes: tuple[Scheme, ...]
    no_linked_scheme: tuple[Text, ...]


class PriceCell(Record):
    band: Text
    own_skus: tuple[Text, ...]
    competitor_skus: tuple[Text, ...]
    own_revenue: Decimal | None
    competitor_revenue: Decimal | None
    own_revenue_share_pct: Decimal | None
    share_gap_pp: Decimal | None
    position: Literal["own_overrepresented", "competitor_overrepresented", "balanced", "own_not_observed",
                      "competitor_not_observed", "insufficient"]
    values: tuple[ValueLayout, ...]
    evidence_sha256: Text


class ChannelStrength(Record):
    channel: Text
    concentration: Concentration
    own_battlefield_revenue_share_pct: Decimal | None
    price_cells: tuple[PriceCell, ...]
    no_observed_price_skus: tuple[Text, ...]


class BattlefieldStrength(Record):
    market: Text
    name: Text
    code: Text
    member_skus: tuple[Text, ...]
    no_value_evidence_skus: tuple[Text, ...]
    channels: tuple[ChannelStrength, ...]


class FieldIntersection(Record):
    left: Text
    right: Text
    members: int


class StrengthMap(Record):
    question_id: Literal["CR-04"] = "CR-04"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    weekly_edition: WeeklyEdition
    windows: Windows
    value_editions: dict[str, Edition]
    price_period: Text | None
    coverage: CoverageCounts
    value_review_missing: int
    field_intersections: tuple[FieldIntersection, ...]
    value_intersections: tuple[ValueIntersection, ...]
    battlefields: tuple[BattlefieldStrength, ...]


def require_strength_coverage(study: MarketStudy, strength: StrengthMap, *, market: str | None, channel: str) -> None:
    selection = MarketSlice(market=market)
    expected = {(segment.name, field.code): segment.labels or () for segment in study.market_map.markets
                if not market or segment.name == market for field in segment.fields}
    actual = {(field.market, field.code): field for field in strength.battlefields}
    require(strength.coverage == coverage_counts(market_members(study, selection))
            and len(actual) == len(strength.battlefields) and actual.keys() == expected.keys(),
            "战场强弱结果与所选基础市场或品类的授权战场范围不一致")
    for (name, code), bands in expected.items():
        field = actual[name, code]
        members = market_members(study, MarketSlice(market=name, fields=(code,)))
        require(set(field.member_skus) == {member.sku for member in members},
                "战场强弱结果的授权成员不一致")
        selected = [row for row in field.channels if row.channel == channel]
        require(len(selected) == 1 and tuple(cell.band for cell in selected[0].price_cells) == bands,
                "战场强弱结果未完整覆盖所选渠道及发布价带")


def _roles(skus, own):
    return tuple(sorted(skus & own)), tuple(sorted(skus - own))


def _layouts(skus, own, code, value_members, names):
    chosen, unmatched = defaultdict(set), defaultdict(set)
    options, refs = defaultdict(lambda: defaultdict(dict)), defaultdict(list)
    for sku in sorted(skus):
        member = value_members[sku]
        question_nodes = {q.node for f in member.market.fields if f.code == code for q in f.questions}
        for value, proofs in member.values.items():
            chosen[value].add(sku)
            linked = False
            for proof in proofs:
                for scheme in proof.solutions:
                    if question_nodes.intersection(scheme.question_nodes):
                        key = value, scheme.solution_id
                        options[value][scheme.solution_id][sku] = scheme.name
                        refs[key].append((sku, proof.source.evidence_id, scheme.point_node))
                        linked = True
            if not linked:
                unmatched[value].add(sku)
    rows = []
    for value, members in sorted(chosen.items()):
        own_values, competitor_values = _roles(members, own)
        solutions = []
        for solution_id, products in sorted(options[value].items()):
            left, right = _roles(set(products), own)
            solutions.append(Scheme(solution_id=solution_id, name=min(products.values()), own_skus=left,
                                    competitor_skus=right, evidence_sha256=canonical_hash(sorted(refs[value, solution_id]))))
        rows.append(ValueLayout(code=value, name=names[value], own_skus=own_values, competitor_skus=competitor_values,
                                linked_schemes=solutions, no_linked_scheme=sorted(unmatched[value])))
    return tuple(rows)


def _price_cell(rows, *, band, code, own, baseline, value_members, names):
    packed = {r.sku for r in rows}
    own_skus, comp_skus = _roles(packed, own)
    a = sum(r.amount for r in rows if r.sku in own) if own_skus else None
    b = sum(r.amount for r in rows if r.sku not in own) if comp_skus else None
    pct = share(a, (a or 0) + (b or 0))
    gap = pct - baseline if pct is not None and baseline is not None else None
    if own_skus and not comp_skus:
        position = "competitor_not_observed"
    elif comp_skus and not own_skus:
        position = "own_not_observed"
    elif min(len(own_skus), len(comp_skus)) < MIN_SIDE_MODELS or gap is None:
        position = "insufficient"
    else:
        position = ("own_overrepresented" if gap >= MIN_SHARE_GAP_PP else
                    "competitor_overrepresented" if gap <= -MIN_SHARE_GAP_PP else "balanced")
    return PriceCell(band=band, own_skus=own_skus, competitor_skus=comp_skus, own_revenue=a, competitor_revenue=b,
                     own_revenue_share_pct=pct, share_gap_pp=gap, position=position,
                     values=_layouts(packed, own, code, value_members, names),
                     evidence_sha256=canonical_hash(sorted(r.evidence_id for r in rows)))


def read_battlefield_strength(study: MarketStudy, value_map: ProductValueMap, own: frozenset[str], *,
                              market: str | None = None, channel: str | None = None) -> StrengthMap:
    source = study.market_map
    scope_fields = set(ProductScope.model_fields)
    require(source.scope.model_dump(include=scope_fields) == value_map.scope.model_dump(include=scope_fields)
            and source.version == value_map.version
            and study.weekly_edition == value_map.weekly_edition and study.windows == value_map.windows
            and source.price_period == value_map.price_period and source.band_basis == value_map.band_basis,
            "产品价值地图与成交研究的品类、发布版本、周窗或价带不一致")
    value_members = {m.market.sku: m for m in value_map.members}
    require(len(value_members) == len(value_map.members) == len(source.members)
            and {sku: member.market for sku, member in value_members.items()} == {m.sku: m for m in source.members}
            and own == {sku for sku, member in value_members.items() if member.role == "own"},
            "产品价值地图与成交研究的授权成员或角色不一致")
    selected = market_members(study, MarketSlice(market=market))
    names = {v.definition.code: v.definition.title for v in value_map.values}
    weeks = set(study.windows.current)
    fields = []
    for segment in study.market_map.markets:
        if market and market != segment.name:
            continue
        for field in segment.fields:
            grid = battlefield_competition(study, market=segment.name, field=field.code, channel=channel)
            skus = set(grid.member_skus)
            channels = []
            for state in grid.channels:
                label = state.channel_size.channel
                scoped = tuple(r for r in study.observations if r.channel == label and r.week in weeks and r.sku in skus)
                a = [r.amount for r in scoped if r.sku in own and r.amount is not None]
                baseline = share(sum(a) if a else None, state.channel_size.current.revenue)
                cells, placed = [], set()
                if label in study.market_map.channels:
                    for band in segment.labels or ():
                        rows = [r for r in band_study(study, segment, band, label).observations
                                if r.week in weeks and r.sku in skus]
                        placed.update(r.sku for r in rows)
                        cells.append(_price_cell(rows, band=band, code=field.code, own=own, baseline=baseline,
                                                 value_members=value_members, names=names))
                channels.append(ChannelStrength(channel=label, concentration=state.current,
                                                own_battlefield_revenue_share_pct=baseline, price_cells=cells,
                                                no_observed_price_skus=sorted(skus - placed)))
            fields.append(BattlefieldStrength(market=segment.name, name=grid.battlefield, code=field.code,
                                              member_skus=grid.member_skus, channels=channels,
                                              no_value_evidence_skus=sorted(s for s in skus if not value_members[s].values)))
    inter = [FieldIntersection(left=a, right=b, members=n)
             for (a, b), n in battlefield_intersections(selected).items()]
    value_intersections = value_map.intersections
    if market:
        selected_skus = {m.sku for m in selected}
        subsets = {group.definition.code: selected_skus.intersection(group.skus) for group in value_map.values}
        value_intersections = tuple(ValueIntersection(left=a, right=b, intersection=len(subsets[a] & subsets[b]),
                                                      union=len(subsets[a] | subsets[b]))
                                    for a, b in combinations(sorted(subsets), 2) if subsets[a] & subsets[b])
    return StrengthMap(scope=value_map.scope, version=value_map.version, weekly_edition=value_map.weekly_edition,
                       windows=value_map.windows, value_editions=value_map.editions, price_period=value_map.price_period,
                       coverage=coverage_counts(selected), field_intersections=inter,
                       value_review_missing=sum(value_members[m.sku].coverage == "claim_review_missing" for m in selected),
                       value_intersections=value_intersections, battlefields=fields)
