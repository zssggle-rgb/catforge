"""Current trading evidence within the authorised, outgoing main tracking list."""

import re
from decimal import Decimal

from .business_performance import BusinessPerformance, Period, WindowChange, read_business_performance, summarize_period
from .catalog import Record, Selector, Text, canonical_hash, known, require
from .manager_brief import name
from .retail import monday, series

# A transparent watch band, not a new competitor rule or a measure of substitution.
WATCH_BAND = Decimal("0.10")


class Reference(Record):
    sku: Text
    model: Text
    rank: int
    shared: tuple[Text, ...]
    change: WindowChange
    gap: Decimal
    previous_gap: Decimal | None
    near: bool
    active_weeks: int


class ChannelWatch(Record):
    channel: Text
    subject: WindowChange
    latest_units: Decimal | None
    active_weeks: int
    ordered: tuple[Reference, ...]
    missing: tuple[Text, ...]
    detail: Text


class Watch(Record):
    sku: Text
    version: Text
    edition: Text
    channels: tuple[ChannelWatch, ...]


class SiblingCheck(Record):
    sku: Text
    model: Text
    channel: Text
    shared: tuple[Text, ...]
    previous: Period
    current: Period
    detail: Text


def sibling_check(snapshot, subject, target):
    """Find a counterexample, not an inferred series or a causal substitution."""
    catalog, pack = snapshot.catalog, snapshot.category_pack
    product = subject.identity
    card = pack.cards[product.sku]
    if not target or not known(product.brand) or not card.get("segment"):
        return None
    a, b = target.subject.previous, target.subject.current
    if not a.units or not b.units or a.units == b.units:
        return None
    leads = {k for k, f in card["fields"].items() if f["level"] == "lead"}
    candidates = []
    for sku in sorted(catalog.grant.own - {product.sku}):
        other = pack.cards.get(sku)
        if not other or other.get("segment") != card["segment"] or catalog.products[sku].brand != product.brand:
            continue
        shared = [pack.topics[k] for k in sorted(leads) if k in pack.topics and
                  other["fields"].get(k, {}).get("level") == "lead"]
        if not shared:
            continue
        points = series(snapshot, sku, target.channel, include_totals=False).channels.get(target.channel, ())
        current = summarize_period(points, monday(b.last_week), 4)
        gap = _gap(b, current)
        if gap is None or abs(gap) > b.average_cny * WATCH_BAND:
            continue
        previous = summarize_period(points, monday(a.last_week), 4)
        if _gap(a, previous) is None or (current.units - previous.units) * (b.units - a.units) >= 0:
            continue
        model = name(catalog.products[sku])
        detail = (f"{target.channel}同品牌同市场的{model}也主打{shared[0]}，本期均价差在10%以内。"
                  f"本款{a.units:,}→{b.units:,}台，对方{previous.units:,}→{current.units:,}台，"
                  f"两款合计{a.units + previous.units:,}→{b.units + current.units:,}台。反向变化不能证明分流。")
        record = SiblingCheck(sku=sku, model=model, channel=target.channel, shared=shared,
                              previous=previous, current=current, detail=detail)
        candidates.append((abs(gap), -abs(current.units - previous.units), sku, record))
    return min(candidates)[-1] if candidates else None


def _gap(left, right):
    if (left.first_week, left.last_week) != (right.first_week, right.last_week):
        return None
    if any(p.expected_weeks != 4 or p.reported_volume_weeks != 4 or p.reported_revenue_weeks != 4
           or not p.units or p.units <= 0 or not p.average_cny or p.average_cny <= 0 for p in (left, right)):
        return None
    return left.average_cny - right.average_cny


def _explain(subject, ordered, missing):
    window = subject.current
    label = f"{window.first_week}–{window.last_week}"
    if not ordered:
        return label + "未找到同渠道同期量价完整、可比的主要跟踪款，暂不指定重点。"
    first = ordered[0]
    if first.active_weeks < 2:
        return (f"{label}主要跟踪款均缺连续成交依据，{first.model}仅有{first.active_weeks}周产生销量，"
                "先查在售和活动记录，暂不拿零星成交定价。")
    why = ("至少两周有销量的款中，本款均价上下10%内销量最高" if first.near else
           "至少两周有销量的款中，无同价带对手，选价差最小者（同价带按本款均价上下10%）")
    body = (f"{label}先看{first.model}（主榜第{first.rank}），{why}。"
            f"本款{window.units:,}台、均价{window.average_cny:,.2f}元，对方{first.change.current.units:,}台、"
            f"均价{first.change.current.average_cny:,.2f}元。本款减对方均价差")
    body += (f"由前四周{first.previous_gap:+,.2f}元变为" if first.previous_gap is not None else "为")
    body += f"{first.gap:+,.2f}元。"
    if first.previous_gap is not None:
        body += (f"本款均价变动{subject.average_change_cny:+,.2f}元，对方{first.change.average_change_cny:+,.2f}元。"
                 f"对方销量由{first.change.previous.units:,}台变为{first.change.current.units:,}台。")
        if first.change.previous.units < subject.previous.units and first.change.current.units > window.units:
            body += "对方由销量较低转为超过本款，需核对双方在售和活动时间。"
    if first.shared:
        body += "共同主打" + "、".join(first.shared[:2]) + "。"
    else:
        body += "未见共同主打，作为价格参照。"
    scale = min((p for p in ordered if p.active_weeks >= 2), key=lambda p: (-p.change.current.units, p.rank))
    if scale != first and scale.change.current.units > first.change.current.units:
        body += f"另看成交规模更大的{scale.model}（{scale.change.current.units:,}台），价差{scale.gap:+,.2f}元。"
    if missing:
        body += f"另有{len(missing)}款缺可比量价。"
    return body


def _active(product, channel):
    period = product.channel_trends[channel].recent.current
    return sum(1 for p in product.retail.channels.get(channel, ())
               if period.first_week <= p.week <= period.last_week and p.units and p.units > 0)


def channel_watch(pack, channel, subject, entries):
    change = subject.channel_trends[channel].recent
    rows, missing = [], []
    for sku, (edge, peer) in entries.items():
        trend = peer.channel_trends.get(channel)
        gap = _gap(change.current, trend.recent.current) if trend else None
        if gap is None:
            missing.append(sku)
            continue
        rows.append(Reference(sku=sku, model=name(peer.identity), rank=edge["rank"], active_weeks=_active(peer, channel),
                              shared=[pack.topics[t] for t in edge["joint"] if t in pack.topics],
                              change=trend.recent, gap=gap,
                              previous_gap=_gap(change.previous, trend.recent.previous),
                              near=abs(gap) <= change.current.average_cny * WATCH_BAND))
    rows.sort(key=lambda r: (r.active_weeks < 2, not r.near, -r.change.current.units if r.near else abs(r.gap),
                             abs(r.gap), r.rank, r.sku))
    return ChannelWatch(channel=channel, subject=change, ordered=rows, missing=missing,
                        active_weeks=_active(subject, channel), latest_units=subject.channel_trends[channel].latest.current.units,
                        detail=_explain(change, rows, missing))


def watch(snapshot, subject: BusinessPerformance, *, pool=None) -> Watch | None:
    pack = snapshot.category_pack
    grant = snapshot.catalog.grant
    sku = subject.identity.sku
    if not pack or not grant.evidence or sku not in pack.cards:
        return None
    require(subject.version == snapshot.version and subject.scope == snapshot.scope and
            subject.weekly_edition == snapshot.weekly_edition, "量价与主榜版本不匹配")
    own = subject.role == "own"
    require(sku in (grant.own if own else grant.competitors), "主款超出授权")
    entries = {}
    for other, edge in pack.cards[sku]["tracking"].items():
        if other not in (grant.competitors if own else grant.own) or (pool is not None and other not in pool):
            continue
        peer = read_business_performance(snapshot, Selector(role="competitor" if own else "own", value=other),
                                         channel=subject.channels[0] if len(subject.channels) == 1 else None,
                                         version=snapshot.version)
        entries[other] = (edge, peer)
    channels = [channel_watch(pack, c, subject, entries) for c in subject.channel_trends]
    snapshot.check_current()
    return Watch(sku=sku, version=snapshot.version, edition=pack.edition, channels=channels)


def relationship_brief(snapshot, query):
    """Keep the graph order intact. Bind added weekly evidence to the follow-up ID."""
    from .category_reports import Study, relations
    from .research import Draft, part, present

    if (query.view == "choices" or query.own_skus or not snapshot.catalog.grant.evidence or
            not re.search("盯|重点关注|重点跟踪|优先看|先看谁|最该关注|重点看", query.prompt or "")):
        return relations(snapshot, query, private=True)
    request = query.model_copy(update={"with_evidence": True, "follow_up": None})
    original = relations(snapshot, request, private=True)
    full = Study.model_validate(original.record)
    if len(original.subjects) > 1 or not full.category["primary"]:
        return relations(snapshot, query, private=True)
    selector = Selector(role="own" if query.own else "competitor", value=query.own or query.competitor)
    subject = read_business_performance(snapshot, selector, version=snapshot.version, channel=query.trade_channel)
    observed = watch(snapshot, subject, pool=full.category["primary"])
    if not observed or not observed.channels:
        return relations(snapshot, query, private=True)
    evidence = dict(full.category, operating_watch=observed.model_dump(mode="json"))
    full = full.model_copy(update={"category": evidence, "analysis_id": canonical_hash(evidence)})
    sections = [part(row.channel + "本周先看", row.detail, f"/category/operating_watch/channels/{i}")
                for i, row in enumerate(observed.channels)]
    draft = Draft(headline=original.headline + "本周按最近四周成交分渠道选重点，不改变主榜名次。",
                  subjects=original.subjects, focus=original.focus, sections=(*sections, *original.sections),
                  options=original.options, checks=original.next_checks, answers=original.follow_ups)
    return present(full, query, "CR-05", lambda *_: draft)
