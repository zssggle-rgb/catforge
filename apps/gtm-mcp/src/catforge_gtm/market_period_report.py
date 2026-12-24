"""Explicit two-window MR-04 presentation. Select the full roster's movers before paging."""

from decimal import Decimal
from typing import Literal

from .brief import Writer, answer
from .catalog import Record, Text, canonical_hash
from .categories import RoutingError
from .market_size import (ChannelSize, ComponentChange, MarketStudy, ObservationChange,
                          compare_components, price_basis_available, split_observation_change)


DIMENSIONS = {"market": "基础市场", "brand": "品牌", "sku": "机型", "price_band": "价格带"}
OPERATIONS = {"intersection": "交集", "union": "去重并集", "left_only": "仅前者", "right_only": "仅后者"}
COVERAGE = {"base_only": "仅基础归属", "conflict": "归属冲突", "unassigned": "未归属", "all": ""}


class ComparisonPage(Record):
    method_version: Literal["1.0"] = "1.0"
    metric: Literal["units", "revenue"]
    price_basis_available: bool
    units: ObservationChange
    revenue: ObservationChange
    leaders: tuple[ComponentChange, ...]
    rows: tuple[ComponentChange, ...]
    offset: int
    component_count: int
    next_offset: int | None
    members_sha256: Text
    evidence_sha256: Text


def _leaders(rows, metric):
    def movement(row):
        return getattr(row, "fixed_" + metric + "_pp")

    def priority(row):
        return -abs(movement(row)), -getattr(row.current.fixed, metric), row.key, row.label

    eligible = [row for row in rows if row.key is not None and movement(row)]
    # Unclassified observations stay in the denominator but cannot be a winning market.
    choices = []
    for sign in (1, -1):
        candidates = [r for r in eligible if sign * movement(r) > 0]
        if candidates:
            choices.append(min(candidates, key=priority))
    return tuple(sorted(choices, key=priority))


def comparison_page(study: MarketStudy, members, channel: ChannelSize, query) -> ComparisonPage:
    rows = compare_components(study, members, channel, query.dimension)
    if query.offset and query.offset >= len(rows):
        raise RoutingError("该页超出查询范围。")
    stop = query.offset + query.limit
    roster = canonical_hash(sorted(m.sku for m in members))
    digest = canonical_hash([study.market_map.version, study.weekly_edition.version, roster, channel.channel,
                             channel.evidence_sha256, query.dimension, [r.evidence_sha256 for r in rows]])
    return ComparisonPage(metric=query.comparison_metric, members_sha256=roster, evidence_sha256=digest,
                          price_basis_available=price_basis_available(study, members, channel.channel),
                          units=split_observation_change(study, members, channel, "units"),
                          revenue=split_observation_change(study, members, channel, "revenue"),
                          leaders=_leaders(rows, query.comparison_metric), rows=rows[query.offset:stop],
                          offset=query.offset, component_count=len(rows), next_offset=stop if stop < len(rows) else None)


def _window(weeks):
    if not weeks:
        return "未覆盖"
    return weeks[0] if len(weeks) == 1 else weeks[0] + "至" + weeks[-1]


def comparison_title(name, query, count, windows, channels):
    scope = name + COVERAGE[query.coverage]
    if query.fields:
        scope += " " + "、".join(query.fields)
        if len(query.fields) == 2:
            scope += OPERATIONS[query.operation]
    observed = "、".join(c.channel for c in channels) or "暂无渠道记录"
    return (f"{scope}授权范围 {count} 款，按{DIMENSIONS[query.dimension]}看份额。{observed}，"
            f"本期 {_window(windows.current)}，对比期 {_window(windows.previous)}。")


def _fmt(value: Decimal | None, suffix="", signed=False):
    if value is None:
        return "未知"
    if value and abs(value) < Decimal("0.005"):
        return ("微升" if value > 0 else "微降") if signed else "不足0.005" + suffix
    return (f"{value:+,.2f}" if signed and value else f"{value:,.2f}") + suffix


def _total(t):
    if not t.expected_cells:
        return "暂无可核对的成员周记录"
    return (f"{_fmt(t.units, '台')}、{_fmt(t.revenue, '元')}，记录覆盖 {t.observed_skus} 款，"
            f"量、额分别有 {t.units_cells}/{t.expected_cells}、{t.revenue_cells}/{t.expected_cells} 个有效周记录")


def _metric(change, rate):
    name, unit = ("销量", "台") if change.metric == "units" else ("销额", "元")
    text = f"{name}观察差{_fmt(change.observed_delta, unit, True)}。"
    if change.fixed.members:
        text += (f"同款从{_fmt(change.fixed.previous, unit)}到{_fmt(change.fixed.current, unit)}，"
                 f"差额{_fmt(change.fixed_delta, unit, True)}。")
        text += "同款基期为零，不计算增速。" if change.fixed.previous == 0 else f"同款增速{_fmt(rate, '%', True)}。"
        if change.opposite:
            text += "观察与同款方向相反，先核对覆盖变化。"
        elif change.observed_delta is not None and bool(change.fixed_delta) != bool(change.observed_delta):
            text += "剔除非同款后，变化与持平的判断不同。"
    if change.coverage_delta is not None:
        text += f"其余记录贡献{_fmt(change.coverage_delta, unit, True)}"
        groups = [("仅本期可见", change.current_only), ("仅对比期可见", change.previous_only),
                  ("两期可见但量额不全", change.incomplete)]
        parts = [f"{label} {p.members} 款{_fmt(p.contribution, unit, True)}" for label, p in groups if p.members]
        text += ("（" + "，".join(parts) + "）" if parts else "") + "。"
    else:
        text += "缺少一侧观察，不能计算覆盖贡献。"
    if change.unseen.members:
        text += f"窗口内未观察到{name}的有 {change.unseen.members} 款。"
    return text


def _component(row):
    def period(p):
        if not p:
            return "未观察到该组"
        a, b = p.observed, p.fixed
        return (f"{_fmt(a.units, '台')}、{_fmt(a.revenue, '元')}，量额有效记录分别为 {p.units_cells}、{p.revenue_cells} 条，量额份额"
                f"{_fmt(a.units_share_pct, '%')}、{_fmt(a.revenue_share_pct, '%')}，"
                f"同款 {b.members} 款的量额份额{_fmt(b.units_share_pct, '%')}、{_fmt(b.revenue_share_pct, '%')}")

    def movement(u, r):
        return f"量{_fmt(u, '个百分点', True)}、额{_fmt(r, '个百分点', True)}"

    text = (f"对比期{period(row.previous)}。本期{period(row.current)}。"
            f"观察份额变化为{movement(row.units_pp, row.revenue_pp)}，"
            f"同款份额变化为{movement(row.fixed_units_pp, row.fixed_revenue_pp)}。")
    if any(u and r and u * r < 0 for u, r in [(row.units_pp, row.revenue_pp),
                                             (row.fixed_units_pp, row.fixed_revenue_pp)]):
        text += "量额份额方向相反。"
    if any(a and b and a * b < 0 for a, b in [(row.units_pp, row.fixed_units_pp),
                                             (row.revenue_pp, row.fixed_revenue_pp)]):
        text += "观察与同款份额方向相反，先复核覆盖。"
    return text


def _channel_findings(w, channel, path, dimension, has_previous):
    name, c, growth = channel.channel, channel.comparison, channel.growth
    before = _total(channel.previous) if has_previous else "未覆盖完整窗口"
    overall = f"对比期{before}。本期{_total(channel.current)}。"
    if not growth.matched_skus:
        overall += "没有两期逐周量额齐全的同款，不能判断同款增长或份额变化。"
    else:
        overall += f"两期逐周量额齐全的同款有 {growth.matched_skus} 款。"
    w.add(name + "规模与覆盖", overall, path, "授权同渠道周成交 " + channel.evidence_sha256, "coverage")
    split = _metric(c.units, growth.units_pct) + _metric(c.revenue, growth.revenue_pct)
    metric = "销量" if c.metric == "units" else "销额"
    if not c.leaders and growth.matched_skus:
        split += f"已归类组没有可确认升降的同款{metric}份额。"
    w.add(name + "同款与覆盖贡献", split, path + "/comparison", "同款及逐指标分组 " + c.evidence_sha256, "conditional")
    for j, row in enumerate(c.leaders):
        delta = getattr(row, "fixed_" + c.metric + "_pp")
        direction = "升幅" if delta > 0 else "降幅"
        label = f"{name}同款{metric}份额{direction}最大 · {row.label}"
        w.add(label, _component(row), f"{path}/comparison/leaders/{j}",
              "全量已归类组比较 " + row.evidence_sha256, "conditional")
    for j, row in enumerate(c.rows):
        w.add(f"{name}{DIMENSIONS[dimension]}明细 · {row.label}", _component(row), f"{path}/comparison/rows/{j}",
              "按组两期成交 " + row.evidence_sha256, "conditional")


def comparison_report(data, identity):
    w = Writer()
    for i, channel in enumerate(data.channels):
        _channel_findings(w, channel, f"/channels/{i}", data.dimension, bool(data.windows.previous))
    if not data.channels:
        w.gaps.append("正式周表内暂无授权渠道观察。")
    if not data.windows.previous:
        w.gaps.append("周表未覆盖完整对比期，只有本期观察，无法判断升降。")
    if data.dimension == "price_band":
        for channel in data.channels:
            if not channel.comparison.price_basis_available:
                w.gaps.append(f"{channel.channel}所选范围无同版价格带分界或缺对应周，"
                              "只保留未分档成交，不能判断各档份额变化。")
        if any(c.comparison.price_basis_available for c in data.channels):
            w.gaps.append(f"采用 {data.price_period} 发布的固定分界，按每周同渠道正量额分档。"
                          "缺分档依据单列。同款可跨档，不能相加各档款数。")
    count = data.coverage
    coverage = (f"直接关联战场 {count.with_fields} 款，仅基础归属 {count.base_only} 款，"
                f"未归属 {count.unassigned} 款，冲突 {count.conflicts} 款。")
    ref = w.add("授权成员", coverage, "/coverage", "MR-03 冻结成员", "coverage")
    windows = f"本期 {_window(data.windows.current)}，对比期 {_window(data.windows.previous)}。"
    period = w.cite(windows, "/windows", "同版周表窗口")
    questions = (
        answer("市场增速怎样保持可比？", "同渠道比较等长窗口，只取两期每周量额齐全的同款。基期为零不报增速。", period),
        answer("哪些变化可能来自覆盖？", "仅单期可见或两期量额不全的机型会影响观察差，不能据此判断上新或退市。", ref),
        answer("两个战场合起来怎么算？", "两场限定同一基础市场，取并集后每款每周每渠道只计一次。", ref),
    )
    context = ("观察份额以所选范围该渠道当期已知量或额为分母，同款份额限定两期逐周量额完整的机型。"
               "按本版归属回看，未分摊成交。各渠道分列，不推算跨渠道份额。"
               "单期可见不代表上新或退市。")
    if any(c.next_offset or c.comparison.offset for c in data.channels):
        context += "明细已分页，升降比较使用全部已归类组。"
    return w.finish(data, "市场容量与份额变化", context, "先核对两期覆盖，再看同款量额及份额变化。", questions, identity)
