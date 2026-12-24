"""BA-04 own product ledger, before any SKU page or presentation is selected."""

from collections import Counter
from decimal import Decimal
from itertools import groupby
from typing import Literal

from .catalog import Record, Text, canonical_hash, require
from .market_size import (MarketStudy, Totals, channel_sizes, comparable_skus, coverage_counts, market_members,
                          observed_totals, price_basis_available, share, split_observation_change)
from .portfolio import Portfolio, PortfolioChannel, PortfolioMember, _channel, _member
from .retail import price_band

PortfolioFocus = Literal["overview", "units_down", "units_up", "revenue_down", "revenue_up", "turn", "series", "band"]
Reporting = Literal["matched", "current_only", "previous_only", "incomplete", "unseen"]
REPORTING = ("matched", "current_only", "previous_only", "incomplete", "unseen")


class RankedSKU(Record):
    sku: Text
    model: Text
    previous: Decimal
    current: Decimal
    delta: Decimal
    rank: int
    tie_count: int
    direction_share_pct: Decimal
    evidence_ids: tuple[Text, ...]


class Direction(Record):
    channel: Text
    metric: Literal["units", "revenue"]
    direction: Literal["down", "up"]
    gross: Decimal | None
    net: Decimal | None
    matched_skus: int
    participants: int
    leaders: tuple[RankedSKU, ...]


class ReportingGroup(Record):
    status: Reporting
    skus: tuple[Text, ...]
    current: Totals
    previous: Totals
    evidence_sha256: Text


class BandMove(Record):
    sku: Text
    model: Text
    market: Text | None
    previous: tuple[Text, ...]
    current: tuple[Text, ...]
    status: Literal["moved", "same", "mixed", "unclassified"]
    evidence_ids: tuple[Text, ...]


class MemberKey(Record):
    sku: Text
    model: Text
    brand: Text | None
    market: Text | None
    series: Text | None
    registered_online_week: Text | None
    member_sha256: Text


class ProductKey(Record):
    sku: Text
    units_delta: Decimal | None
    revenue_delta: Decimal | None
    observed_turn: Text
    first_positive_week: Text | None
    first_positive_evidence_id: Text | None
    evidence_sha256: Text
    product_sha256: Text


class ChannelLedger(Record):
    # Keep page boundaries independent of the leaderboards. Only page members
    # carry the complete metadata and detailed weekly observations.
    order: tuple[ProductKey, ...]
    drivers: tuple[Direction, ...]
    reporting_groups: tuple[ReportingGroup, ...]
    band_changes: tuple[BandMove, ...] | None
    previous_units_share_pct: Decimal | None
    current_units_share_pct: Decimal | None
    previous_revenue_share_pct: Decimal | None
    current_revenue_share_pct: Decimal | None
    opposite_metrics: tuple[Literal["units", "revenue"], ...]


def directional_contributions(channel: PortfolioChannel, members: dict[str, PortfolioMember]) -> tuple[Direction, ...]:
    matched = [row for row in channel.products if row.matched_change is not None]
    require(len(matched) == channel.own.growth.matched_skus and
            bool(matched) == (channel.matched_change is not None), "组合可比款数不符")
    result = []
    for metric in ("units", "revenue"):
        key = metric + "_delta"
        net = getattr(channel.matched_change, key) if matched else None
        for direction, sign in (("down", -1), ("up", 1)):
            ordered = sorted(((sign * getattr(row.matched_change, key), row) for row in matched
                              if sign * getattr(row.matched_change, key) > 0), key=lambda pair: (-pair[0], pair[1].sku))
            gross = sum((amount for amount, _ in ordered), Decimal(0)) if matched else None
            leaders = []
            for magnitude, group in groupby(ordered, key=lambda pair: pair[0]):
                rank = len(leaders) + 1
                if rank > 3:
                    break
                tied = list(group)
                for _, row in tied:
                    leaders.append(RankedSKU(sku=row.sku, model=members[row.sku].model,
                                             previous=getattr(row.previous, metric), current=getattr(row.current, metric),
                                             delta=sign * magnitude, direction_share_pct=share(magnitude, gross),
                                             rank=rank, tie_count=len(tied), evidence_ids=row.evidence_ids))
            result.append(Direction(channel=channel.channel, metric=metric, direction=direction, gross=gross, net=net,
                                    matched_skus=len(matched), participants=len(ordered), leaders=leaders))
        if matched:
            require(result[-1].gross - result[-2].gross == net, "双向贡献与组合净变化不符")
    return tuple(result)


def coverage_breakdown(study, channel, members, current, previous):
    now, base = {r.sku for r in current}, {r.sku for r in previous}
    matched = comparable_skus(current, previous, study.windows)
    require(matched == {row.sku for row in channel.products if row.matched_change}, "可比成员与周成交不符")
    sets = (matched, now - base, base - now, (now & base) - matched, members.keys() - now - base)
    result = []
    for status, skus in zip(REPORTING, sets, strict=True):
        after = [r for r in current if r.sku in skus]
        before = [r for r in previous if r.sku in skus]
        result.append(ReportingGroup(
            status=status, skus=sorted(skus),
            current=observed_totals(after, len(skus) * len(study.windows.current)),
            previous=observed_totals(before, len(skus) * len(study.windows.previous)),
            evidence_sha256=canonical_hash([sorted(skus), [r.evidence_id for r in before + after]])))
    return tuple(result)


def band_moves(study, members, channel, matched, current, previous):
    if not price_basis_available(study, tuple(members.values()), channel):
        return None
    segments = {s.name: s for s in study.market_map.markets}
    by_sku = {sku: [set(), set(), []] for sku in matched}
    for period, rows in enumerate((previous, current)):
        for row in rows:
            if row.sku not in by_sku:
                continue
            cells = by_sku[row.sku]
            cells[2].append(row.evidence_id)
            market = segments.get(members[row.sku].market)
            if market and market.cuts_cny and market.labels:
                label = price_band(row, market.cuts_cny, market.labels)
                if label:
                    cells[period].add(label)
    result = []
    for sku, (before, after, refs) in by_sku.items():
        member = members[sku]
        if len(before) > 1 or len(after) > 1:
            status = "mixed"
        elif not before or not after:
            status = "unclassified"
        else:
            status = "same" if before == after else "moved"
        result.append(BandMove(sku=sku, model=member.model, market=member.market, previous=sorted(before),
                               current=sorted(after), status=status, evidence_ids=refs))
    return tuple(result)


def _check_groups(channel):
    for dimension in ("series", "registered_online", "observed_turn", "price_band"):
        groups = [g for g in channel.groups if g.dimension == dimension and g.matched_change is not None]
        expected = Counter(ref for p in channel.products if p.matched_change for ref in p.evidence_ids)
        require(Counter(ref for group in groups for ref in group.evidence_ids) == expected, "组合分组周记录重复或遗漏")
        if channel.matched_change:
            for key, value in channel.matched_change:
                require(sum(getattr(g.matched_change, key) for g in groups) == value, "组合分组未对账")


def _ledger(study, channel, members, own):
    rows = [r for r in study.observations if r.channel == channel.channel and r.sku in members]
    current = [r for r in rows if r.week in study.windows.current]
    previous = [r for r in rows if r.week in study.windows.previous]
    groups = coverage_breakdown(study, channel, members, current, previous)
    _check_groups(channel)
    require(Counter(p.sku for p in channel.products) == Counter(members.keys()), "组合款清单不符")
    order = [ProductKey(sku=p.sku, product_sha256=canonical_hash(p.model_dump(mode="json")),
                        observed_turn=p.observed_turn, evidence_sha256=canonical_hash(p.evidence_ids),
                        first_positive_week=p.first_positive.week if p.first_positive else None,
                        first_positive_evidence_id=p.first_positive.evidence_id if p.first_positive else None,
                        units_delta=p.matched_change.units_delta if p.matched_change else None,
                        revenue_delta=p.matched_change.revenue_delta if p.matched_change else None)
             for p in channel.products]
    shares = {}
    opposite = []
    for metric in ("units", "revenue"):
        split = split_observation_change(study, own, channel.own, metric)
        if split.opposite:
            opposite.append(metric)
        for period in ("previous", "current"):
            denominator = getattr(getattr(channel.market, period), metric)
            numerator = getattr(getattr(channel.own, period), metric)
            shares[f"{period}_{metric}_share_pct"] = share(numerator, denominator)
    return ChannelLedger(order=order, reporting_groups=groups, opposite_metrics=opposite, **shares,
                         drivers=directional_contributions(channel, members),
                         band_changes=band_moves(study, members, channel.channel, groups[0].skus, current, previous))


def contribution_ledgers(snapshot, study: MarketStudy, portfolio: Portfolio, channel: str | None):
    """Require the current own grant, even if another caller has built a brand-universe portfolio."""
    snapshot.check_current()
    grant = snapshot.catalog.grant
    allowed = (grant.own | grant.competitors) & snapshot.catalog.products.keys()
    require(grant.evidence and sorted(allowed) == sorted(m.sku for m in study.market_map.members),
            "组合市场成员与当版授权目录不符")
    market = market_members(study, portfolio.selection)
    own = tuple(m for m in market if m.sku in grant.own and
                (portfolio.brand is None or m.brand == portfolio.brand))
    members = {member.sku: member for member in portfolio.members}
    require(portfolio.version == snapshot.version == study.market_map.version and portfolio.windows == study.windows
            and portfolio.weekly_edition == snapshot.weekly_edition == study.weekly_edition
            and study.market_map.scope == snapshot.scope and portfolio.market_coverage == coverage_counts(market)
            and portfolio.category_coverage == coverage_counts(study.market_map.members)
            and portfolio.market_edition == study.market_map.edition.manifest_sha256
            and (portfolio.band_basis, portfolio.price_period) == (study.market_map.band_basis, study.market_map.price_period)
            and portfolio.portfolio_coverage == coverage_counts(own), "组合与市场范围或周表不符")
    require(portfolio.members == tuple(_member(snapshot, row, study.windows) for row in own)
            and all(row.model == snapshot.catalog.products[row.sku].model
                    and row.brand == snapshot.catalog.products[row.sku].brand for row in market), "组合与授权本品身份不符")
    weeks = set(study.windows.current + study.windows.previous)
    facts = (r for sku in allowed for r in snapshot.catalog.retail.get(sku, ()) if r.week in weeks)
    require(study.observations == tuple(sorted(facts, key=lambda r: (r.channel, r.sku, r.week))),
            "组合市场成交与当版渠道周事实不符")
    require(tuple(page.channel for page in portfolio.channels) ==
            tuple(c for c in study.channels if channel is None or channel == c), "组合渠道不符")
    expected_market = {c.channel: c for c in channel_sizes(study, market)}
    expected_own = {c.channel: c for c in channel_sizes(study, own)}
    ledgers = {}
    for page in portfolio.channels:
        # Equal totals cannot identify a swapped model, source week or cohort.
        require(page == _channel(snapshot, study, expected_market[page.channel], expected_own[page.channel], members),
                "组合机型、周来源或同期市场分母不符")
        ledgers[page.channel] = _ledger(study, page, members, own)
    snapshot.check_current()
    return ledgers
