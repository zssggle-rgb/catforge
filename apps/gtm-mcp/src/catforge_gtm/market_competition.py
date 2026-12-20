"""CR-03 competition measures on the member and transaction scope defined by MR-04."""

from decimal import Decimal
from typing import Literal

from .catalog import Digest, Record, Text, require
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


class MatchedEvidence(Record):
    member_skus: tuple[Text, ...]
    current: tuple[Component, ...]
    previous: tuple[Component, ...]
    evidence_sha256: Digest
    evidence_examples: tuple[Text, ...]


class BattlefieldChannel(Record):
    channel_size: ChannelSize
    current: Concentration
    brands: tuple[Component, ...]
    comparable: ComparableCompetition
    matched: MatchedEvidence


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
    # Compare underlying amounts to keep an exact 80% tie even for recurring shares.
    close = tuple(b.key for b in positive if positive[0].revenue * CLOSE_RATIO <= b.revenue < positive[0].revenue)
    hhi = sum(b.revenue_share_pct ** 2 for b in positive)
    runner_up = positive[1].revenue_share_pct if len(positive) > 1 else None
    return Concentration(**common, leading_brands=leaders, close_rivals=close, hhi=hhi,
                         effective_brands=Decimal(10_000) / hhi,
                         lead_gap_pp=top - runner_up if runner_up is not None else None)


def _matched(study, members, channel):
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
    evidence = MatchedEvidence(member_skus=sorted(matched), current=composition(common, matched_members, result, "brand"),
                               previous=composition(prior, matched_members, prev_size, "brand"),
                               evidence_sha256=result.evidence_sha256, evidence_examples=result.evidence_examples)
    require(channel.growth.matched_skus == len(matched) and channel.growth.current_revenue == result.current.revenue
            and channel.growth.previous_revenue == result.previous.revenue, "同款样本与 MR-04 周成交不一致")
    return _comparison(len(matched), concentration(evidence.current), concentration(evidence.previous)), evidence


def _comparison(size: int, now: Concentration, before: Concentration) -> ComparableCompetition:
    if now.hhi is None or before.hhi is None:
        return ComparableCompetition(skus=size, current=now, previous=before, change="unavailable")
    delta = now.hhi - before.hhi
    if now.lead_gap_pp is None or before.lead_gap_pp is None:
        return ComparableCompetition(skus=size, current=now, previous=before, hhi_delta=delta,
                                     change="unavailable")
    gap_delta = now.lead_gap_pp - before.lead_gap_pp
    rival_delta = (len(now.close_rivals) + len(now.leading_brands)
                   - len(before.close_rivals) - len(before.leading_brands))
    closer = gap_delta < 0 or rival_delta > 0
    less_close = gap_delta > 0 or rival_delta < 0
    change = "mixed" if closer and less_close else "closer" if closer else "less_close" if less_close else "stable"
    return ComparableCompetition(skus=size, current=now, previous=before, hhi_delta=delta, change=change)


def battlefield_competition(study: MarketStudy, *, market: str, field: str,
                            channel: str | None = None) -> BattlefieldCompetition:
    members = market_members(study, MarketSlice(market=market, fields=(field,)))
    segment = next(m for m in study.market_map.markets if m.name == market)
    battlefield = next(f for f in segment.fields if f.code == field)
    channels = []
    skus = {m.sku for m in members}
    require(len(skus) == len(members) == battlefield.count, "战场成员与授权目录不一致")
    selected = (channel,) if channel else study.channels
    require(not channel or channel in study.channels, "周表未发布指定渠道")
    local = study.model_copy(update={"channels": selected, "observations": tuple(
        r for r in study.observations if r.sku in skus and r.channel in selected)})
    for result in channel_sizes(local, members):
        brands = composition(local, members, result, "brand")
        comparison, evidence = _matched(local, members, result)
        channels.append(BattlefieldChannel(channel_size=result, current=concentration(brands),
                                           brands=brands, comparable=comparison, matched=evidence))
    return BattlefieldCompetition(market=market, battlefield_code=field, battlefield=battlefield.name,
                                  member_skus=tuple(m.sku for m in members), channels=channels)


class HeadChanges(Record):
    # Leaders and qualified challengers form one set. A promotion within this set is not an entry.
    joined: tuple[Text, ...]
    departed: tuple[Text, ...]
    retained: tuple[Text, ...]
    leaders_changed: bool
    gap_delta_pp: Decimal | None
    count_delta: int
    conflicting: bool


class Standing(Record):
    market: Text
    battlefield_code: Text
    battlefield: Text
    member_skus: tuple[Text, ...]
    result: BattlefieldChannel
    exclusion: Literal["unknown_brand", "missing_revenue", "zero_revenue"] | None
    head_changes: HeadChanges | None
    sample_leaders_changed: bool | None
    sample_order_changed: bool | None
    sample_hhi_delta: Decimal | None


class ChannelExtremes(Record):
    channel: Text
    total: int
    eligible: int
    comparable: int
    rows: tuple[Standing, ...]
    # All indices refer to the complete channel directory, never the response page.
    descending: tuple[int, ...]
    excluded: tuple[int, ...]
    highest: tuple[int, ...]
    lowest: tuple[int, ...]
    narrowest_gap: tuple[int, ...]
    most_rivals: tuple[int, ...]
    conflicts: tuple[int, ...]
    focus: int | None


def _head_changes(pair):
    now, previous = pair.current, pair.previous
    if pair.hhi_delta is None:
        return None
    after = set(now.leading_brands + now.close_rivals)
    before = set(previous.leading_brands + previous.close_rivals)
    gap = (now.lead_gap_pp - previous.lead_gap_pp
           if now.lead_gap_pp is not None and previous.lead_gap_pp is not None else None)
    conflict = (pair.change == "mixed" or pair.change == "closer" and pair.hhi_delta > 0
                or pair.change == "less_close" and pair.hhi_delta < 0)
    return HeadChanges(joined=sorted(after - before), departed=sorted(before - after),
                       retained=sorted(after & before), leaders_changed=now.leading_brands != previous.leading_brands,
                       gap_delta_pp=gap, count_delta=len(after) - len(before), conflicting=conflict)


def _order(components):
    # Distinguish a change to a tie from a stable ordering of the same names.
    return tuple((b.key, i > 0 and b.revenue == components[i - 1].revenue)
                 for i, b in enumerate(components) if b.revenue and b.revenue > 0)


def _standing(field, result):
    observed, matched = result.current, result.comparable.current
    exclusion = None
    if observed.hhi is None:
        if observed.unknown_brand_revenue:
            exclusion = "unknown_brand"
        elif result.channel_size.current.revenue is None:
            exclusion = "missing_revenue"
        else:
            exclusion = "zero_revenue"
    leaders = order = delta = None
    if observed.hhi is not None and matched.hhi is not None:
        leaders = observed.leading_brands != matched.leading_brands
        order = _order(result.brands) != _order(result.matched.current)
        delta = matched.hhi - observed.hhi
    return Standing(market=field.market, battlefield_code=field.battlefield_code, battlefield=field.battlefield,
                    member_skus=field.member_skus, result=result, exclusion=exclusion,
                    head_changes=_head_changes(result.comparable), sample_leaders_changed=leaders,
                    sample_order_changed=order, sample_hhi_delta=delta)


def rank_battlefields(fields: tuple[BattlefieldCompetition, ...], channel: str) -> ChannelExtremes:
    """Order unrounded observed concentration. Treat head movement as a separate signal."""
    require(len({(f.market, f.battlefield_code) for f in fields}) == len(fields), "市场内战场重复")
    rows = []
    for field in fields:
        matches = [c for c in field.channels if c.channel_size.channel == channel]
        require(len(matches) == 1, "战场渠道缺失或重复")
        rows.append(_standing(field, matches[0]))

    def hhi(i):
        return rows[i].result.current.hhi

    def priority(i):
        row = rows[i]
        head = row.head_changes
        if head and head.conflicting:
            level = 0
        elif head and (head.leaders_changed or head.joined or head.departed):
            level = 1
        elif row.sample_leaders_changed:
            level = 2
        else:
            level = 3 if row.result.comparable.change != "unavailable" else 4
        return level, -abs(head.gap_delta_pp or 0) if head else 0, row.battlefield_code, row.market

    eligible = [i for i, r in enumerate(rows) if r.exclusion is None]
    order = sorted(eligible, key=lambda i: (-hhi(i), rows[i].battlefield_code, rows[i].market))
    top, bottom = [], []
    if len(order) > 1:
        top = [i for i in order if hhi(i) == hhi(order[0])]
        bottom = [i for i in order if hhi(i) == hhi(order[-1])]
    # Separate observed head pressure from concentration and the matched-sample trend.
    competing = [i for i in eligible if rows[i].result.current.lead_gap_pp is not None]
    gap = min((rows[i].result.current.lead_gap_pp for i in competing), default=None)
    rivals = max((len(rows[i].result.current.close_rivals) for i in competing), default=0)
    tight = [i for i in competing if rows[i].result.current.lead_gap_pp == gap]
    crowded = [i for i in competing if rivals and len(rows[i].result.current.close_rivals) == rivals]
    focus = sorted(eligible, key=priority)
    return ChannelExtremes(channel=channel, total=len(rows), eligible=len(order), rows=rows, descending=order,
                           comparable=sum(r.result.comparable.change != "unavailable" for r in rows),
                           excluded=[i for i, r in enumerate(rows) if r.exclusion], highest=top, lowest=bottom,
                           narrowest_gap=tight, most_rivals=crowded,
                           conflicts=[i for i in focus if rows[i].head_changes and rows[i].head_changes.conflicting],
                           focus=focus[0] if focus else None)
