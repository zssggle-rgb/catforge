"""Page the BA-03 evidence while retaining a summary across all selected groups."""

from typing import Literal

from .brief import Presentation, Writer, answer
from .catalog import Digest, Record, Text, canonical_hash
from .categories import RoutingError
from .market_environment import ComparisonRow, Environment, ShiftChannel


class Highlight(Record):
    kind: Text
    key: Text
    label: Text
    channel: ShiftChannel


class Change(ComparisonRow):
    kind: Literal["scope", "market", "battlefield", "need", "unclassified_need"]
    key: Text
    label: Text
    market_name: Text | None
    members: int
    members_sha256: Digest
    member_evidence_sha256: Digest
    matched_evidence_sha256: Digest
    evidence_examples: tuple[Text, ...]


class Review(Record):
    channel: Text
    kind: Literal["scope", "market", "battlefield", "need"]
    indices: tuple[int, ...]
    gains: tuple[int, ...]
    losses: tuple[int, ...]
    urgent: tuple[int, ...]
    conflicts: tuple[int, ...]
    reversals: tuple[int, ...]
    short_only: tuple[int, ...]
    leaders: tuple[int, ...]


class EnvironmentPage(Environment):
    change_version: Literal["1.0"] = "1.0"
    changes: tuple[Change, ...]
    channels: tuple[Text, ...]
    reviews: tuple[Review, ...]
    limitations: tuple[Text, ...]
    offset: int
    limit: int
    total_shifts: int
    next_offset: int | None
    highlights: tuple[Highlight, ...]
    summary: Text


class EnvironmentReport(EnvironmentPage, Presentation):
    pass


def _highlights(data):
    for kind in ("market", "battlefield", "need"):
        results = {}
        for row in data.shifts:
            if row.kind != kind:
                continue
            for c in row.channels:
                m = c.market
                if m.share_delta_pp is None or m.share_delta_pp <= 0:
                    continue
                if m.revenue_delta is None or m.revenue_delta <= 0:
                    continue
                prior = results.get(c.channel)
                if not prior or m.share_delta_pp > prior.channel.market.share_delta_pp:
                    results[c.channel] = Highlight(kind=kind, key=row.key, label=row.label, channel=c)
        yield from results.values()


TITLES = {"scope": "全范围", "market": "基础市场", "battlefield": "价值战场", "need": "需求关联货品"}
DIRECTIONS = {"expansion": "销额和占比双升", "resilient": "收缩但相对抗跌", "lagging": "增长落后于大盘",
              "contraction": "销额和占比双降", "flat": "销额或占比持平", "same_scope": "与范围同集，不判转移",
              "unknown": "结构待核"}


def _benefits(rival):
    m = rival.movement
    return m.revenue_delta > 0 and m.share_delta_pp is not None and m.share_delta_pp > 0


def _priority(row):
    return row.own_position == "lost_share" and any(_benefits(r) for r in row.rivals)


def _extreme(rows, indices, sign):
    scores = {}
    for i in indices:
        m = rows[i].market
        if m.revenue_delta is not None and m.revenue_delta * sign > 0:
            scores[i] = (sign * m.revenue_delta, m.share_delta_pp is not None, sign * (m.share_delta_pp or 0))
    best = max(scores.values(), default=None)
    return tuple(i for i, score in scores.items() if score == best)


def select_changes(data):
    """Keep the evidence used in global comparisons independent of the ledger page."""
    rows = []
    for shift in data.shifts:
        for c in shift.channels:
            rows.append(Change(kind=shift.kind, key=shift.key, label=shift.label, market_name=shift.market_name,
                               members=len(shift.members), members_sha256=canonical_hash(sorted(shift.members)),
                               member_evidence_sha256=shift.member_evidence_sha256,
                               matched_evidence_sha256=canonical_hash(c.evidence_ids), evidence_examples=c.evidence_ids[:3],
                               **{k: getattr(c, k) for k in ComparisonRow.model_fields}))
    reviews = []
    for name in (c.channel for c in data.shifts[0].channels):
        for kind in TITLES:
            indices = [i for i, r in enumerate(rows) if r.channel == name and r.kind == kind]
            indices.sort(key=lambda i: (rows[i].market_name or "", rows[i].key))
            conflicts = [i for i in indices if rows[i].reporting.conflicts]
            reverse = [i for i in indices if rows[i].contrast and
                       (rows[i].contrast.reversed_metrics or rows[i].contrast.common_reversed_metrics)]
            short = [i for i in indices if rows[i].contrast and rows[i].contrast.short_only_expansion]
            urgent = [i for i in indices if _priority(rows[i])]
            gains = _extreme(rows, indices, 1)
            losses = _extreme(rows, indices, -1)
            specified = [i for i in indices if kind == "battlefield" and rows[i].key in data.selection.fields]
            selected = list(dict.fromkeys([*specified, *gains, *losses, *conflicts[:1], *urgent[:1],
                                            *reverse[:1], *short[:1]])) or indices[:1]
            reviews.append(Review(channel=name, kind=kind, indices=indices, gains=gains, losses=losses, urgent=urgent,
                                  conflicts=conflicts, reversals=reverse, short_only=short, leaders=selected))
    return tuple(rows), tuple(reviews)


def _n(value, unit="元", signed=False):
    if value is None:
        return "待核"
    if 0 < abs(value) < 0.01:
        return ("+" if value > 0 else "−") + "不足0.01" + unit
    return (f"{value:+,.2f}" if signed else f"{value:,.2f}") + unit


def _amount(value):
    return _n(value, signed=True)


def _points(value):
    return _n(value, "个百分点", True)


def _relative(m):
    return f"销额{_amount(m.revenue_delta)}、组内份额{_points(m.share_delta_pp)}"


def _rivals(row):
    position = {"gained_share": "份额提高", "lost_share": "份额回落", "stable_share": "份额持平",
                "unknown": "份额待核"}[row.own_position]
    own = "本品" + position + "，" + _relative(row.own) if row.own.comparable_skus else "无同组可比本品"
    if not row.rivals:
        return own + "，缺具名可比对手。"
    best = max(row.rivals, key=lambda r: (_benefits(r), (r.movement.share_delta_pp or 0) > 0,
                                          r.movement.revenue_delta))
    m = best.movement
    detail = own + "。对手" + best.brand + _relative(m) + "。"
    if _priority(row):
        detail += "本品失份额而对手双升，本轮核查。"
    for sign, label in ((-1, "缩额但份额提高"), (1, "增额但失份额")):
        cases = [r for r in row.rivals if r.movement.revenue_delta * sign > 0
                 and (r.movement.share_delta_pp or 0) * sign < 0]
        if cases:
            example = best if best in cases else max(cases, key=lambda r: abs(r.movement.share_delta_pp))
            detail += example.brand + label + ("" if example == best else "，" + _relative(example.movement)) + "。"
    if row.unbranded.comparable_skus:
        detail += f"另有{row.unbranded.comparable_skus}款对手品牌待核。"
    return detail


def _pressure(row):
    if row.kind != "battlefield":
        return ""
    p, head = row.competition, row.head_changes
    if not p or not head:
        return "缺同范围竞争对照。"
    signal = {"closer": "头部更接近", "less_close": "头部接近程度下降", "mixed": "头部信号不一致",
              "stable": "头部接近程度持平", "unavailable": "头部接近程度待核"}[p.change]
    return (f"同款集中度HHI变化{_n(p.hhi_delta, '', True)}，头部差距{_points(head.gap_delta_pp)}，"
            f"领跑与接近品牌数变化{head.count_delta:+d}，" + ("信号冲突。" if head.conflicting else signal + "。"))


def _contrast(row):
    c = row.contrast
    if c is None:
        return "缺相邻周，不能判持续。"
    if c.reversed_metrics or c.common_reversed_metrics:
        def metrics(keys):
            return "、".join("销额" if k == "revenue_delta" else "占比" for k in keys)

        change = metrics(c.reversed_metrics) + "反转" if c.reversed_metrics else "仅交集有反转"
        note = ("共同名单" + metrics(c.common_reversed_metrics) + "反转" if c.common_reversed_metrics else
                "共同名单不足" if not c.common_short.group_skus else "共同名单未见反转")
        return (f"末周较前周{_amount(c.short.revenue_delta)}、结构{_points(c.short.weight_delta_pp)}，"
                f"{change}。两窗{row.market.comparable_skus}款与末周对照{c.short.group_skus}款，"
                f"交集{c.common_short.group_skus}款，{note}。")
    if c.short_only_expansion:
        return "仅末周双升，等下一完整窗口复核。"
    return ""


def _reporting(row):
    r = row.reporting
    if not row.observed.previous.expected_cells:
        return "缺前窗或所选范围无成员，无法分解报送差异。"
    current, previous, partial, absent = r.groups[1:]
    gap = "、".join("销量" if s == "units" else "销额" for s in r.conflicts)
    note = f"{gap}观察与同款反向，先核报送。" if gap else ""
    a = f"（可见{_n(current.current.revenue)}）" if current.members else ""
    b = f"（可见{_n(previous.previous.revenue)}）" if previous.members else ""
    return (note + f"仅本期有行{current.members}款{a}，仅前期{previous.members}款{b}，"
            f"两期不全{partial.members}款，均无行{absent.members}款。"
            f"非可比记录对应差额{_amount(r.reporting_delta.revenue)}、{_n(r.reporting_delta.units, '台', True)}。")


def _total(row):
    a, b, m = row.observed.previous, row.observed.current, row.market
    units = row.reporting.observed_delta.units
    return (f"观察销额{_n(a.revenue)}→{_n(b.revenue)}，变动{_amount(row.reporting.observed_delta.revenue)}，"
            f"销量变动{_n(units, '台', True)}。前期和本期应报{a.expected_cells}、{b.expected_cells}个款周，"
            f"量已报{a.units_cells}、{b.units_cells}，额已报{a.revenue_cells}、{b.revenue_cells}。"
            f"两窗同款{m.comparable_skus}/{row.members}款，"
            f"销额{_n(m.previous_revenue)}→{_n(m.current_revenue)}，变动{_amount(m.revenue_delta)}，"
            f"销量变动{_n(m.units_delta, '台', True)}。"
            + _reporting(row) + _rivals(row) + _contrast(row))


def _name(row):
    return f"{row.label}（{row.key}）" if row.kind == "battlefield" else row.label


def _names(rows, indices):
    names = "、".join(_name(rows[i]) for i in indices[:4])
    return names + (f"等{len(indices)}组" if len(indices) > 4 else "")


def _group(rows, review):
    if not review.indices:
        return "所选范围未覆盖该类分组，无法判断。"
    directions = [rows[i].direction for i in review.indices]
    unknown, same = directions.count("unknown"), directions.count("same_scope")
    valid = len(directions) - unknown - same
    note = (f"共{len(directions)}组，可判结构{valid}组，销额和占比双升{directions.count('expansion')}组，"
            f"与范围同集{same}组，分母或齐报不足{unknown}组。")
    if review.conflicts:
        note += f"{len(review.conflicts)}组观察与同款反向，先核报送。"
    if review.reversals:
        note += f"{len(review.reversals)}组长短窗有反转，先校对名单。"
    if review.urgent:
        note += f"{len(review.urgent)}组本品失份额且有对手双升。"
    if review.short_only:
        note += f"{len(review.short_only)}组仅末周双升，待复核。"
    if review.kind == "battlefield":
        heads = [rows[i].head_changes for i in review.indices if rows[i].head_changes]
        note += f"可核集中变化{len(heads)}场，其中信号冲突{sum(h.conflicting for h in heads)}场。"
    for indices, title in ((review.gains, "增额最多"), (review.losses, "降额最多")):
        if len(indices) > 1:
            note += f"{title}并列为{_names(rows, indices)}。"
    # The full sets, ties and all rival amounts remain in changes and reviews.
    examples = list(dict.fromkeys([*review.leaders[:1], *review.gains[:1], *review.losses[:1],
                                    *review.conflicts[:1], *review.urgent[:1], *review.reversals[:1]]))
    for j, i in enumerate(examples):
        r, m = rows[i], rows[i].market
        note += (f"{_name(r)}，同款{m.comparable_skus}/{r.members}款，销额{_amount(m.revenue_delta)}、"
                 f"占比{_points(m.share_delta_pp)}，{DIRECTIONS[r.direction]}。")
        if "revenue" in r.reporting.conflicts:
            note += f"观察销额{_amount(r.reporting.observed_delta.revenue)}与同款反向。"
        if "units" in r.reporting.conflicts:
            note += (f"观察销量{_n(r.reporting.observed_delta.units, '台', True)}与同款"
                     f"{_n(m.units_delta, '台', True)}反向。")
        if j == 0 or i in review.urgent[:1] or i in review.losses[:1]:
            note += _rivals(r) + _pressure(r)
        if j == 0 or i in review.reversals[:1]:
            note += _contrast(r)
    return note


def _summary(data, rows, reviews):
    current, prior = data.windows.current, data.windows.previous
    label = data.selection.market or ("冰箱" if data.scope.category_code == "REFRIGERATOR" else data.scope.category_code)
    name = " · ".join((label, *data.selection.fields))
    prefix = f"{name} {current[0]}–{current[-1]}，" + (
        f"对照{prior[0]}–{prior[-1]}。" if prior else "缺前期完整周窗，只列本期观察。")
    parts = [prefix]
    for review in reviews:
        if review.kind != "scope":
            continue
        row = rows[review.indices[0]]
        group = [r for r in reviews if r.channel == review.channel and r.kind != "scope"]
        candidates = [i for r in group for i in r.indices]
        up, down = _extreme(rows, candidates, 1), _extreme(rows, candidates, -1)
        message = (f"{review.channel}同款{row.market.comparable_skus}/{row.members}款，"
                   f"销额变动{_amount(row.market.revenue_delta)}。")
        if not row.market.comparable_skus:
            message += "先核齐报覆盖。"
        if review.conflicts or any(r.conflicts for r in group):
            message += "观察和同款存在反向，先核报送。"
        if review.reversals or any(r.reversals for r in group):
            message += "长短窗方向有分歧，先看共同名单。"
        for ranks, title in ((up, "增额最多"), (down, "降额最多")):
            if ranks:
                message += f"{title}为{_names(rows, ranks)}（{_amount(rows[ranks[0]].market.revenue_delta)}）。"
        if any(r.urgent for r in group):
            message += "本品失份额且对手双升的组需本轮核查。"
        parts.append(message)
    return "".join(parts)


def _findings(writer, rows, reviews):
    refs = {}
    for index, review in enumerate(reviews):
        ids = review.indices
        if not ids:
            detail = _group(rows, review)
            path = f"/reviews/{index}"
        else:
            first = review.leaders[0]
            detail = _total(rows[first]) if review.kind == "scope" else _group(rows, review)
            path = f"/changes/{first}"
        ref = writer.add(review.channel + TITLES[review.kind], detail, path, "同渠道同款、报送与短窗", "conditional")
        extra = tuple(writer.cite(f"{review.channel} {_name(rows[i])} 同款销额{_amount(rows[i].market.revenue_delta)}",
                                  f"/changes/{i}", "完整组对照") for i in ids if i != review.leaders[0])
        writer.findings[-1] = writer.findings[-1].model_copy(update={"evidence_refs": (ref,) + extra})
        refs[review.channel, review.kind] = (ref,) + extra
    return refs


def _questions(rows, reviews, refs, coverage):
    def choose(kind, condition):
        subset = [r for r in reviews if r.kind == kind]
        return next((r for r in subset if condition(r)), subset[0])

    total = choose("scope", lambda r: r.conflicts)
    field = choose("battlefield", lambda r: r.urgent)
    if not field.urgent:
        field = choose("battlefield", lambda r: any(rows[i].own_position == "lost_share" for i in r.indices))
    need = choose("need", lambda r: r.short_only)
    scope = rows[total.indices[0]]
    lost = [i for i in field.indices if rows[i].own_position == "lost_share"]
    if lost:
        item = rows[(field.urgent or lost)[0]]
        result = f"共{len(lost)}个战场本品失份额，先对照{_name(item)}。" + _rivals(item) + _pressure(item)
    else:
        known = sum(rows[i].own_position != "unknown" for i in field.indices)
        result = f"{known}个战场本品份额可比，其中未见失份额。另有{len(field.indices) - known}个战场不可判。"
        if not known:
            result = "没有本品份额可比的战场，先核授权成员、齐报和同组分母。"
    if need.short_only:
        named = _names(rows, need.short_only)
        note = named + "仅末周销额和占比双升，需要下一完整窗口复核。"
    else:
        n = sum(rows[i].direction != "unknown" and rows[i].contrast is not None and
                rows[i].contrast.short.direction != "unknown" for i in need.indices)
        note = (f"可核{n}组，未见仅末周双升。" if n else "缺可对照的需求组或相邻周，不能判断短期双升。")
    return (
        answer(f"{total.channel}哪些差异要先查报送？", _reporting(scope) + "单期有行不能证明真实进退场。",
               *refs[total.channel, "scope"]),
        answer(f"{field.channel}本品在哪些战场没跟上？", result, *refs[field.channel, "battlefield"]),
        answer(f"{need.channel}哪些需求关联货品仅末周双升？", note + "货品变化不能证明偏好改变。",
               *refs[need.channel, "need"], coverage),
    )


def environment_report(data: Environment, query) -> EnvironmentReport:
    if query.offset and query.offset >= len(data.shifts):
        raise RoutingError("该页超出经营环境报告范围。")
    stop = query.offset + query.limit
    rows, reviews = select_changes(data)
    channels = tuple(c.channel for c in data.shifts[0].channels)
    if not channels:
        raise RoutingError("缺已发布的成交渠道，无法核对经营环境。")
    summary = _summary(data, rows, reviews)
    notes = [f"本次按当前冻结归属回看，{data.overlap_pairs}对战场、{data.demand_overlap_pairs}对需求组有交集。"
             f"{data.unclassified_demand_members}款需求待归。分组和渠道不能相加。",
             "结构占比以所选范围同款销额为分母，本品与对手份额以各组同款销额为分母。"
             "仅单期有行不能证明进退场。关联货品成交不能证明消费者偏好改变、实际转单或竞争动作。"]
    if data.selection.fields or data.selection.coverage != "all":
        notes.append("选定子集不套用全战场竞争强度。")
    if any(not row.market.comparable_skus for row in rows):
        notes.append("两期量额缺报的款不进入同款比较，缺报不补零。")
    page = EnvironmentPage(**{**dict(data), "shifts": data.shifts[query.offset:stop]}, total_shifts=len(data.shifts),
                           next_offset=stop if stop < len(data.shifts) else None, highlights=tuple(_highlights(data)),
                           changes=rows, reviews=reviews, channels=channels, offset=query.offset, limit=query.limit,
                           summary=summary, limitations=notes)
    writer = Writer()
    writer.gaps.extend(notes)
    refs = _findings(writer, rows, reviews)
    coverage = writer.add("范围与交集", f"覆盖{data.coverage.members}款，其中{data.own_members}款授权本品，"
                          f"{data.coverage.with_multiple_fields}款跨战场。" + notes[0],
                          "/coverage", "授权名单及需求和战场联系", "coverage")
    questions = _questions(rows, reviews, refs, coverage)
    context = (f"观察量额按已报行统计。总览已检查全范围{len(data.shifts)}组，"
               f"本页为第{query.offset + 1}至{min(stop, len(data.shifts))}组。")
    focus = "先核报送和可比名单，再查本品与同组对手。仅末周转向时待下一完整等长窗口复核。"
    return EnvironmentReport(**dict(page), **writer.finish(page, "品类经营环境变化", context, focus, questions, query))
