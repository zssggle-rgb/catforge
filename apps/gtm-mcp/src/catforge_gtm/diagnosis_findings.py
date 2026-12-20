"""BA-06 separates the size of a historical gap from the need to check it now."""

from typing import Literal

from .catalog import ProductScope, Record, Text, require
from .diagnosis_context import ChangeSplit, split_change


class ChannelAssessment(Record):
    channel: Text
    market: Text | None
    units: ChangeSplit
    revenue: ChangeSplit
    signal: Literal["investigate", "mixed", "rebound", "resilient", "unknown"]
    below_baseline: tuple[Literal["units", "revenue"], ...]


class DiagnosticFindings(Record):
    method_version: Literal["1.0"] = "1.0"
    channels: tuple[ChannelAssessment, ...]
    units_order: tuple[tuple[Text, ...], ...]
    revenue_order: tuple[tuple[Text, ...], ...]
    limitations: tuple[Text, ...]


def _order(rows, metric):
    groups = {}
    for row in rows:
        gap = getattr(row, metric).relative_delta
        if gap is not None and gap < 0:
            groups.setdefault(gap, []).append(row.channel)
    return tuple(tuple(groups[key]) for key in sorted(groups))


def diagnostic_findings(data):
    own, position = data.own, data.position
    require(own.role == "own" and own.version == data.version and own.scope == data.scope
            and own.weekly_edition == data.weekly_edition
            and tuple(c.channel for c in data.channels) == tuple(own.channel_trends)
            and (not data.sibling or data.sibling.sku != own.identity.sku), "诊断主体、周版或渠道不一致")
    if position:
        product = position.product
        require(position.version == data.version and position.weekly_edition == data.weekly_edition
                and position.role == "own" and all(getattr(data.scope, k) == getattr(position.scope, k)
                                                   for k in ProductScope.model_fields)
                and (product.sku, product.brand, product.model) ==
                (own.identity.sku, own.identity.brand, own.identity.model), "固定市场版本或主体不符")
    rows = []
    gaps = []
    for c in data.channels:
        require(c.own == own.channel_trends[c.channel].recent, "本款渠道周记录不符")
        place = None
        if position:
            site = [p for p in position.places if p.field is None and p.size.channel == c.channel]
            periods = [r for r in position.retail if r.channel == c.channel]
            require(len(site) <= 1 and len(periods) == 1 and periods[0].retail == c.own.current
                    and (not position.windows.previous or periods[0].previous == c.own.previous),
                    "市场与本款周窗不符")
            place = site[0] if site else None
            comparable = place and place.comparison and place.comparison.status == "comparable"
            require(bool(comparable) == bool(c.market), "市场可比状态不一致")
        m = c.market
        row = ChannelAssessment(
            channel=c.channel, market=place.market if place else None, signal=m.signal if m else "unknown",
            units=split_change("units", c.own, m, place), revenue=split_change("revenue", c.own, m, place),
            below_baseline=tuple(k for k in ("units", "revenue") if m and getattr(m, k).recovery == "below"))
        rows.append(row)
        if row.units.status == "incomplete":
            gaps.append(c.channel + "前后四周量额未报齐，暂停归因。缺报不能补零。")
        elif not m:
            gaps.append(c.channel + "缺含本款及其他机型的八周固定市场，不能拆分市场影响。")
        elif m.signal == "unknown":
            gaps.append(c.channel + "四周或末周市场分母不足，恢复待核。")
    units = _order(rows, "units")
    require((units[0] if units else ()) == data.largest_unit_gaps and
            {r.channel for r in rows if r.signal == "investigate"} == set(data.investigate_channels),
            "最大量差或紧急渠道不一致")
    if not rows:
        gaps.append("没有渠道周成交，先补齐报送范围。")
    if not data.peers:
        gaps.append("没有可展示的对照机型，不能排除竞争。")
    if not data.sibling:
        gaps.append("未指定单款同门，不推断内部替代。")
    gaps.append("各渠道不能相加。差额是参照值，不能当作丢单。缺同款库存、活动权益、转单记录和消费者直接证据（VOC）。")
    return DiagnosticFindings(channels=rows, units_order=units, revenue_order=_order(rows, "revenue"),
                              limitations=gaps)


LABEL = {"units": "销量", "revenue": "销额"}
FIRST = {"market": "先查市场", "own": "先查本款", "both": "两项等大，并查市场和本款",
         "neither": "两项均无拖累", "unknown": "暂不归因"}


def _number(n, unit="", signed=False):
    if n is None:
        return "待核"
    if 0 < abs(n) < 0.01:
        return ("正值不足" if n > 0 else "负值绝对值不足") + "0.01" + unit
    return (f"{n:+,.2f}" if signed else f"{n:,.2f}") + unit


def headline(data, metric):
    assessment = data.assessment
    order = getattr(assessment, metric + "_order")
    by_name = {c.channel: getattr(c, metric) for c in assessment.channels}
    own = data.own.identity
    start = f"{own.brand or ''} {own.model}" + (f"（对照同门{data.sibling.model}）" if data.sibling else "")
    start += f" · 保{LABEL[metric]}，近四周对前四周。"
    if order:
        lines = []
        for group in order:
            item = by_name[group[0]]
            lines.append("、".join(group) + ("并列" if len(group) > 1 else "") +
                         _number(item.relative_delta, item.unit, True))
        first = "，".join(name + FIRST[by_name[name].check_first] for name in order[0])
        ranking = "按原份额折算的相对缺口从大到小为" + "，".join(lines) + "。" + first + "。"
    elif any(x.status == "comparable" for x in by_name.values()):
        declines = [name for name, item in by_name.items() if item.check_first == "market"]
        ranking = "可比渠道没有相对缺口。" + ("、".join(declines) + "先查市场。" if declines else "")
    else:
        ranking = "暂无法按市场相对差额排序，先核周报和固定市场。"
    flat = [name for name, item in by_name.items() if item.actual is not None and item.actual >= 0]
    return start + ("、".join(flat) + LABEL[metric] + "未下降。" if flat else "") + ranking


def urgency(assessment):
    lines = []
    for signal in ("investigate", "mixed", "rebound", "resilient", "unknown"):
        for row in assessment.channels:
            if row.signal != signal:
                continue
            weak = "、".join(LABEL[k] for k in row.below_baseline)
            note = {"investigate": f"四周量额份额双降，末周{weak}份额低于基线，本轮先核在售和权益",
                    "mixed": f"末周{weak}份额低于基线，核对末周变化",
                    "rebound": "四周有份额回落，末周量额份额均已恢复，回看前几周并观察",
                    "resilient": "四周和末周两项份额均守住基线，跟踪即可",
                    "unknown": "覆盖或分母不足，先补资料，恢复待核"}[signal]
            lines.append(f"{row.channel}{note}。")
    if any(c.signal != "unknown" for c in assessment.channels):
        lines.append("下一完整周按同一名单复查，任一份额低于前四周基线就重查。")
    return "".join(lines) or "未取得渠道周成交，暂停判断。"


def split_text(c, row, metric):
    item, label = getattr(row, metric), LABEL[metric]
    unit = item.unit
    a, b = c.own.previous, c.own.current
    period = f"{a.first_week}–{a.last_week} 对照 {b.first_week}–{b.last_week}，"
    if item.status == "incomplete":
        return (period + f"销量有记录{a.reported_volume_weeks}/4→{b.reported_volume_weeks}/4周，"
                f"销额有记录{a.reported_revenue_weeks}/4→{b.reported_revenue_weeks}/4周。暂停判断{label}变化。")
    fact = (period + f"{label}{_number(item.previous)}→{_number(item.current, unit)}，"
            f"实际{_number(item.actual, unit, True)}。")
    if item.previous == 0:
        fact += "零基期不算增速。"
    if item.status != "comparable":
        return fact + ("固定市场分母为零。" if item.status == "no_denominator" else "同市场可比机型不足。")
    point = getattr(c.market, metric)
    shares = "→".join(_number(v, "%") for v in
                      (point.previous_share_pct, point.current_share_pct, point.latest_share_pct))
    text = (f"{row.market}固定{c.market.comparable_other_skus + 1}款（含本款）"
            f"{_number(item.market_previous)}→{_number(item.market_current, unit)}，"
            f"按原份额应有{_number(item.benchmark, unit)}。市场项{_number(item.market_delta, unit, True)}，"
            f"相对项{_number(item.relative_delta, unit, True)}，{FIRST[item.check_first]}。")
    if item.market_delta * item.relative_delta < 0:
        text += "正项抵消了部分拖累。" if item.actual < 0 else "正项抵消了拖累。"
    text += f"其余款合计{_number(item.others_delta, unit, True)}。"
    if item.actual < 0:
        text += "其余款未同步下降。" if item.others_delta >= 0 else "其他款合计也下降。"
    return fact + text + f"前期、近四周、末周份额{shares}，四周变化{_number(point.delta_pp, '个百分点', True)}。"
