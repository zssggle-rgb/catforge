"""Separate evidence of substitution, sustained sales and temporary warnings."""
from decimal import Decimal

from .business_watch import WATCH_BAND
from .catalog import Record, Text
from .competition_metrics import ratio
from .public_report import price, qty


class Rival(Record):
    sku: Text
    product: Text
    signals: tuple[Text, ...] = ()
    commercial: Text
    grounds: tuple[Text, ...]
    comparison: Text
    implication: Text


def comparable(own, peer):
    return peer.gap is not None and all(
        not t.missing and len(t.weekly_units) == 8 and None not in t.weekly_units
        and t.previous is not None and t.current is not None and t.current > 0
        and t.price is not None and t.price > 0 for t in (own, peer))


def joint_decline(own, peer):
    """Name the shared window, including the three weeks behind a relative watch."""
    if weakening(own) and weakening(peer):
        return "末周较前一周"
    if all(t.weekly_units[-1] < t.weekly_units[-3] for t in (own, peer)):
        return "近三周首末相比"
    if own.current < own.previous and peer.current < peer.previous:
        return "近四周较上期"
    return None


def gaining(own, peer):
    """Positive volume growth and a stronger position, even before overtaking."""
    return peer.current - peer.previous > max(0, own.current - own.previous)


def _periods(t):
    units = f"销量由{qty(t.previous)}变为{qty(t.current)}" if t.previous is not None else f"本期售出{qty(t.current)}"
    if t.price is None:
        return units + "，本期无可比均价。"
    change = f"由{price(t.previous_price)}变为" if t.previous_price is not None else ""
    return units + f"，成交均价{change}{price(t.price)}。"


def _last_week(t):
    before = t.weekly_units[-2]
    return f"{qty(before)}→{qty(t.latest)}" if before is not None else qty(t.latest)


def _price_position(gap):
    return ("低" if gap > 0 else "高") + price(abs(gap)) if gap else "持平"


def _sales_position(gap):
    return ("领先" if gap > 0 else "落后") + qty(abs(gap)) if gap else "持平"


def movement(book, peer):
    own = book.trades[0]
    if not comparable(own, peer):
        if not own.missing and not peer.missing and 0 in (own.current, peer.current):
            subject = "双方" if peer.current == own.current else "对方" if not peer.current else "本款"
            return subject + "本期销量为零，无法对照成交均价。"
        return "两期成交记录不全或缺少可比均价，保留产品比较。"
    lines = [_periods(peer)]
    if peer.previous_gap is None:
        lines.append("与本款相比，本期均价" + _price_position(peer.gap) + "。")
    else:
        flip = "，价格位置反转" if peer.previous_gap * peer.gap < 0 else ""
        lines.append(f"相比本款，上期均价{_price_position(peer.previous_gap)}，本期{_price_position(peer.gap)}{flip}。")
    previous = peer.previous - own.previous
    now = peer.current - own.current
    lines.append(f"销量上期{_sales_position(previous)}，本期{_sales_position(now)}。")
    if now == previous:
        lines.append("双方销量差未变。")
    elif peer.previous_gap is not None and peer.gap < 0 <= peer.previous_gap and now > previous >= 0:
        lines.append("本款转为更便宜，对方的销量优势却扩大了。")
    elif peer.previous_gap is not None and peer.gap > peer.previous_gap > 0 and previous > now > 0:
        lines.append("对方的价格优势扩大，销量优势却缩小了。")
    if peer.latest is not None and own.latest is not None:
        latest_price = f"，均价{_price_position(peer.latest_gap)}" if peer.latest_gap is not None else ""
        lines.append(f"最近两周{_last_week(peer)}，末周销量{_sales_position(peer.latest - own.latest)}{latest_price}。")
    return "".join(lines)


def _without_peak(week, peer, own, their_rest, our_rest):
    gap = peer.current - own.current
    rest = their_rest - our_rest
    if not rest:
        result = "销量持平"
    else:
        lead = "反而领先" if gap * rest < 0 else "仍领先" if gap else "领先"
        result = ("对方" if rest > 0 else "本款") + lead + qty(abs(rest))
        if gap * rest > 0 and abs(rest) < abs(gap):
            result += f"，单看该周两款相差{qty(abs(gap - rest))}"
    return f"双方同时剔除{week}，对方售出{qty(their_rest)}，本款售出{qty(our_rest)}，{result}。"


def comparison(book, peer, status):
    own = book.trades[0]
    if not comparable(own, peer):
        return status.response
    conclusion = []
    if peer.peak_excluded is not None and own.peak_excluded is not None and book.peak_week:
        peak_units = peer.current - peer.peak_excluded
        if peak_units * 2 > peer.current:
            conclusion.append(f"对方在{book.peak_week}售出{qty(peak_units)}，占本期过半。")
        conclusion.append(_without_peak(book.peak_week, peer, own, peer.peak_excluded, own.peak_excluded))
    # A rival's surge can fall in a different week. Remove that same week on
    # both sides and never compare two independently trimmed periods.
    recent = peer.weekly_units[-4:]
    if len(book.weeks) == 8 and max(recent) * 2 > peer.current:
        offset = recent.index(max(recent)) + 4
        week = book.weeks[offset]
        if week != book.peak_week:
            conclusion.append(f"对方过半销量集中于{week}。")
            conclusion.append(_without_peak(week, peer, own, peer.current - max(recent),
                                            own.current - own.weekly_units[offset]))
    if status.role == "双方回落":
        conclusion.append(status.finding)
    elif own.current < own.previous and peer.current < peer.previous:
        conclusion.append("双方四周销量都在回落，不能据相对差距变化认定需求转向。")
    scenario = next((s for s in book.scenarios if s.comparison_sku == peer.sku), None)
    if scenario and scenario.minimum_units > own.current:
        conclusion.append(f"若跟至{price(scenario.price)}，维持本期销售额至少需售{qty(scenario.minimum_units)}，"
                          f"增加{qty(scenario.minimum_units - own.current)}。")
    conclusion.append(status.response)
    return "".join(conclusion)


def weakening(trade):
    if len(trade.weekly_units) < 2:
        return False
    prev, latest = trade.weekly_units[-2:]
    return prev is not None and latest is not None and latest < prev


def standing(book):
    own = book.trades[0]
    if own.current is None:
        return "本款近期成交记录不全，不据此推断销量变化。"
    words = ["本款" + _periods(own)]
    if own.latest is not None and len(own.weekly_units) >= 2:
        words.append(f"最近两周销量{_last_week(own)}。")
    if book.peak_week and book.peak_pct is not None:
        words.append(f"{book.peak_week}占本期销量的{book.peak_pct}%。")
    if not any(t.missing or t.previous is None or t.current is None for t in book.trades):
        a = ratio(own.previous, sum(t.previous for t in book.trades))
        b = ratio(own.current, sum(t.current for t in book.trades))
        if None not in (a, b):
            last = (ratio(own.latest, sum(t.latest for t in book.trades))
                    if all(t.latest is not None for t in book.trades) else None)
            end = f"，末周为{last}%" if last is not None else ""
            words.append(f"所选{len(book.trades)}款中，本款销量占比由{a}%变为{b}%{end}。")
            if book.samples:
                u, v, _ = book.samples[0].own_share_pct
                if None not in (u, v) and (b-a)*(v-u) < 0:
                    words.append("所选对手与同档样本的变化方向相反，不能把局部排名变化推广到整个市场。")
    if book.samples:
        sample = book.samples[0]
        a, b, last = sample.own_share_pct
        if None not in (a, b):
            end = f"，末周为{last}%" if last is not None else ""
            words.append(f"在{sample.label}的{sample.count}款固定样本中，本款销量份额由{a}%变为{b}%{end}。")
    if book.scenarios and any(comparable(own, t) for t in book.trades[1:]):
        if not any(s.comparison_sku for s in book.scenarios):
            cuts = "，".join(f"降{price(s.cut)}需售{qty(s.minimum_units)}" for s in book.scenarios)
            words.append(f"按本款均价假设降价，{cuts}。")
        words.append("价格情景只计算维持销售额所需的销量，不预测销量或利润。")
    return "".join(words)


def roles(study, market, decisions=()):
    book = study.price_volume_analysis
    own, *peers = book.trades
    observations = {m.sku: m for m in market}
    links = {r.sku: r for r in study.competitor_roles}
    complete = [p for p in peers if comparable(own, p)]
    leading = [p for p in complete if p.current > own.current]
    nearest = min(leading, key=lambda t: (abs(t.gap), -t.current, t.sku), default=None)
    scale = max((p.current for p in leading), default=None)
    closest = min((abs(t.gap) for t in complete), default=None)
    limited = {s for s, o in observations.items() if o.role in ("双方回落", "集中周观察")}
    contenders = [t for t in leading if t.sku not in limited]
    front = min(contenders, key=lambda t: (abs(t.gap), -t.current, t.sku), default=None)
    if contenders and all(t.gap < 0 for t in contenders):
        # A growing near-budget rival can widen its lead even while our sales rise.
        rising = [t for t in contenders if abs(t.gap) <= own.price * WATCH_BAND and gaining(own, t)]
        front = (min(rising, key=lambda t: (abs(t.gap), -t.current, t.sku)) if rising else
                 min(contenders, key=lambda t: (-t.current, abs(t.gap), t.sku)))
    # Require two-sided support. Ties are resolved on product coverage, never by input order.
    subst = [r for r in links.values() if r.direct and r.reverse_direct]

    defended = {kind: {s for d in decisions if d.kind == kind for s in d.subjects}
                for kind in ("主推", "守住")}
    # A single cited feature cannot promote a less complete substitute over a rival
    # with strictly stronger evidence in both directions.
    def dominated(r):
        return any(p.direct > r.direct and p.reverse_direct > r.reverse_direct and
                   len(p.shared) >= len(r.shared) for p in subst)

    def defended_pair(r):
        return all(r.sku in ids for ids in defended.values())

    def fit(r):
        forward = ratio(r.direct, len(r.forward)) or 0
        reverse = ratio(r.reverse_direct, len(r.reverse)) or 0
        return (not dominated(r), defended_pair(r), min(forward, reverse), forward, len(r.shared), reverse)

    best = max(map(fit, subst), default=None)

    def rank(t):
        r = links[t.sku]
        if t not in complete:
            return (True, not (r in subst and fit(r) == best), t.sku)
        return (False, t.sku in limited, t is not front, t is not nearest,
                t not in leading or t.current != scale,
                not (r in subst and fit(r) == best), t.gap is None or t.gap <= 0,
                -(t.current or Decimal(0)), t.sku)

    for t in sorted(peers, key=rank):
        r, m = links[t.sku], observations[t.sku]
        reasons = list(r.reasons)
        if r in subst and fit(r) == best:
            product = "核心产品对手"
            reasons.append("同时回应主推与重点防守的选购问题，且双方均有直接对应的购买理由"
                           if defended_pair(r) else "双方主要购买理由均有直接回应，双向覆盖处在本组前列")
        elif r.direct and not r.reverse_direct:
            product = "单向产品对照"
            reasons.append("对方回应了本款的主要需求，反向同条件依据不足")
        elif r.reverse_direct and not r.direct:
            product = "单向产品对照"
            reasons.append("本款回应了对方的主要需求，反向同条件依据不足")
        elif r.direct:
            product = "相近需求对手"
        elif r.distinct:
            product = "专项功能标杆"
        else:
            product = "产品观察"
        if t.sku in limited:
            commercial = "短期波动"
        elif t is nearest:
            commercial = "低价成交对手" if t.gap > 0 else "成交对手"
            reasons.append("销量高于本款的可比机型中成交均价最接近")
        elif t in leading and t.current == scale:
            commercial = "规模对手"
        else:
            commercial = m.role
        signals = []
        if t in complete and abs(t.gap) == closest:
            signals.append("成交价最接近")
            reasons.append("在所选且成交完整的机型中均价最接近")
        if t in leading and t.current == scale:
            signals.append("规模对手")
        if m.role in ("价格防御", "增长跟踪", "双方回落", "连续竞争压力", "集中周观察", "高价标杆"):
            signals.append(m.role)
        if t is front and gaining(own, t):
            reasons.append("销量高于本款，且本期增量超过本款")
        yield Rival(sku=t.sku, product=product, commercial=commercial,
                    signals=tuple(v for v in signals if v != commercial),
                    grounds=tuple(reasons), comparison=movement(book, t),
                    implication=comparison(book, t, m))
