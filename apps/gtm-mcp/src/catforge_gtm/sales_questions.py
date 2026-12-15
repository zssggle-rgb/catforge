"""Derive questions from the same authorized T5 series as the report."""

from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from .brief import Writer
from .recommendations import Suggestions
from .retail import Difference, Series, monday


def _rounded(amount):
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _money(amount):
    return f"{_rounded(amount):,.2f}"


def _delta(value):
    return f"{value:+,f}".rstrip("0").rstrip(".") if value.as_tuple().exponent < 0 else f"{value:+,}"


def _units(value):
    return _delta(abs(value)).lstrip("+")


def _price(point):
    return point.revenue / point.units


def _move(amount):
    rounded = _rounded(amount)
    if not rounded:
        return "持平"
    return f"{'上升' if rounded > 0 else '下降'} {_money(abs(rounded))} 元"


def _decompose(series):
    old, new = series.totals[-2:]
    if len(series.channels) < 2 or not old.units or not new.units or new.change_units is None:
        return None
    within = mix = Decimal(0)
    for points in series.channels.values():
        if len(points) < 2:
            return None
        a, b = points[-2:]
        if (a.week, b.week) != (old.week, new.week) or any(
                not p.units or p.revenue is None for p in (a, b)):
            return None
        share = a.units / old.units
        within += share * (_price(b) - _price(a))
        mix += _price(b) * (b.units / new.units - share)
    return within, mix


def _channel_changes(pool, w, series, period, total):
    delta = series.totals[-1].change_units
    if len(series.channels) < 2:
        return
    changes = {name: rows[-1].change_units for name, rows in series.channels.items()}
    if None in changes.values() or sum(changes.values()) != delta or not any(changes.values()):
        return
    ranked = sorted(changes, key=lambda c: (-abs(changes[c]), c))
    detail = "，".join(f"{c} {_delta(changes[c])} 台" for c in ranked)
    lead = ranked[0]
    covered = False
    if min(changes.values()) < 0 < max(changes.values()):
        title = "哪些渠道在增长，又被哪些渠道抵消了？"
        claim = f"增长和回落相抵后，净变化 {_delta(delta)} 台"
    else:
        tied = [c for c in ranked if changes[c] == changes[lead]]
        direction = "新增" if delta > 0 else "减少"
        title = f"{direction}的 {_units(delta)} 台主要来自哪里？"
        share = _money(changes[lead] * 100 / delta)
        covered = all(pool.covers_share(c, share) for c in tied)
        if len(tied) == 1 and lead in pool.seen:
            title = f"{lead}占这次{direction}量的几成？"
        claim = f"{'、'.join(tied)}{'各' if len(tied) > 1 else ''}占{direction}量的 {share}%"
    ref = w.cite(f"{period}，{detail}。总变化 {_delta(delta)} 台。{claim}。", "/own/retail", "渠道销量分解")
    pool.offer("channel_change", 4, title, f"{claim}。{period}，{detail}。", total, ref,
               anchors=("销量", "台"), conclusion=claim, addressed=covered)


def single_sales(pool: Suggestions, w: Writer, series: Series, end: str | None):
    if not series.totals:
        return
    new = series.totals[-1]
    ref = next(e.evidence_id for e in w.evidence if e.field_path == "/own/retail/totals")
    if end and end != new.week:
        pool.offer("window", 1, f"最新的 {end} 能和上一周比吗？",
                   f"所选范围最近有记录的是 {new.week}。先核实 {end} 是否缺报，不能按零销量计算。",
                   ref, w.cite(f"发布周窗口截至 {end}。", "/weekly_edition/weeks", "周批次"))
        return
    if new.change_units is None:
        gap = "、".join(new.missing_channels)
        body = f"{new.week} 缺报渠道包括{gap}，不能把部分渠道相加当作合计。" if gap else (
            f"{new.week} 缺少可比的相邻两周完整销量。先核对渠道是否齐全，不能把缺报当作零销量。")
        pool.offer("window", 2, f"{new.week} 能看出增长还是下滑吗？", body, ref)
        return
    old = series.totals[-2]
    period = f"{new.week} 对 {old.week}"
    _channel_changes(pool, w, series, period, ref)
    if not old.units:
        pool.offer("base", 1, "上周是零销量，这周的变化该怎么看？",
                   f"{period}，销量从零变为 {_units(new.units)} 台。只比较台数，不计算增长率。", ref)
    if any(not p.units or p.revenue is None for p in (old, new)):
        return
    diff = _price(new) - _price(old)
    volume = new.change_units * _price(old)
    price = diff * new.units
    amount = f"{period}，销额{_move(new.revenue - old.revenue)}。按前周均价计算，销量变化使销额{_move(volume)}，均价变化使销额{_move(price)}。"
    quantity_effect, price_effect = _rounded(volume), _rounded(price)
    if quantity_effect or price_effect:
        ref_amount = w.cite(amount, "/own/retail/totals", "先变销量再变均价的销额分解")
        same = quantity_effect * price_effect > 0 and _rounded(diff) != 0
        title = ("销量和均价一起变，哪项对销额影响更大？" if same else
                 "销量和均价反向变化，最终销额怎么变？" if quantity_effect * price_effect < 0 and _rounded(diff) else
                 "销量和均价，哪一项带动了销额变化？")
        pool.offer("revenue", 1 if same else 8, title, amount, ref, ref_amount,
                   anchors=("销额",), conclusion=amount.split("。")[1])
    split = _decompose(series)
    diff = _rounded(diff)
    if split and (diff or _rounded(split[0])):
        within, mix = split
        claim = f"按前周渠道占比，渠道内价格变化使均价{_move(within)}"
        detail = f"{period}，成交均价{_move(diff)}。{claim}。按当周价格，渠道占比变化使均价{_move(mix)}。"
        title = ("均价回落，是低价渠道占比提高了吗？" if diff < 0 else
                 "均价上涨，是高价渠道占比提高了吗？" if diff > 0 else "均价没变，渠道内价格也没变吗？")
        split_ref = w.cite(detail, "/own/retail", "渠道均价和销量构成分解")
        pool.offer("mix", 3 if _rounded(within) * _rounded(mix) < 0 else 6, title, detail + "成交均价不能证明厂家主动调价。",
                   ref, split_ref, anchors=("均价",), conclusion=claim)
    if len(series.totals) >= 3 and old.change_units is not None:
        base = series.totals[-3]
        if base.units and base.revenue is not None and diff * _rounded(_price(old) - _price(base)) < 0:
            text = f"{new.week} 均价与 {base.week} 相比{_move(_price(new) - _price(base))}。三周只能看出短期波动。"
            pool.offer("reversal", 9, f"这次均价{'回落' if diff < 0 else '反弹'}，回到两周前了吗？", text,
                       w.cite(text, "/own/retail/totals", "三周均价对照"), anchors=("均价",))


def _gap(value):
    if not value:
        return "两款持平"
    return f"我品{'领先' if value > 0 else '落后'} {_units(value)} 台"


def paired_sales(pool: Suggestions, w: Writer, own: Series, other: Series, rows: tuple[Difference, ...],
                 end: str | None, sibling: bool):
    if not rows:
        return
    current = rows[-1].week
    if end and current != end:
        return
    by_week = {(monday(r.week), r.channel): r for r in rows}
    day = monday(current)
    channels = sorted(c for d, c in by_week if d == day)
    earlier = day - timedelta(days=7)
    pairs = [(by_week[earlier, c], by_week[day, c]) for c in channels if (earlier, c) in by_week]
    role = "同门" if sibling else "竞品"
    scope = "、".join(channels)
    expected = set(own.channels) | set(other.channels)
    if not pairs or len(pairs) != len(expected):
        visible = [r for r in rows if r.week == current and r.own_minus_other_units is not None]
        if visible:
            detail = current + "，" + "，".join(f"{r.channel}{_gap(r.own_minus_other_units)}" for r in visible)
            missing = "、".join(sorted(expected - {a.channel for a, _ in pairs}))
            year, week, _ = earlier.isocalendar()
            period = f"{year % 100:02}W{week:02} 和 {current}"
            gap = f"{missing}缺少双方在 {period} 的完整可比记录。"
            pool.offer("pair_gap", 4, "本周的销量差能说明差距在扩大吗？",
                       gap + "先补齐同渠道的两周数据，不能把缺报当作零销量。",
                       w.cite(detail, "/differences", "同期渠道销量差"),
                       w.cite(gap, "/own/retail", "我品与对照款可比周核查"),
                       w.cite("核对对照款渠道覆盖。", "/other/retail", "对照方周成交"))
        return
    period = f"{current} 对 {pairs[0][0].week}"
    if all(r.own_minus_other_units is not None for pair in pairs for r in pair):
        before, after = (sum(r.own_minus_other_units for r in group) for group in zip(*pairs))
        delta = after - before
        event = "反超" if before * after < 0 else "追平" if not after and before else (
            "扩大" if abs(after) > abs(before) else "缩小" if abs(after) < abs(before) else "保持不变")
        claim = f"从{_gap(before)}变为{_gap(after)}"
        breakdown = "，".join(f"{b.channel}的销量差变化 {_delta(b.own_minus_other_units - a.own_minus_other_units)} 台"
                              for a, b in pairs)
        detail = f"{period}，{scope}范围内{claim}。按我品减{role}计算，销量差变化 {_delta(delta)} 台"
        detail += f"，{breakdown}。" if len(pairs) > 1 else "。"
        title = (f"和{role}相比，哪个渠道对销量差变化影响最大？" if len(pairs) > 1 else
                 f"和{role}相比，这周的销量差怎么变了？")
        if event in ("反超", "追平"):
            title = f"和{role}相比，这周是怎样{event}的？" if event == "追平" else "哪款实现了反超，差距有多大？"
        pool.offer("pair_gap", 3, title, detail + "销量差不能证明订单转移。",
                   w.cite(detail, "/differences", "相邻两周同渠道销量差"), anchors=("销量", "台"), conclusion=claim)
    if all(r.other_minus_own_cny is not None for pair in pairs for r in pair):
        moves = [b.other_minus_own_cny - a.other_minus_own_cny for a, b in pairs]
        parity = not any(moves) and all(b.other_minus_own_cny == 0 for _, b in pairs)
        oppose = min(moves) < 0 < max(moves)
        detail = f"{period}，按{role}减我品计算，" + "，".join(
            f"{b.channel}均价差从 {a.other_minus_own_cny:,.2f} 元变为 {b.other_minus_own_cny:,.2f} 元"
            for a, b in pairs) + "。负值表示" + role + "更便宜。"
        if oppose:
            detail = "不同渠道的相对价格变化方向相反。" + detail
        title = "各渠道的相对价格在往同一个方向变吗？" if len(pairs) > 1 else f"我品和{role}的成交价差变了多少？"
        if not parity:
            pool.offer("pair_price", 4 if oppose else 7, title, detail,
                       w.cite(detail, "/differences", "同渠道成交均价差"), anchors=("价差", "均价"))
        splits = [_decompose(s) for s in (own, other)]
        if all(splits) and all(s.totals[-1].week == current for s in (own, other)):
            inner, mix = (b - a for a, b in zip(*splits))
            if not _rounded(inner) and not _rounded(mix):
                return
            gap = _rounded(_price(other.totals[-1]) - _price(own.totals[-1]))
            current_gap = f"{current} 两款整体均价相同。" if not gap else (
                f"{current} {role}整体均价比我品{'高' if gap > 0 else '低'} {_money(abs(gap))} 元。")
            detail = (f"{current_gap}{period}，按{role}减我品计算，渠道内价格使均价差{_move(inner)}，"
                      f"销量构成使均价差{_move(mix)}。")
            title = "各渠道同价，两款的整体均价也相同吗？" if parity else "两款均价差的变化，有多少来自渠道构成？"
            pool.offer("pair_mix", 3 if parity else 10, title, detail,
                       w.cite(detail, "/own/retail", "双方均价分解之差"),
                       w.cite("对照方各渠道同期销量与销额。", "/other/retail", "对照方周成交"))
