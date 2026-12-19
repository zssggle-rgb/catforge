"""MR-06, conditional unit-share scenarios on a verified comparable market subset."""

from collections import Counter
from decimal import Decimal
from statistics import median
from typing import Literal

from pydantic import Field, model_validator

from .catalog import Record, Text, require
from .market import MarketMember, Segment
from .market_size import (ChannelSize, MarketSlice, MarketStudy, SizingFilter, band_study, channel_sizes,
                          market_members, read_market_study, share)
from .product_position import ProductChannel, ProductPosition, position_from_study
from .release import Snapshot
from .release import Snapshot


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


class ProductSpace(Record):
    question_id: Literal["MR-06"] = "MR-06"
    method_version: Literal["1.0"] = "1.0"
    position: ProductPosition
    price_period: Text | None
    band_basis: Text | None
    selection: SpaceSelection
    scenarios: tuple[ChannelSpace, ...]


MIN_REFERENCE_PEERS = 2


def _scenario(study: MarketStudy, product: MarketMember, selection: SpaceSelection, segment: Segment,
              members: tuple[MarketMember, ...], retail: ProductChannel, size: ChannelSize) -> ChannelSpace:
    channel = retail.channel
    baseline = dict(channel=channel, selected_members=len(members), observed_market_units=size.current.units,
                    price_band=None, comparable_peers=(), comparable_units=None, current_share_pct=None,
                    reference_share_pct=None, reference_basis="unavailable", added_units=None, added_revenue=None,
                    price_assumption_cny=None)
    if channel not in study.market_map.channels or not segment.cuts_cny:
        return ChannelSpace(**baseline, missing="该范围缺授权价格带依据")
    weeks = set(study.windows.current)
    scope = {member.sku for member in members}
    for label in segment.labels:
        priced = band_study(study, segment, label, channel)
        rows = [r for r in priced.observations if r.sku in scope and r.week in weeks]
        counts = Counter(r.sku for r in rows)
        if counts[product.sku] != len(weeks):
            continue
        complete = sorted(sku for sku, count in counts.items() if sku != product.sku and count == len(weeks))
        peers = []
        for sku in complete:
            observations = [r for r in rows if r.sku == sku]
            peers.append(ComparableSKU(sku=sku, units=sum(r.quantity for r in observations),
                                       revenue=sum(r.amount for r in observations),
                                       evidence_ids=[r.evidence_id for r in observations]))
        baseline.update(price_band=label, comparable_peers=peers)
        if len(peers) < MIN_REFERENCE_PEERS:
            return ChannelSpace(**baseline, missing="完整成交的同档参考机型少于两款")
        volume = retail.retail.units
        revenue = retail.retail.revenue
        denominator = volume + sum(peer.units for peer in peers)
        reference = selection.target_share_pct
        basis = "user_target" if reference is not None else "peer_median"
        if reference is None:
            target = median(peer.units for peer in peers)
            reference = share(target, denominator)
        else:
            target = denominator * reference / 100
        price = revenue / volume
        added = max(Decimal(0), target - volume)
        baseline.update(comparable_units=denominator, current_share_pct=share(volume, denominator),
                        reference_share_pct=reference, reference_basis=basis, added_units=added,
                        added_revenue=added * price, price_assumption_cny=price)
        return ChannelSpace(**baseline, missing=None)
    return ChannelSpace(**baseline, missing="本款缺有效量价或本期跨档，无法确认同档基准")


def read_product_space(snapshot: Snapshot, sku: str, window: SizingFilter = SizingFilter(),
                       selection: SpaceSelection = SpaceSelection(), *,
                       lookup: Literal["sku", "model"] = "sku", channel: str | None = None,
                       version: str | None = None) -> ProductSpace:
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
        scenarios = [_scenario(study, product, selection, segment, members, retail, sizes[retail.channel])
                     for retail in position.retail]
    return ProductSpace(position=position, price_period=study.market_map.price_period, band_basis=study.market_map.band_basis,
                        selection=selection, scenarios=scenarios)
