"""Separate evidence of substitution, sustained sales and temporary warnings."""
from decimal import Decimal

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


def movement(book, peer):
    own = book.trades[0]
    if own.current is None or peer.current is None:
        return "近期部分周次缺报，保留产品比较。"
    lines = [f"本期{qty(peer.current)}，均价{price(peer.price)}。"] if peer.price is not None else [
        f"本期{qty(peer.current)}。"]
    if peer.previous is not None and peer.previous != peer.current:
        change = peer.current - peer.previous
        lines.append(f"较上期{'增加' if change > 0 else '减少'}{qty(abs(change))}。")
    if peer.gap is not None:
        if peer.gap:
            lines.append(f"比本款{'低' if peer.gap > 0 else '高'}{price(abs(peer.gap))}。")
        else:
            lines.append("两款均价持平。")
        if peer.previous_gap is not None and peer.previous_gap * peer.gap < 0:
            lines.append(f"上期该款{'便宜' if peer.previous_gap > 0 else '贵'}{price(abs(peer.previous_gap))}，价格位置反转。")
    if peer.latest_gap is not None and peer.latest_gap != peer.gap and peer.latest_gap:
        lines.append(f"末周该款{'便宜' if peer.latest_gap > 0 else '贵'}{price(abs(peer.latest_gap))}。")
    return "".join(lines)


def comparison(book, peer, status):
    own = book.trades[0]
    if own.current is None or peer.current is None:
        return status.response
    conclusion = []
    gap = peer.current - own.current
    if peer.peak_excluded is not None and own.peak_excluded is not None and book.peak_week:
        rest = peer.peak_excluded - own.peak_excluded
        if gap * rest < 0:
            conclusion.append(f"剔除双方{book.peak_week}后，{'对方' if rest > 0 else '本款'}反而领先{qty(abs(rest))}。")
        elif rest:
            conclusion.append(f"剔除双方{book.peak_week}后，{'对方' if rest > 0 else '本款'}仍领先{qty(abs(rest))}。")
        else:
            conclusion.append(f"剔除双方{book.peak_week}后销量持平。")
    # A rival's surge can fall in a different week. Remove that same week on
    # both sides and never compare two independently trimmed periods.
    if peer.current and len(peer.weekly_units) == len(own.weekly_units) == len(book.weeks) == 8:
        recent = peer.weekly_units[-4:]
        if None not in recent and max(recent)*2 > peer.current:
            offset = recent.index(max(recent)) + 4
            week = book.weeks[offset]
            if week != book.peak_week and own.weekly_units[offset] is not None:
                their_rest = peer.current - max(recent)
                our_rest = own.current - own.weekly_units[offset]
                conclusion.append(f"对方过半销量集中于{week}。双方同时剔除该周，"
                                  f"对方售出{qty(their_rest)}，本款售出{qty(our_rest)}。")
    if peer.latest is not None and own.latest is not None and peer.latest != own.latest:
        conclusion.append(f"末周{'对方' if peer.latest > own.latest else '本款'}多售{qty(abs(peer.latest-own.latest))}。")
    if peer.pressure == "watch" and weakening(peer) and weakening(own):
        conclusion.append("对方末周销量也在下降，不能据相对差距收窄认定需求转向。")
    scenario = next((s for s in book.scenarios if s.comparison_sku == peer.sku), None)
    if scenario and scenario.minimum_units > own.current:
        conclusion.append(f"若跟至该价，维持本期销售额至少需售{qty(scenario.minimum_units)}，"
                          f"增加{qty(scenario.minimum_units - own.current)}。")
    if not conclusion or not (peer.pressure == "watch" and weakening(peer) and weakening(own)):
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
    words = [f"本款售出{qty(own.current)}"]
    if own.price is not None:
        words.append(f"，成交均价{price(own.price)}")
    if own.previous is not None:
        words.append(f"，上期售出{qty(own.previous)}")
    words.append("。")
    if book.peak_week and book.peak_pct is not None:
        words.append(f"{book.peak_week}占本期销量的{book.peak_pct}%。")
    if not any(t.previous is None or t.current is None for t in book.trades):
        a = ratio(own.previous, sum(t.previous for t in book.trades))
        b = ratio(own.current, sum(t.current for t in book.trades))
        if None not in (a, b):
            words.append(f"所选{len(book.trades)}款中，本款销量占比由{a}%变为{b}%。")
            if book.samples:
                u, v, _ = book.samples[0].own_share_pct
                if None not in (u, v) and (b-a)*(v-u) < 0:
                    words.append("所选对手与同档样本的变化方向相反，不能把局部排名变化推广到整个市场。")
    if book.samples:
        sample = book.samples[0]
        a, b, last = sample.own_share_pct
        if None not in (a, b, last):
            words.append(f"在{sample.label}的{sample.count}款固定样本中，本款销量份额由{a}%变为{b}%，末周为{last}%。")
    return "".join(words)


def roles(study, market, decisions=()):
    book = study.price_volume_analysis
    own, *peers = book.trades
    observations = {m.sku: m for m in market}
    links = {r.sku: r for r in study.competitor_roles}
    comparable = [p for p in peers if p.current and p.gap is not None and not p.missing and not own.missing]
    leading = [p for p in comparable if own.current is not None and p.current > own.current]
    nearest = min(leading, key=lambda t: (abs(t.gap), -t.current, t.sku), default=None)
    scale = max((p.current for p in leading), default=None)
    closest = min((abs(t.gap) for t in comparable), default=None)
    # When all higher-volume rivals are dearer, price distance alone does not
    # determine exposure. Keep the nearest comparison but study scale first.
    front = nearest
    if leading and all(t.gap < 0 for t in leading):
        front = min(leading, key=lambda t: (-t.current, abs(t.gap), t.sku))
    # Require two-sided support. Ties are resolved on product coverage, never by input order.
    subst = [r for r in links.values() if r.direct and r.reverse_direct and
             (r.shared or r.forward_rank or r.reverse_rank)]

    defended = {d.kind: d.subjects for d in decisions if d.kind in ("主推", "守住")}
    # A single cited feature cannot promote a less complete substitute over a rival
    # with strictly stronger evidence in both directions.
    def dominated(r):
        return any(p.direct > r.direct and p.reverse_direct > r.reverse_direct and
                   len(p.shared) >= len(r.shared) for p in subst)

    def defended_pair(r):
        return len(defended) == 2 and all(r.sku in ids for ids in defended.values())

    def fit(r):
        forward = ratio(r.direct, len(r.forward)) or 0
        reverse = ratio(r.reverse_direct, len(r.reverse)) or 0
        return (not dominated(r), defended_pair(r), min(forward, reverse), forward, len(r.shared), reverse)

    best = max(map(fit, subst), default=None)

    def rank(t):
        r = links[t.sku]
        return (t is not front, t is not nearest, t.current is None or t.current != scale,
                not (r in subst and fit(r) == best), t.gap is None or t.gap <= 0,
                -(t.current or Decimal(0)), t.sku)

    for t in sorted(peers, key=rank):
        r, m = links[t.sku], observations[t.sku]
        reasons = list(r.reasons)
        if r in subst and fit(r) == best:
            product = "核心产品对手"
            reasons.append("同时回应主推与重点防守的选购问题，且双方均有直接对应的购买理由"
                           if defended_pair(r) else "双方主要购买理由均有直接回应，双向覆盖处在本组前列")
        elif r.direct and not r.reverse_direct and r.shared:
            product = "单向产品对照"
            reasons.append("对方回应了本款的主要需求，反向同条件依据不足")
        elif r.direct:
            product = "相近需求对手"
        elif r.distinct:
            product = "专项功能标杆"
        else:
            product = "产品观察"
        if t is nearest:
            commercial = "低价成交对手" if t.gap > 0 else "成交对手"
            reasons.append("销量高于本款的可比机型中成交均价最接近")
        elif scale is not None and t.current == scale:
            commercial = "规模对手"
        elif m.role == "双方回落":
            commercial = "短期波动"
        else:
            commercial = m.role
        signals = []
        if t in comparable and abs(t.gap) == closest:
            signals.append("成交价最接近")
            reasons.append("在所选且成交完整的机型中均价最接近")
        if t in leading and t.current == scale:
            signals.append("规模对手")
        if m.role in ("价格防御", "增长跟踪", "双方回落", "连续竞争压力"):
            signals.append(m.role)
        yield Rival(sku=t.sku, product=product, commercial=commercial,
                    signals=tuple(v for v in signals if v != commercial),
                    grounds=tuple(reasons), comparison=movement(book, t),
                    implication=comparison(book, t, m))
