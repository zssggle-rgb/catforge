"""BA-02 assesses concentration and repeatable market signals."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from typing import Literal

from .brand_exposure import ChannelReview, RiskDecision, assess_group, cohort, review_channel, risk_priority
from .brand_performance import BrandPerformance
from .catalog import ProductScope, Record, Text, Weekly, canonical_hash, require
from .market_environment import Environment, Shift, ShiftChannel
from .market_size import MarketSlice, MarketStudy, Windows, market_members, share
from .release import Snapshot
from .retail import WeeklyEdition, monday


class Contributor(Record):
    sku: Text
    model: Text
    revenue_delta: Decimal
    share_of_gross_pct: Decimal
    evidence_ids: tuple[Text, ...]


class Dependence(Record):
    channel: Text
    matched_skus: int
    gross_growth: Decimal | None
    gross_decline: Decimal | None
    largest_growth_share_pct: Decimal | None
    top_three_growth_share_pct: Decimal | None
    top_three_decline_share_pct: Decimal | None
    growth_contributors: tuple[Contributor, ...]
    decline_contributors: tuple[Contributor, ...]
    growth_leaders: tuple[Text, ...]
    decline_leaders: tuple[Text, ...]
    growth_count: int
    decline_count: int
    net_revenue: Decimal | None
    net_units: Decimal | None
    after_one_leader: Decimal | None
    half_or_more: bool | None
    turns_nonpositive: bool | None
    reporting_conflict: bool


class SharePath(Record):
    market_skus: int
    brand_skus: int
    share_pct: tuple[Decimal | None, ...]
    evidence_sha256: Text


class RiskSignal(Record):
    key: Text
    label: Text
    market_name: Text | None
    kind: Literal["market", "battlefield", "need"]
    channel: Text
    members: int
    market_revenue_delta: Decimal | None
    market_weight_pct: Decimal | None
    market_weight_delta_pp: Decimal | None
    brand_share_delta_pp: Decimal | None
    matched_brand: SharePath
    persistent: SharePath | None
    flags: tuple[Literal["persistent_share_loss", "growing_scope", "share_loss_watch", "insufficient_evidence"], ...]
    evidence_sha256: Text
    next_check: Text


class BrandRisk(Record):
    question_id: Literal["BA-02"] = "BA-02"
    method_version: Literal["1.0"] = "1.0"
    decision_version: Literal["1.0"] = "1.0"
    confidence: Literal["conditional"] = "conditional"
    scope: ProductScope
    version: Text
    weekly_edition: WeeklyEdition
    market_edition: Text
    brand_name: Text
    market_name: Text | None
    windows: Windows
    earlier_window: tuple[Text, ...]
    market_members: int
    brand_members: int
    brand_own_members: int
    category_dependence: Literal["selected_category_only"] = "selected_category_only"
    channel_dependence: Literal["unverified_additivity"] = "unverified_additivity"
    concentration: tuple[Dependence, ...]
    signals: tuple[RiskSignal, ...]
    decisions: tuple[RiskDecision, ...]
    reviews: tuple[ChannelReview, ...]


def _contributors(direction):
    # BA-01 already includes the complete first-place tie, even at a page boundary.
    rows = direction.leaders
    largest = tuple(Contributor(sku=r.sku, model=r.model, revenue_delta=r.delta,
                                share_of_gross_pct=r.direction_share_pct, evidence_ids=r.evidence_ids)
                    for r in rows[:3])
    fraction = share(sum(abs(r.delta) for r in rows[:3]), direction.gross)
    return largest, fraction, tuple(r.model for r in rows if r.rank == 1)


def _concentration(brand):
    rows = []
    for c in brand.channels:
        down, up = (d for d in c.contributions if d.metric == "revenue")
        growth, growth_share, leaders = _contributors(up)
        decline, decline_share, losses = _contributors(down)
        units, sales = c.drivers
        require(down.direction == "down" and up.direction == "up" and up.net == down.net == sales.net and
                (not c.matched.brand_skus or up.gross - down.gross == sales.net), "品牌贡献未对平")
        remaining = sales.net - growth[0].revenue_delta if growth else None
        rows.append(Dependence(channel=c.channel, matched_skus=c.matched.brand_skus, gross_growth=up.gross,
                               gross_decline=down.gross, growth_leaders=leaders, decline_leaders=losses,
                               growth_count=up.participants, decline_count=down.participants,
                               net_units=units.net, net_revenue=sales.net, after_one_leader=remaining,
                               half_or_more=2 * growth[0].revenue_delta >= up.gross if growth else None,
                               turns_nonpositive=sales.net > 0 >= remaining if growth else None,
                               reporting_conflict=sales.opposite_share or sales.opposite_amount,
                               largest_growth_share_pct=growth[0].share_of_gross_pct if growth else None,
                               top_three_growth_share_pct=growth_share, top_three_decline_share_pct=decline_share,
                               growth_contributors=growth, decline_contributors=decline))
    return tuple(rows)


def _earlier(study):
    now, prev = study.windows.current, study.windows.previous
    if not prev or monday(now[0]) - monday(prev[-1]) != timedelta(days=7):
        return ()
    labels = {monday(label): label for label in study.weekly_edition.weeks}
    basis = [monday(prev[0]) - timedelta(weeks=n) for n in range(len(now), 0, -1)]
    return tuple(labels[d] for d in basis) if all(d in labels for d in basis) else ()


def share_path(rows: dict[tuple[str, str], Weekly], skus, brand_skus, windows) -> SharePath:
    keys = cohort(rows, skus, windows)
    selected = keys & brand_skus
    values, ids = [], []
    for window in windows:
        amount = {sku: sum(rows[sku, week].amount for week in window) for sku in keys}
        value = share(sum(amount[sku] for sku in selected), sum(amount.values())) if selected else None
        values.append(value)
        ids.extend(rows[sku, week].evidence_id for sku in sorted(keys) for week in window)
    return SharePath(market_skus=len(keys), brand_skus=len(selected), share_pct=values,
                     evidence_sha256=canonical_hash(ids))


def _signal(group: Shift, c: ShiftChannel, matched, persistent):
    before, now = matched.share_pct
    delta = now - before if now is not None and before is not None else None
    durable = persistent and None not in persistent.share_pct and (
        persistent.share_pct[0] > persistent.share_pct[1] > persistent.share_pct[2])
    market = c.market
    growth = (market.revenue_delta is not None and market.revenue_delta > 0
              and market.share_delta_pp is not None and market.share_delta_pp > 0)
    flags = []
    if durable and group.kind in ("market", "battlefield"):
        flags.append("persistent_share_loss")
    elif delta is not None and delta < 0 and group.kind in ("market", "battlefield"):
        flags.append("share_loss_watch")
    if growth:
        flags.append("growing_scope")
    if delta is None or market.revenue_delta is None:
        flags.append("insufficient_evidence")
    if "persistent_share_loss" in flags:
        next_check = "下一等长窗口继续核对同渠道、同成员销额份额，并先复查重点机型的成交和覆盖。"
    elif growth:
        next_check = "下一等长窗口复核市场销额和占比是否继续上升，再核该品牌承接、商品覆盖和成交。"
    else:
        next_check = "保持同一渠道和冻结成员，补齐周记录后复核份额与该范围的相对规模。"
    return RiskSignal(key=group.key, label=group.label, market_name=group.market_name, kind=group.kind, channel=c.channel,
                      members=len(group.members), market_revenue_delta=market.revenue_delta,
                      market_weight_pct=market.current_share_pct, market_weight_delta_pp=market.share_delta_pp,
                      brand_share_delta_pp=delta, matched_brand=matched, persistent=persistent,
                      flags=flags, evidence_sha256=canonical_hash(
                          [group.member_evidence_sha256, c.observed.evidence_sha256, matched.evidence_sha256,
                           persistent.evidence_sha256 if persistent else None]), next_check=next_check)


def read_brand_risk(snapshot: Snapshot, study: MarketStudy, brand: BrandPerformance, environment: Environment) -> BrandRisk:
    snapshot.check_current()
    require(snapshot.version == study.market_map.version == brand.version == environment.version
            and brand.scope == environment.scope and brand.windows == environment.windows == study.windows
            and environment.selection == MarketSlice(market=brand.market_name)
            and brand.market_members == environment.coverage.members
            and brand.market_edition == environment.market_edition
            and brand.weekly_edition == environment.weekly_edition == study.weekly_edition,
            "品牌表现与经营环境的品类、范围、期间或版本不一致")
    by_channel = defaultdict(dict)
    selected = {c.channel for c in brand.channels}
    scope = {m.sku: m for m in market_members(study, environment.selection)}
    names = {k: m.model for k, m in scope.items() if m.brand == brand.brand_name}
    own = snapshot.catalog.grant.own
    require(names == {m.sku: m.model for m in brand.members} and len(names) == brand.brand_members and
            len(names.keys() & own) == brand.brand_own_members and len(scope) == brand.market_members and
            environment.shifts and environment.shifts[0].kind == "scope" and
            set(environment.shifts[0].members) == scope.keys(), "品牌风险授权名单不符")
    earlier = _earlier(study)
    prior, now = brand.windows.previous, brand.windows.current
    windows = (earlier, prior, now) if earlier else (prior, now)
    weeks = set(earlier + prior + now)
    seen = set()
    for sku in scope:
        for r in snapshot.catalog.retail.get(sku, ()):
            if r.channel not in selected or r.week not in weeks:
                continue
            key = r.channel, sku, r.week
            require(r.sku == sku and key not in seen, "品牌风险周行重复或换款")
            seen.add(key)
            if r.quantity is not None and r.amount is not None:
                by_channel[r.channel][sku, r.week] = r
    results = []
    for group in environment.shifts:
        require({c.channel for c in group.channels} == selected and len(group.channels) == len(selected)
                and set(group.members) <= scope.keys() and len(group.members) == len(set(group.members)),
                "品牌与环境的渠道或分组名单不符")
        if group.kind not in ("market", "battlefield", "need"):
            continue
        for c in group.channels:
            ledger = by_channel[c.channel]
            pair = share_path(ledger, group.members, names.keys(), (prior, now))
            three = share_path(ledger, group.members, names.keys(), windows) if earlier else None
            signal = _signal(group, c, pair, three)
            decision = assess_group(group, c, signal, ledger, names, own, windows)
            results.append((signal, decision, set(group.members)))
    results.sort(key=lambda row: (risk_priority(row[1]), row[1].channel))
    decisions = [row[1] for row in results]
    groups = [row[2] for row in results]
    reviews = [review_channel(decisions, c.channel, groups) for c in brand.channels]
    snapshot.check_current()
    return BrandRisk(scope=brand.scope, version=brand.version, weekly_edition=brand.weekly_edition,
                     market_edition=brand.market_edition, brand_name=brand.brand_name, market_name=brand.market_name,
                     windows=brand.windows, earlier_window=earlier, market_members=brand.market_members,
                     brand_members=brand.brand_members, brand_own_members=brand.brand_own_members,
                     concentration=_concentration(brand), signals=[row[0] for row in results],
                     decisions=decisions, reviews=reviews)
