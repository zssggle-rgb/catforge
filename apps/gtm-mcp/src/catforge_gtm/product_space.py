"""MR-06, conditional unit-share scenarios on a verified comparable market subset."""

from collections import Counter, defaultdict
from decimal import Decimal
from statistics import median
from typing import Literal

from pydantic import Field, model_serializer, model_validator

from .catalog import Digest, Record, Text, canonical_hash, require
from .market import MarketMember, Segment
from .market_size import (ChannelSize, MarketSlice, MarketStudy, SizingFilter, band_study, channel_sizes,
                          market_members, price_basis_available, read_market_study, share)
from .product_position import ProductChannel, ProductPosition, position_from_study
from .release import Snapshot
from .retail import price_band


class SpaceSelection(Record):
    reference_fields: tuple[Text, ...] = Field((), max_length=2)
    target_share_pct: Decimal | None = Field(None, ge=0, le=100)

    @model_validator(mode="after")
    def field_set(self):
        require(len(set(self.reference_fields)) == len(self.reference_fields), "请指定不同的战场")
        return self


class ComparableSKU(Record):
    sku: Text
    units: Decimal
    revenue: Decimal
    evidence_ids: tuple[Text, ...]


class Exclusions(Record):
    not_evaluated: int = 0
    missing_week: int = 0
    missing_value: int = 0
    nonpositive: int = 0
    crossed: int = 0
    other_band: int = 0


class SpaceAssessment(Record):
    method_version: Literal["1.0"] = "1.0"
    status: Literal["gap", "reached", "unavailable"]
    missing_code: Literal["no_basis", "missing_week", "missing_value", "nonpositive", "crossed", "too_few"] | None
    target_units: Decimal | None
    gap_pp: Decimal | None
    excluded_peers: Exclusions
    member_sha256: Digest
    evidence_sha256: Digest


class ChannelSpace(Record):
    channel: Text
    selected_members: int
    observed_market_units: Decimal | None
    price_band: Text | None
    comparable_peers: tuple[ComparableSKU, ...]
    comparable_units: Decimal | None
    current_share_pct: Decimal | None
    reference_share_pct: Decimal | None
    reference_basis: Literal["user_target", "peer_median", "unavailable"]
    added_units: Decimal | None
    added_revenue: Decimal | None
    price_assumption_cny: Decimal | None
    missing: Text | None
    assessment: SpaceAssessment | None = None

    @model_serializer(mode="wrap")
    def serialize_scenario(self, handler):
        row = handler(self)
        if self.assessment is None:
            row.pop("assessment", None)
        return row


class ProductSpace(Record):
    question_id: Literal["MR-06"] = "MR-06"
    method_version: Literal["1.0"] = "1.0"
    position: ProductPosition
    price_period: Text | None
    band_basis: Text | None
    selection: SpaceSelection
    scenarios: tuple[ChannelSpace, ...]


MIN_REFERENCE_PEERS = 2

_REASONS = {
    "no_basis": "缺同版渠道价带或分界周依据",
    "missing_week": "本款缺周成交记录",
    "missing_value": "本款有周销量或销额缺报",
    "nonpositive": "本款有周销量或销额为零",
    "crossed": "本款期内跨档",
    "too_few": "逐周有效且同档的参考机型少于两款",
}


def _qualification(rows, weeks, segment):
    if {r.week for r in rows} != weeks:
        return None, "missing_week"
    if any(r.quantity is None or r.amount is None for r in rows):
        return None, "missing_value"
    if any(not r.quantity or not r.amount for r in rows):
        return None, "nonpositive"
    labels = {price_band(r, segment.cuts_cny, segment.labels) for r in rows}
    return (labels.pop(), None) if len(labels) == 1 else (None, "crossed")


def _target(peers, denominator, selection):
    if selection.target_share_pct is None:
        target = median(peer.units for peer in peers)
        return "peer_median", share(target, denominator), target
    pct = selection.target_share_pct
    return "user_target", pct, denominator * pct / 100


def classify_scenario(study: MarketStudy, members: tuple[MarketMember, ...], segment: Segment,
                      retail: ProductChannel, product: MarketMember, size: ChannelSize,
                      selection: SpaceSelection, result: ChannelSpace) -> ChannelSpace:
    """Reconcile the same-band reference list with every authorized member, including excluded peers."""
    weeks = set(study.windows.current)
    scope = {m.sku for m in members}
    require(len(scope) == len(members) == result.selected_members and product.sku in scope
            and retail.channel == result.channel == size.channel and result.observed_market_units == size.current.units,
            "同档成员范围或成交渠道与本款不同")
    rows = defaultdict(list)
    for r in study.observations:
        if r.channel == result.channel and r.week in weeks and r.sku in scope:
            rows[r.sku].append(r)
    require(all(len({r.week for r in group}) == len(group) for group in rows.values()), "情景周成交重复")
    own = retail.retail
    require(tuple(r.evidence_id for r in rows[product.sku]) == own.evidence_ids, "本款成交证据与同档周窗不符")
    label, reason = None, "no_basis"
    if price_basis_available(study, members, result.channel):
        label, reason = _qualification(rows[product.sku], weeks, segment)
    require(result.price_band == label, "本款价格带与逐周量额不符")
    counts = Counter()
    eligible = []
    for sku in sorted(scope - {product.sku}):
        if reason:
            counts["not_evaluated"] += 1
            continue
        band, missing = _qualification(rows[sku], weeks, segment)
        if missing or band != label:
            counts[missing or "other_band"] += 1
        else:
            eligible.append(sku)
    peers = result.comparable_peers
    require([p.sku for p in peers] == eligible and all(
        p.evidence_ids == tuple(r.evidence_id for r in rows[p.sku]) and
        p.units == sum(r.quantity for r in rows[p.sku]) and p.revenue == sum(r.amount for r in rows[p.sku])
        for p in peers), "参考机型、成交或证据键未与同档样本对齐")
    if not reason and len(peers) < MIN_REFERENCE_PEERS:
        reason = "too_few"
    status, target, gap = "unavailable", None, None
    if reason:
        require(result.reference_basis == "unavailable" and all(value is None for value in (
            result.comparable_units, result.reference_share_pct, result.current_share_pct, result.added_units,
            result.added_revenue, result.price_assumption_cny)), "无合格基准不可估算增量")
    else:
        total = own.units + sum(peer.units for peer in peers)
        require(result.comparable_units == total and own.units == sum(r.quantity for r in rows[product.sku])
                and own.revenue == sum(r.amount for r in rows[product.sku]), "本款量额或含本款同档容量不符")
        basis, reference, target = _target(peers, total, selection)
        require((result.reference_basis, result.reference_share_pct, result.current_share_pct) ==
                (basis, reference, share(own.units, total)), "目标来源或参考份额不符")
        gap = reference - result.current_share_pct
        status = "gap" if target > own.units else "reached"
        added = max(Decimal(0), target - own.units)
        require(result.added_units == added and result.added_revenue == added * own.revenue / own.units
                and result.price_assumption_cny == own.revenue / own.units, "情景目标、成交均价或增量不符")
    audit = SpaceAssessment(status=status, missing_code=reason, target_units=target, gap_pp=gap,
                            excluded_peers=Exclusions(**counts), member_sha256=canonical_hash(sorted(scope)),
                            evidence_sha256=size.evidence_sha256)
    return result.model_copy(update={"assessment": audit, "missing": _REASONS.get(reason)})


def _scenario(study: MarketStudy, product: MarketMember, selection: SpaceSelection, segment: Segment,
              members: tuple[MarketMember, ...], retail: ProductChannel, size: ChannelSize,
              *, assess: bool = False) -> ChannelSpace:
    channel = retail.channel
    baseline = dict(channel=channel, selected_members=len(members), observed_market_units=size.current.units,
                    price_band=None, comparable_peers=(), comparable_units=None, current_share_pct=None,
                    reference_share_pct=None, reference_basis="unavailable", added_units=None, added_revenue=None,
                    price_assumption_cny=None)
    if channel not in study.market_map.channels or not segment.cuts_cny or (
            assess and not price_basis_available(study, members, channel)):
        return ChannelSpace(**baseline, missing="该范围缺授权价格带依据")
    weeks = set(study.windows.current)
    scope = {member.sku for member in members}
    for label in segment.labels:
        priced = band_study(study, segment, label, channel)
        rows = [r for r in priced.observations if r.sku in scope and r.week in weeks]
        grouped = defaultdict(list)
        for row in rows:
            grouped[row.sku].append(row)
        counts = {sku: len(group) for sku, group in grouped.items()}
        if counts.get(product.sku, 0) != len(weeks):
            continue
        complete = sorted(sku for sku, count in counts.items() if sku != product.sku and count == len(weeks))
        peers = []
        for sku in complete:
            observations = grouped[sku]
            peers.append(ComparableSKU(sku=sku, units=sum(r.quantity for r in observations),
                                       revenue=sum(r.amount for r in observations),
                                       evidence_ids=[r.evidence_id for r in observations]))
        baseline.update(price_band=label, comparable_peers=peers)
        if len(peers) < MIN_REFERENCE_PEERS:
            return ChannelSpace(**baseline, missing="完整成交的同档参考机型少于两款")
        volume = retail.retail.units
        revenue = retail.retail.revenue
        denominator = volume + sum(peer.units for peer in peers)
        basis, reference, target = _target(peers, denominator, selection)
        price = revenue / volume
        added = max(Decimal(0), target - volume)
        baseline.update(comparable_units=denominator, current_share_pct=share(volume, denominator),
                        reference_share_pct=reference, reference_basis=basis, added_units=added,
                        added_revenue=added * revenue / volume if assess else added * price,
                        price_assumption_cny=price)
        return ChannelSpace(**baseline, missing=None)
    return ChannelSpace(**baseline, missing="本款缺有效量价或本期跨档，无法确认同档基准")


def read_product_space(snapshot: Snapshot, sku: str, window: SizingFilter = SizingFilter(),
                       selection: SpaceSelection = SpaceSelection(), *,
                       lookup: Literal["sku", "model"] = "sku", channel: str | None = None,
                       version: str | None = None, space_assessment: bool = False) -> ProductSpace:
    study = read_market_study(snapshot, window, version=version)
    position = position_from_study(snapshot, study, sku, lookup=lookup, channel=channel)
    product = position.product
    fields = selection.reference_fields
    require(set(fields) <= {field.code for field in product.fields}, "参考战场须为本款的直接战场")
    scenarios = []
    if product.market:
        region = MarketSlice(market=product.market, fields=fields, operation="union" if len(fields) == 2 else "intersection")
        members = market_members(study, region)
        segment = next(m for m in study.market_map.markets if m.name == product.market)
        sizes = {s.channel: s for s in channel_sizes(study, members)}
        for retail in position.retail:
            size = sizes[retail.channel]
            row = _scenario(study, product, selection, segment, members, retail, size, assess=space_assessment)
            if space_assessment:
                row = classify_scenario(study, members, segment, retail, product, size, selection, row)
            scenarios.append(row)
    return ProductSpace(position=position, price_period=study.market_map.price_period, band_basis=study.market_map.band_basis,
                        selection=selection, scenarios=scenarios)
