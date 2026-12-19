"""CR-03 competition measures on the member and transaction scope defined by MR-04."""

from decimal import Decimal
from typing import Literal

from .catalog import Record, Text
from .market_size import (ChannelSize, Component, MarketSlice, MarketStudy, Windows, channel_sizes,
                          comparable_skus, composition, market_members)


CLOSE_RATIO = Decimal("0.80")


class Concentration(Record):
    leading_brands: tuple[Text, ...] = ()
    close_rivals: tuple[Text, ...] = ()
    observed_brands: int
    unknown_brand_revenue: Decimal | None
    hhi: Decimal | None = None
    effective_brands: Decimal | None = None
    lead_gap_pp: Decimal | None = None


class ComparableCompetition(Record):
    skus: int
    current: Concentration
    previous: Concentration
    hhi_delta: Decimal | None = None
    change: Literal["closer", "less_close", "mixed", "stable", "unavailable"]


class BattlefieldChannel(Record):
    channel_size: ChannelSize
    current: Concentration
    brands: tuple[Component, ...]
    comparable: ComparableCompetition


class BattlefieldCompetition(Record):
    market: Text
    battlefield_code: Text
    battlefield: Text
    member_skus: tuple[Text, ...]
    channels: tuple[BattlefieldChannel, ...]


def concentration(brands: tuple[Component, ...]) -> Concentration:
    positive = sorted((b for b in brands if b.key is not None and b.revenue_share_pct
                       and b.revenue_share_pct > 0), key=lambda b: (-b.revenue_share_pct, b.key))
    unknown = next((b.revenue for b in brands if b.key is None), None)
    common = dict(observed_brands=len(positive), unknown_brand_revenue=unknown)
    if not positive or unknown:
        return Concentration(**common)
    top = positive[0].revenue_share_pct
    leaders = tuple(b.key for b in positive if b.revenue_share_pct == top)
    close = tuple(b.key for b in positive if top * CLOSE_RATIO <= b.revenue_share_pct < top)
    hhi = sum(b.revenue_share_pct ** 2 for b in positive)
    runner_up = positive[1].revenue_share_pct if len(positive) > 1 else None
    return Concentration(**common, leading_brands=leaders, close_rivals=close, hhi=hhi,
                         effective_brands=Decimal(10_000) / hhi,
                         lead_gap_pp=top - runner_up if runner_up is not None else None)


def _comparison(study, members, channel):
    current_weeks = set(study.windows.current)
    member_skus = {m.sku for m in members}
    cells = [r for r in study.observations if r.channel == channel.channel and r.sku in member_skus]
    current = [r for r in cells if r.week in current_weeks]
    previous = [r for r in cells if r.week not in current_weeks]
    matched = comparable_skus(current, previous, study.windows)
    matched_members = tuple(m for m in members if m.sku in matched)
    common = study.model_copy(update={"channels": (channel.channel,),
                                      "observations": tuple(r for r in cells if r.sku in matched)})
    result, = channel_sizes(common, matched_members)
    prior = common.model_copy(update={"windows": Windows(current=common.windows.previous, previous=())})
    prev_size = result.model_copy(update={"current": result.previous})
    now = concentration(composition(common, matched_members, result, "brand"))
    before = concentration(composition(prior, matched_members, prev_size, "brand"))
    if now.hhi is None or before.hhi is None:
        return ComparableCompetition(skus=len(matched), current=now, previous=before, change="unavailable")
    delta = now.hhi - before.hhi
    if now.lead_gap_pp is None or before.lead_gap_pp is None:
        return ComparableCompetition(skus=len(matched), current=now, previous=before, hhi_delta=delta,
                                     change="unavailable")
    gap_delta = now.lead_gap_pp - before.lead_gap_pp
    rival_delta = (len(now.close_rivals) + len(now.leading_brands)
                   - len(before.close_rivals) - len(before.leading_brands))
    closer = gap_delta < 0 or rival_delta > 0
    less_close = gap_delta > 0 or rival_delta < 0
    change = "mixed" if closer and less_close else "closer" if closer else "less_close" if less_close else "stable"
    return ComparableCompetition(skus=len(matched), current=now, previous=before, hhi_delta=delta, change=change)


def battlefield_competition(study: MarketStudy, *, market: str, field: str,
                            channel: str | None = None) -> BattlefieldCompetition:
    members = market_members(study, MarketSlice(market=market, fields=(field,)))
    segment = next(m for m in study.market_map.markets if m.name == market)
    battlefield = next(f for f in segment.fields if f.code == field)
    channels = []
    for result in channel_sizes(study, members):
        if channel and channel != result.channel:
            continue
        brands = composition(study, members, result, "brand")
        channels.append(BattlefieldChannel(channel_size=result, current=concentration(brands),
                                           brands=brands, comparable=_comparison(study, members, result)))
    return BattlefieldCompetition(market=market, battlefield_code=field, battlefield=battlefield.name,
                                  member_skus=tuple(m.sku for m in members), channels=channels)
