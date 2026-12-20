"""Audit CR-02 with fixed weekly rosters, independent price and product evidence."""

from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, localcontext
from itertools import pairwise
from typing import Literal

from .catalog import Digest, Record, Text, Weekly, canonical_hash, require
from .market_size import MarketSlice, Totals, market_members, observed_totals, share
from .retail import monday


class WindowCheck(Record):
    weeks: tuple[Text, ...]
    observed: Totals
    paired_cells: int
    observed_price: Decimal | None
    fixed: Totals
    fixed_price: Decimal | None
    first_seen: tuple[Text, ...]
    incomplete: tuple[Text, ...]
    evidence_sha256: Digest


class PriceStep(Record):
    start: int
    skus: tuple[Text, ...]
    before: Decimal | None
    after: Decimal | None
    delta: Decimal | None
    price: Decimal | None
    mix: Decimal | None
    rising: tuple[Text, ...]
    falling: tuple[Text, ...]
    opposite: bool
    evidence_sha256: Digest


class Direction(Record):
    market: Text | None
    shares: tuple[Decimal | None, ...]
    shift: Literal["toward", "away", "no_sustained_shift", "unavailable"]
    delta_pp: Decimal | None


class MarketCheck(Record):
    fixed: Direction
    fixed_current_amount: Decimal | None
    observed: Direction
    category: Direction
    category_skus: int
    category_amounts: tuple[Decimal | None, ...]
    sample_conflict: bool
    market_in_step: bool
    action_skus: tuple[Text, ...]
    sensitive_skus: tuple[Text, ...]


class WithoutLeader(Record):
    sku: Text
    markets: tuple[Direction, ...]
    steps: tuple[PriceStep, ...]


class ChannelCheck(Record):
    channel: Text
    rows: tuple[Weekly, ...]
    windows: tuple[WindowCheck, ...]
    adjacent: tuple[PriceStep, ...]
    common: tuple[PriceStep, ...]
    opposite_samples: tuple[int, ...]
    markets: tuple[MarketCheck, ...]
    category_fixed_count: int
    category_totals: tuple[Decimal | None, ...]
    category_evidence_sha256: Digest
    without_leader: tuple[WithoutLeader, ...]
    price_sensitive_skus: tuple[Text, ...]


class Event(Record):
    sku: Text
    kind: Literal["registration", "quote", "wording"]
    index: int
    window: int
    crosses_start: bool
    evidence_ids: tuple[Text, ...]


class ActionCheck(Record):
    scope: Literal["brand_across_channels"] = "brand_across_channels"
    events: tuple[Event, ...]
    by_kind: dict[Text, tuple[Text, ...]]
    counts: dict[Text, int]
    multiple: tuple[Text, ...]
    any_skus: tuple[Text, ...]


class StrategyChecks(Record):
    version: Literal["1.1"] = "1.1"
    channels: tuple[ChannelCheck, ...]
    actions: ActionCheck
    comparable: int
    sustained: int


def direction(market, ratios):
    shift = "unavailable"
    delta = None
    if market and len(ratios) == 3 and None not in ratios:
        delta = ratios[-1] - ratios[0]
        shift = "no_sustained_shift"
        if ratios[0] < ratios[1] < ratios[2] and delta >= 5:
            shift = "toward"
        if ratios[0] > ratios[1] > ratios[2] and delta <= -5:
            shift = "away"
    return Direction(market=market, shares=ratios, shift=shift, delta_pp=delta)


def _digest(rows):
    return canonical_hash(sorted(r.evidence_id for r in rows))


def _amount(rows):
    values = [r.amount for r in rows if r.amount is not None]
    return sum(values) if values else None


def _average(rows):
    units = sum(r.quantity for r in rows)
    return sum(r.amount for r in rows) / units if units else None


def _diff(before, after):
    return after - before if before is not None and after is not None else None


def _opposed(a, b):
    return a is not None and b is not None and a * b < 0


def _complete(r):
    return r.quantity is not None and r.amount is not None


def _matched(rows, weeks):
    by_sku = defaultdict(set)
    for r in rows:
        if _complete(r):
            by_sku[r.sku].add(r.week)
    return {s for s, labels in by_sku.items() if labels == weeks}


def _window(weeks, rows, roster, fixed, seen):
    paired = [r for r in rows if _complete(r)]
    selected = [r for r in rows if r.sku in fixed]
    visible = {r.sku for r in rows if r.amount is not None or r.quantity is not None}
    fresh = sorted(visible - seen)
    seen.update(visible)
    return WindowCheck(weeks=weeks, observed=observed_totals(rows, len(roster) * len(weeks)),
                       paired_cells=len(paired), observed_price=_average(paired),
                       fixed=observed_totals(selected, len(fixed) * len(weeks)), fixed_price=_average(selected),
                       first_seen=fresh, incomplete=sorted(roster - _matched(rows, set(weeks))),
                       evidence_sha256=_digest(rows))


def _by_sku(rows):
    result = defaultdict(list)
    for r in rows:
        result[r.sku].append(r)
    return result


def decompose_price_mix(start, left, right, eligible):
    """Positive volume on both sides. Attribute the interaction to current-price mix."""
    skus = sorted(s for s in eligible if all(sum(r.quantity for r in side[s]) > 0 for side in (left, right)))
    a = [r for s in skus for r in left[s]]
    b = [r for s in skus for r in right[s]]
    rising, falling = [], []
    price = mix = delta = before = after = None
    if skus:
        with localcontext() as ctx:
            ctx.prec = 60
            before, after = _average(a), _average(b)
            delta = after - before
            q0, q1 = sum(r.quantity for r in a), sum(r.quantity for r in b)
            price = mix = Decimal(0)
            for sku in skus:
                p0, p1 = _average(left[sku]), _average(right[sku])
                w0 = sum(r.quantity for r in left[sku]) / q0
                w1 = sum(r.quantity for r in right[sku]) / q1
                price += w0 * (p1 - p0)
                mix += p1 * (w1 - w0)
                if p1 > p0:
                    rising.append(sku)
                if p1 < p0:
                    falling.append(sku)
            require(abs(price + mix - delta) < Decimal("1e-28"), "同款价格与销量结构项未能对账")
            # Suppress only arithmetic residue below the precision of the source measure.
            if abs(price) < Decimal("1e-28"):
                price = Decimal(0)
                mix = delta
            if abs(mix) < Decimal("1e-28"):
                mix = Decimal(0)
                price = delta
    return PriceStep(start=start, skus=skus, before=before, after=after, delta=delta, price=price, mix=mix,
                     rising=rising, falling=falling, opposite=_opposed(price, delta), evidence_sha256=_digest(a + b))


def _common_steps(parts, fixed):
    active = {s for s in fixed if all(sum(r.quantity for r in p[s]) > 0 for p in parts)}
    return tuple(decompose_price_mix(i, a, b, active) for i, (a, b) in enumerate(pairwise(parts)))


def _trajectory(parts, skus, markets, name):
    amounts, shares = [], []
    selected = {s for s in skus if markets[s] == name}
    for part in parts:
        total = _amount(r for s in skus for r in part.get(s, ()))
        amount = _amount(r for s in selected for r in part.get(s, ()))
        shares.append(share(amount, total))
        amounts.append(amount)
    return direction(name, shares), amounts


def check_single_model_dependence(parts, fixed, markets, names):
    totals = {s: sum(r.amount for part in parts for r in part[s]) for s in fixed}
    peak = max(totals.values(), default=0)
    result = []
    for sku in sorted(s for s, total in totals.items() if total == peak and total > 0):
        selected = fixed - {sku}
        result.append(WithoutLeader(sku=sku, markets=[_trajectory(parts, selected, markets, n)[0] for n in names],
                                    steps=_common_steps(parts, selected)))
    return result


def _sign(v):
    return None if v is None else (v > 0) - (v < 0)


def _directions(t):
    return t.shift, [_sign(_diff(a, b)) for a, b in pairwise(t.shares)]


def _prices(steps):
    return [(_sign(s.price), _sign(s.mix), _sign(s.delta)) for s in steps]


def _contradict(left, right):
    return any(_opposed(_diff(a, b), _diff(c, d))
               for (a, b), (c, d) in zip(pairwise(left.shares), pairwise(right.shares), strict=True))


def audit_action_overlap(actions, periods):
    windows = [{monday(w) for w in period} for period in periods]
    events, seen = [], set()
    by_kind = {k: set() for k in ("registration", "quote", "wording")}

    def add(sku, kind, index, current, refs, previous=None):
        week = current - timedelta(days=current.weekday())
        i, = (i for i, days in enumerate(windows) if week in days)
        key = (sku, kind, tuple(refs))
        require(key not in seen and refs, "同一品牌动作重复或缺原始证据")
        seen.add(key)
        by_kind[kind].add(sku)
        events.append(Event(sku=sku, kind=kind, index=index, window=i, evidence_ids=refs,
                            crosses_start=previous is not None and previous < min(windows[i])))

    for row in actions:
        if reg := row.registration_in_window:
            add(row.sku, "registration", 0, reg.week_start, [r.evidence_id for r in reg.evidence])
        for i, q in enumerate(row.quote_changes):
            add(row.sku, "quote", i, q.current.day, [q.previous.evidence_id, q.current.evidence_id], q.previous.day)
        for i, q in enumerate(row.wording_changes):
            add(row.sku, "wording", i, q.current.period, [q.previous.evidence_id, q.current.evidence_id], q.previous.period)
    any_skus = set.union(*by_kind.values())
    return ActionCheck(events=events, by_kind={k: sorted(v) for k, v in by_kind.items()},
                       counts={k: sum(e.kind == k for e in events) for k in by_kind},
                       any_skus=sorted(any_skus),
                       multiple=sorted(s for s in any_skus if sum(s in v for v in by_kind.values()) > 1))


def _channel(snapshot, periods, ch, members, category, actions):
    weeks = set().union(*periods)
    source = [r for sku in sorted(category) for r in snapshot.catalog.retail.get(sku, ())
              if r.week in weeks and r.channel == ch.channel]
    require(len({(r.sku, r.week) for r in source}) == len(source), "品牌策略对照的机型周重复")
    fixed_all = _matched(source, weeks)
    rows = [r for r in source if r.sku in members]
    fixed = fixed_all.intersection(members)
    require(sorted(fixed) == list(ch.cohort_skus) and len(members) - len(fixed) == ch.cohort_exclusions,
            "品牌可比成员与同渠道三期观察不符")
    per = [[r for r in rows if r.week in period] for period in periods]
    parts = [_by_sku(p) for p in per]
    seen = set()
    windows = [_window(p, cells, set(members), fixed, seen) for p, cells in zip(periods, per, strict=True)]
    adjacent, opposite = [], []
    for i, (a, b) in enumerate(pairwise(windows)):
        eligible = set(members).difference(a.incomplete, b.incomplete)
        adjacent.append(decompose_price_mix(i, parts[i], parts[i + 1], eligible))
        if _opposed(_diff(a.observed_price, b.observed_price), _diff(a.fixed_price, b.fixed_price)):
            opposite.append(i)
    common = _common_steps(parts, fixed)
    names = sorted(set(members.values()), key=lambda n: n or "")
    deleted = check_single_model_dependence(parts, fixed, members, names)
    benchmark = [r for r in source if r.sku in fixed_all]
    category_parts = [_by_sku(r for r in benchmark if r.week in p) for p in periods]
    groups = {g.market: g for g in ch.groups}
    result = []
    for j, name in enumerate(names):
        matched, fixed_amounts = _trajectory(parts, fixed, members, name)
        if name in groups:
            group = groups[name]
            require(tuple(p.within_brand_revenue_pct for p in group.periods) == matched.shares
                    and group.revenue_mix_shift == matched.shift, "品牌同款市场构成与分期份额不一致")
        all_rows, _ = _trajectory(parts, members.keys(), members, name)
        control, amounts = _trajectory(category_parts, fixed_all, category, name)
        changes = sorted(item.sku for item in deleted if _directions(item.markets[j]) != _directions(matched))
        same = matched.shift in ("toward", "away") and _directions(control)[1] == _directions(matched)[1]
        result.append(MarketCheck(fixed=matched, fixed_current_amount=fixed_amounts[-1],
                                  observed=all_rows, category=control, category_amounts=amounts,
                                  category_skus=sum(category[s] == name for s in fixed_all),
                                  market_in_step=same, sample_conflict=_contradict(all_rows, matched),
                                  action_skus=[s for s in actions.any_skus if members[s] == name], sensitive_skus=changes))
    return ChannelCheck(channel=ch.channel, rows=rows, windows=windows, adjacent=adjacent, common=common,
                        markets=result, category_fixed_count=len(fixed_all),
                        category_totals=[_amount(r for r in benchmark if r.week in p) for p in periods],
                        category_evidence_sha256=_digest(benchmark), opposite_samples=opposite,
                        without_leader=deleted, price_sensitive_skus=[x.sku for x in deleted if _prices(x.steps) != _prices(common)])


def strategy_checks(snapshot, study, profile, periods, channels, observed):
    members = {m.market.sku: m.market.market for m in profile.members}
    category = {m.sku: m.market for m in market_members(study, MarketSlice(market=profile.market))}
    require(len(members) == len(profile.members) and all(
        m.market.sku in (snapshot.catalog.grant.own if m.role == "own" else snapshot.catalog.grant.competitors)
        for m in profile.members), "品牌策略的角色或机型不一致")
    labels = [c.channel for c in channels]
    require(labels and len(set(labels)) == len(labels) and set(labels) <= set(study.channels), "渠道与成交范围不符")
    actions = audit_action_overlap(observed, periods)
    checks = [_channel(snapshot, periods, ch, members, category, actions) for ch in channels]
    valid = []
    for ch in checks:
        comparable = [m.fixed for m in ch.markets if m.fixed.shift != "unavailable"]
        if not profile.market and len(comparable) > 1:
            valid.extend(comparable)
    return StrategyChecks(channels=checks, actions=actions, comparable=len(valid),
                          sustained=sum(d.shift in ("toward", "away") for d in valid))
