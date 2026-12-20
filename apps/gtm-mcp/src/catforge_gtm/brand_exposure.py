"""BA-02 cohorts, counterevidence and comparable brand exposure."""

from decimal import Decimal, localcontext
from typing import Literal

from .catalog import Digest, Record, Text, canonical_hash, require
from .environment_changes import difference
from .market_size import share


class PeriodBasis(Record):
    weeks: tuple[Text, ...]
    market_units: Decimal | None
    market_revenue: Decimal | None
    brand_units: Decimal | None
    brand_revenue: Decimal | None
    share_pct: Decimal | None
    evidence_sha256: Digest


class ExposureBasis(Record):
    market_skus: int
    brand_skus: int
    own_skus: int
    members_sha256: Digest
    brand_sha256: Digest
    periods: tuple[PeriodBasis, ...]
    evidence_sha256: Digest


class Exclusion(Record):
    sku: Text
    model: Text
    own: bool
    revenue: tuple[Decimal, ...]
    remaining_pct: tuple[Decimal | None, ...]
    still_declining: bool | None
    evidence_ids: tuple[Text, ...]


class GroupDecline(Record):
    sku: Text
    model: Text
    own: bool
    previous: Decimal
    current: Decimal
    evidence_ids: tuple[Text, ...]


class RiskDecision(Record):
    channel: Text
    kind: Literal["market", "battlefield", "need"]
    market_name: Text | None
    key: Text
    label: Text
    members: int
    matched: ExposureBasis
    three: ExposureBasis | None
    exposure_cny: Decimal | None
    latest_share_change_pp: Decimal | None
    biggest_declines: tuple[GroupDecline, ...]
    exclusions: tuple[Exclusion, ...]
    urgency: Literal["check_sample", "persistent", "sensitive", "watch", "recovered", "none"]
    capture: Literal["captured", "lagging", "unknown", "short_only", "none"]
    group_delta: Decimal | None
    weight_delta_pp: Decimal | None
    short_conflict: bool
    reporting_conflict: bool
    next_check: Text
    signal_sha256: Digest


class ChannelReview(Record):
    channel: Text
    risk: int | None
    opportunity: int | None
    overlap_skus: int
    missing_brand_groups: int


def cohort(rows, members, windows):
    weeks = [w for window in windows for w in window]
    return {sku for sku in members if all((sku, w) in rows for w in weeks)} if all(windows) else set()


def exposure_basis(rows, members, brands, own, windows, path):
    keys = cohort(rows, members, windows)
    selected = keys & brands
    periods, ids = [], []
    for weeks in windows:
        points = [rows[sku, week] for sku in sorted(keys) for week in weeks]
        target = [r for r in points if r.sku in selected]
        evidence = [r.evidence_id for r in points]
        ids.extend(evidence)
        sales = sum(r.amount for r in points) if points else None
        brand = sum(r.amount for r in target) if target else None
        periods.append(PeriodBasis(weeks=weeks, market_units=sum(r.quantity for r in points) if points else None,
                                   brand_units=sum(r.quantity for r in target) if target else None,
                                   market_revenue=sales, brand_revenue=brand, share_pct=share(brand, sales),
                                   evidence_sha256=canonical_hash(evidence)))
    require((len(keys), len(selected), tuple(p.share_pct for p in periods), canonical_hash(ids)) ==
            (path.market_skus, path.brand_skus, path.share_pct, path.evidence_sha256), "同组份额与周证据不一致")
    return ExposureBasis(market_skus=len(keys), brand_skus=len(selected), own_skus=len(selected & own),
                         members_sha256=canonical_hash(sorted(keys)), brand_sha256=canonical_hash(sorted(selected)),
                         periods=periods, evidence_sha256=path.evidence_sha256), selected


def _exclusions(rows, selected, names, own, basis):
    # Remove each tied leader separately, on both sides of all three ratios.
    amounts = {s: tuple(sum(rows[s, w].amount for w in p.weeks) for p in basis.periods) for s in selected}
    largest = max(v[-1] for v in amounts.values())
    for sku in sorted(s for s, values in amounts.items() if values[-1] == largest):
        remaining = tuple(share(p.brand_revenue - x, p.market_revenue - x) if len(selected) > 1 else None
                          for p, x in zip(basis.periods, amounts[sku], strict=True))
        declining = None if None in remaining else remaining[0] > remaining[1] > remaining[2]
        yield Exclusion(sku=sku, model=names[sku], own=sku in own, revenue=amounts[sku], remaining_pct=remaining,
                        still_declining=declining,
                        evidence_ids=[rows[sku, w].evidence_id for p in basis.periods for w in p.weeks])


def _last_change(rows, members, brands, now):
    if len(now) < 2:
        return None
    points = []
    for week in now[-2:]:
        points.append(share(sum(rows[s, week].amount for s in brands) if brands else None,
                            sum(rows[s, week].amount for s in members)))
    return difference(points[1], points[0])


def _declines(rows, selected, names, own, prior, now):
    losses = []
    for sku in sorted(selected):
        before = sum(rows[sku, w].amount for w in prior)
        current = sum(rows[sku, w].amount for w in now)
        if current < before:
            losses.append(GroupDecline(sku=sku, model=names[sku], own=sku in own, previous=before, current=current,
                                       evidence_ids=[rows[sku, w].evidence_id for w in prior + now]))
    largest = max((x.previous - x.current for x in losses), default=None)
    return tuple(x for x in losses if x.previous - x.current == largest)


def _advice(urgency, capture, own):
    if urgency == "check_sample":
        return "先复核两期与三期名单、周报和末周恢复，暂不按差额安排动作。"
    if urgency == "sensitive":
        return "先核首款在售与报送，再看去掉该款后能否复现。"
    if urgency == "persistent":
        return "下一等长窗仍降就核主力供给与覆盖，回到参照份额或以上转观察。"
    if urgency == "watch":
        return "先跟踪下一等长窗，不能凭一次下滑断言持续。"
    if urgency == "recovered":
        return "下一等长窗复核回升能否维持。"
    if capture == "captured" and own:
        return "下一等长窗再核组额与占比，任一不再上升就撤下扩张线索。"
    if capture == "short_only":
        return "仅短窗双升，等待下一等长窗。"
    return "先补同渠道报送和品牌在售证据，再核承接。"


def assess_group(group, channel, signal, rows, names, own, windows):
    prior, now = windows[-2:]
    members, brands = set(group.members), set(names)
    pair, pair_brand = exposure_basis(rows, members, brands, own, (prior, now), signal.matched_brand)
    before, current = pair.periods
    fixed = channel.reporting.groups[0]
    market = channel.market
    require(fixed.status == "matched" and fixed.members_sha256 == pair.members_sha256 and
            (pair.market_skus, before.market_units, current.market_units, before.market_revenue,
             current.market_revenue) == (market.comparable_skus, market.previous_units, market.current_units,
                                         market.previous_revenue, market.current_revenue),
            "品牌风险与经营环境同款分母不一致")
    triple, tests, gap = None, (), None
    if signal.persistent:
        triple, selected = exposure_basis(rows, members, brands, own, windows, signal.persistent)
    change = signal.brand_share_delta_pp
    keys = cohort(rows, members, (prior, now))
    latest = _last_change(rows, keys, pair_brand, now)
    short = channel.contrast
    conflict = bool(short and short.common_reversed_metrics)
    reporting = bool(channel.reporting.conflicts)
    urgency = "none"
    if "persistent_share_loss" in signal.flags:
        _, ref, end = triple.periods
        with localcontext() as ctx:
            ctx.prec = 64
            gap = (ref.brand_revenue * end.market_revenue - end.brand_revenue * ref.market_revenue) / ref.market_revenue
        tests = tuple(_exclusions(rows, selected, names, own, triple))
        if change is None or change >= 0 or reporting or latest is not None and latest > 0:
            urgency = "check_sample"
        elif any(t.still_declining is not True for t in tests):
            urgency = "sensitive"
        else:
            urgency = "persistent"
    elif "share_loss_watch" in signal.flags:
        urgency = "watch"
    elif triple and group.kind != "need" and None not in signal.persistent.share_pct:
        a, b, c = signal.persistent.share_pct
        if a > b < c:
            urgency = "recovered"
    capture = "none"
    if "growing_scope" in signal.flags:
        if change is None:
            capture = "unknown"
        elif change < 0:
            capture = "lagging"
        else:
            capture = "captured" if current.brand_revenue > before.brand_revenue else "unknown"
    elif short and short.short_only_expansion:
        capture = "short_only"
    return RiskDecision(channel=channel.channel, kind=group.kind, market_name=group.market_name, key=group.key,
                        label=group.label, members=len(members), matched=pair, three=triple, exposure_cny=gap,
                        biggest_declines=_declines(rows, pair_brand, names, own, prior, now),
                        latest_share_change_pp=latest, exclusions=tests, urgency=urgency, capture=capture,
                        group_delta=market.revenue_delta, weight_delta_pp=market.share_delta_pp,
                        short_conflict=conflict, reporting_conflict=reporting,
                        next_check=_advice(urgency, capture, pair.own_skus),
                        signal_sha256=canonical_hash(signal.model_dump(mode="json")))


RISK_ORDER = ("check_sample", "persistent", "sensitive", "watch", "recovered", "none")
CAPTURE_ORDER = ("captured", "lagging", "unknown", "short_only", "none")


def risk_priority(d):
    periods = d.three.periods if d.exposure_cny is not None else d.matched.periods
    before, now = periods[-2:]
    return (RISK_ORDER.index(d.urgency), -(d.exposure_cny or 0), -(now.market_revenue or 0),
            difference(now.share_pct, before.share_pct) or 0, d.kind, d.market_name or "", d.key)


def growth_priority(d):
    return (CAPTURE_ORDER.index(d.capture), d.reporting_conflict or d.short_conflict,
            -(d.group_delta or 0), -(d.weight_delta_pp or 0), d.kind, d.market_name or "", d.key)


def review_channel(decisions, channel, groups):
    indexes = [i for i, d in enumerate(decisions) if d.channel == channel]
    risk = min((i for i in indexes if decisions[i].urgency != "none"),
               key=lambda i: risk_priority(decisions[i]), default=None)
    opportunity = min((i for i in indexes if i != risk and decisions[i].capture != "none"),
                      key=lambda i: growth_priority(decisions[i]), default=None)
    overlap = len(groups[risk] & groups[opportunity]) if risk is not None and opportunity is not None else 0
    return ChannelReview(channel=channel, risk=risk, opportunity=opportunity, overlap_skus=overlap,
                         missing_brand_groups=sum(not decisions[i].matched.brand_skus for i in indexes))
