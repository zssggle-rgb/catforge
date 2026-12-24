"""E02–E08. Express only comparisons licensed by the supplied typed evidence."""
from .manager_brief import name, num, units
from .operating_findings import direction


def pct(v, places=2):
    return num(v, "%", places)


def amount(v):
    if v is None:
        return "待核"
    return num(v/10000, "万元") if abs(v) >= 10000 else num(v, "元")


def price_move(v):
    if v is None:
        return "均价待核"
    return ("上涨" if v > 0 else "下降") + num(abs(v), "元") if v else "持平"


def relative(v):
    return ("贵" if v > 0 else "便宜") + num(abs(v), "元") if v else "同价"


def before_after(t, field="units"):
    fmt = units if field == "units" else amount
    return f"{fmt(getattr(t.previous, field))}→{fmt(getattr(t.current, field))}"


def actual(row, field):
    d = row.unit_delta if field == "units" else row.revenue_delta
    metric, fmt = ("销量", units) if field == "units" else ("销额", amount)
    note = "缺期，无法计算变化" if d is None else direction(d) + (fmt(abs(d)) if d else "")
    return f"{row.name}实际{metric} {before_after(row.trend.recent, field)}，{note}。"


def gap_text(row, field="revenue"):
    title, fmt = ("销量", units) if field == "units" else ("销额", amount)
    gap = getattr(row.market, field).gap if row.market else None
    if gap is None:
        return f"缺可比{title}分母，无法判断相对差距。"
    if not gap:
        return f"{title}与按原份额折算的参照持平。"
    return (f"按前四周{title}份额折算，近四周{title}比参照" +
            ("低" if gap < 0 else "高") + fmt(abs(gap)) + "。")


def curve(metric, b):
    values = (b.previous_share_pct, b.current_share_pct, b.latest_share_pct)
    places = 4 if any(v is not None and 0 < v < 1 for v in values) or len(set(pct(v) for v in values)) < len(set(values)) else 2
    state = {"below": "末周仍低于前期", "restored": "末周回到前期或以上",
             "above_or_equal": "末周不低于前期", "unknown": "无法判断恢复"}[b.recovery]
    return metric + "份额 " + "→".join(pct(v, places) for v in values) + "，" + state + "。"


def recovery(row):
    m = row.market
    if not m:
        return "缺可比市场数据，无法判断份额恢复。"
    return (f"{row.market_name}固定{m.comparable_other_skus+1}款，前四周→近四周→末周。"
            + curve("销量", m.units) + curve("销额", m.revenue))


def volumes(row):
    t = row.trend
    text = f"{row.name}上周至末周 {before_after(t.latest)}"
    if t.latest_units_weight_pct is not None:
        text += f"，占近四周的{pct(t.latest_units_weight_pct)}"
    return text + "。"


def performance(row):
    t = row.trend.recent
    if t.previous.units is None and t.current.units is None:
        return ""
    detail = actual(row, "units")
    if row.market and None not in (t.units_growth_pct, row.market_growth):
        detail += f"本款销量变化{pct(t.units_growth_pct)}，同类固定样本{pct(row.market_growth)}。"
    if row.market and row.market.units.delta_pp is not None and row.unit_delta is not None:
        if row.unit_delta < 0 < row.market.units.delta_pp:
            detail += "销量减少，销量份额反而提高。"
        if row.unit_delta > 0 > row.market.units.delta_pp:
            detail += "销量增加，销量份额反而下降。"
    return detail


def outlook(row):
    if row.significance == "核查":
        return f"先查{row.name}，销量和销额份额均下滑，末周仍未恢复。"
    if row.significance == "机会":
        return f"{row.name}相对位置改善，值得复盘。"
    if row.significance == "跟踪":
        m = row.market
        if m.revenue.recovery == "restored" and m.units.recovery == "below":
            return f"{row.name}末周销额份额已恢复，销量份额仍低于前期。"
        if m.signal == "rebound":
            return f"{row.name}末周份额已恢复，下一周验证能否保持。"
        return f"{row.name}四周与末周表现需分开核对，下一完整周复查。"
    return (f"{row.name}份额持平。" if row.significance == "常规"
            else f"{row.name}可比资料不足，{row.status}。缺报不能按零成交处理。")


def weekly(row):
    result = (f"{row.name}近四周依次为" + "、".join(map(units, row.recent_units))
              + f"。{row.trajectory}，{row.status}。")
    return result


def history(row):
    t = row.trend
    result = f"{row.name}销量，{row.long_short}。"
    if row.excluding_peak_delta is not None:
        result += (f"两期同时剔除峰值周 {row.peak_week} 对应序位，"
                   f"其余三周销量净变动{units(row.excluding_peak_delta)}。")
    if t.lowest_week:
        result += f"已观察最低周均价在{t.lowest_week.week}，{num(t.lowest_week.average_cny, '元')}。"
    return result


def brand_note(row):
    b = row.brand
    if not b or b.category_revenue_share_delta_pp is None:
        return ""
    line = f"{row.name}{b.name}品牌品类可比销额份额变化{num(b.category_revenue_share_delta_pp, '个百分点')}。"
    if b.product_decline_rank:
        line += (f"本款在品牌减量款中销额减少额排第{b.product_decline_rank}，"
                 f"占减量款降额{pct(b.decline_contribution_pct)}。")
    return line


def price_story(pair):
    p, other = pair.prices, name(pair.peer)
    prefix = f"{pair.channel}（{pair.basis}）"
    if not p:
        return prefix + f"与{other}缺完整成交均价对照。"
    line = (prefix + f"与{other}相比，我品从{relative(p.previous)}变为{relative(p.current)}。"
            f"我品成交均价{price_move(p.own_change)}，对手{price_move(p.other_change)}。")
    if p.reversed and p.main != "equal":
        line += "双方价格高低对调，主要来自" + ("我方" if p.main == "own" else "对手") + "均价变化。"
    return line


def competition(pair):
    f = pair.facts
    line = (f"{pair.channel}（{pair.basis}），我品销量{before_after(f.own.recent)}，"
            f"{name(pair.peer)}销量{before_after(f.competitor.recent)}，"
            f"成交均价{price_move(f.competitor.recent.average_change_cny)}。")
    if pair.pressure == "unavailable":
        line += "最近三周量价资料不足。"
    else:
        line += "最近三周" + pair.joint_signal
    if pair.drift in ("away_from_competitor", "toward_competitor"):
        who = "我品" if pair.drift == "away_from_competitor" else "对手"
        line += f"三周共同样本中，销量份额差连续向{who}一侧变化。"
    return line


def quote_note(record):
    q = record.quotes
    if not q:
        return record.price_note
    detail = f"同条件低点合计{q.hit_days}个采样日，分{q.low_runs}段，期间缺采{q.missing_days}天。"
    if q.later_higher:
        detail += "后续同条件采样出现更高价。"
    if q.shops:
        detail += f"该平台同条件同一采样时点{q.low_shops}/{q.shops}家店命中低点，店铺最低价中位数{num(q.median, '元')}。"
    if q.last_change:
        detail += "另见同条件变价，" + q.last_change + "。"
    return record.price_note + detail + q.alignment + "，无法确认当前可购或违规。"
