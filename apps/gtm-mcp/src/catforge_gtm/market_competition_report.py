"""Expose market competition through the existing market size tool."""

from collections.abc import Iterable
from typing import TYPE_CHECKING, Literal

from .brief import Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, known, require
from .categories import RoutingError
from .market_competition import (CLOSE_RATIO, BattlefieldCompetition, ChannelExtremes, battlefield_competition,
                                 rank_battlefields)
from .market_size import (CoverageCounts, MarketSlice, MarketStudy, Windows, battlefield_intersections, coverage_counts,
                          market_members, week_windows)
from .retail import WeeklyEdition
from .semantic import Edition

if TYPE_CHECKING:
    from .market_size_report import CompetitionInput


class FieldIntersection(Record):
    left: Text
    right: Text
    members: int


class CompetitorMember(Record):
    sku: Text
    market: Text | None
    fields: tuple[Text, ...]
    source: Literal["graph", "supplement", "unassigned", "conflict"]
    brand: str | None


class CompetitionData(Record):
    question_id: Literal["CR-03"] = "CR-03"
    method_version: Literal["1.1"] = "1.1"
    scope: ProductScope
    version: Text
    edition: Edition
    weekly_edition: WeeklyEdition
    windows: Windows
    coverage: CoverageCounts
    intersections: tuple[FieldIntersection, ...]
    selection: MarketSlice
    roster: tuple[CompetitorMember, ...]
    available_channels: tuple[Text, ...]
    channel_extremes: tuple[ChannelExtremes, ...]
    offset: int
    total_battlefields: int
    battlefields: tuple[BattlefieldCompetition, ...]
    next_offset: int | None
    summary: Text


class CompetitionReport(CompetitionData, Presentation):
    pass


CHANGE = {"closer": "头部份额更接近", "less_close": "头部份额分化", "mixed": "差距与家数信号相反",
          "stable": "头部接近程度持平", "unavailable": "接近程度变化未知"}
EXCLUDED = {"unknown_brand": "未知品牌有正销额", "zero_revenue": "观察销额为零",
            "missing_revenue": "缺少销额记录"}


def _names(items, limit=3):
    return "、".join(items[:limit]) + (f"等{len(items)}家" if len(items) > limit else "")


def _codes(group, indices):
    return "、".join(group.rows[i].battlefield_code for i in indices[:4]) + (
        f"等{len(indices)}场" if len(indices) > 4 else "")


def _headline(group):
    if not group.eligible:
        return group.channel + "没有有效销额集中度"
    if group.eligible == 1:
        single = group.rows[group.descending[0]]
        return f"{group.channel}仅{single.battlefield_code}有效，不作横向排名"
    if group.highest == group.lowest:
        return f"{group.channel}的{group.eligible}个有效战场集中度并列"
    return f"{group.channel}最集中的是{_codes(group, group.highest)}，最分散的是{_codes(group, group.lowest)}"


def _leaders(row):
    result = row.result
    now, sales = result.current, result.channel_size.current
    label = f"{row.market} {row.battlefield_code} {row.battlefield}"
    if row.exclusion:
        return label + "因" + EXCLUDED[row.exclusion] + "不排名。"
    share = next(b.revenue_share_pct for b in result.brands if b.key == now.leading_brands[0])
    gap = f"冠亚差{now.lead_gap_pp:.2f}个百分点" if now.lead_gap_pp is not None else "仅一家有正销额，冠亚差未知"
    close = f"{len(now.close_rivals)}家接近" + (f"（{_names(now.close_rivals)}）" if now.close_rivals else "")
    tie = "并列" if len(now.leading_brands) > 1 else ""
    return (f"{label}，{_names(now.leading_brands)}{tie}领先（{share:.2f}%），{gap}，{close}。"
            f"HHI {now.hhi:.2f}，有效品牌数{now.effective_brands:.2f}。观察销额{sales.revenue:,.2f}元，"
            f"应报{sales.expected_cells}格，销量实报{sales.units_cells}格，销额实报{sales.revenue_cells}格。"
            f"两期同款{result.comparable.skus}/{len(row.member_skus)}款。")


def _excluded(group):
    reasons = []
    for code, reason in EXCLUDED.items():
        matches = [i for i in group.excluded if group.rows[i].exclusion == code]
        if matches:
            reasons.append(f"{_codes(group, matches)}因{reason}")
    return "，".join(reasons) + "，不参加集中度排名。" if reasons else "无排除场次。"


def _pressure(group):
    if group.eligible < 2 or not group.narrowest_gap:
        return ""
    row = group.rows[group.narrowest_gap[0]]
    now = row.result.current
    runner = [b.key for b in row.result.brands if b.revenue == row.result.brands[1].revenue]
    head = (_names(now.leading_brands) + "并列领先" if len(now.leading_brands) > 1 else
            _names(runner) + "紧随" + now.leading_brands[0])
    if sum(r.result.current.lead_gap_pp is not None for r in group.rows) == 1:
        return f"仅{row.battlefield_code}有冠亚差，{head}，无法比较各场头部差距。"
    gap = (f"有冠亚军的场中，{_codes(group, group.narrowest_gap)}差距最小"
           f"（{now.lead_gap_pp:.2f}个百分点）。{row.battlefield_code}场内，{head}。")
    if not group.most_rivals:
        return gap + "没有达到门槛的接近对手。"
    count = len(group.rows[group.most_rivals[0]].result.current.close_rivals)
    return gap + f"{_codes(group, group.most_rivals)}接近对手最多，有{count}家。"


def _featured(group):
    return tuple(dict.fromkeys((group.highest + group.lowest or group.descending[:1])
                               + group.narrowest_gap + group.most_rivals))


def _ends(group):
    if not group.eligible:
        return "没有可排名的战场。" + _excluded(group)
    if group.eligible == 1:
        return _leaders(group.rows[group.descending[0]]) + (_excluded(group) if group.excluded else "")
    if group.highest == group.lowest:
        return f"{group.eligible}个有效战场并列，例如" + _leaders(group.rows[group.highest[0]]) + _pressure(group)
    parts = []
    for label, indices in (("最集中", group.highest), ("最分散", group.lowest)):
        prefix = f"{len(indices)}场并列{label}，例如" if len(indices) > 1 else label + "为"
        parts.append(prefix + _leaders(group.rows[indices[0]]))
    return "".join(parts) + _pressure(group)


def _shift(row):
    result = row.result
    sample = result.comparable
    now, prev = sample.current, sample.previous
    parts = [f"{row.battlefield_code}同款{sample.skus}/{len(row.member_skus)}款。"]
    if sample.change == "unavailable":
        parts.append("缺少同款正销额、可辨识品牌或第二名，暂不能判断头部是否更接近。")
    else:
        shift = row.head_changes
        parts.append(f"冠亚差从{prev.lead_gap_pp:.2f}到{now.lead_gap_pp:.2f}个百分点，"
                     f"领先和接近者合计从{len(prev.leading_brands + prev.close_rivals)}到"
                     f"{len(now.leading_brands + now.close_rivals)}家，{CHANGE[sample.change]}。")
        parts.append(f"同款HHI变化{sample.hhi_delta:+.2f}。")
        if shift.conflicting:
            parts.append("信号有分歧，需核对其余品牌的份额。")
    if row.head_changes and row.head_changes.leaders_changed:
        parts.append(f"同款领先者从{_names(prev.leading_brands)}变为{_names(now.leading_brands)}。")
    if row.sample_leaders_changed:
        parts.append(f"本期只看同款，领先者变为{_names(now.leading_brands)}，结论受样本影响。")
    elif row.sample_order_changed:
        parts.append("本期只看同款，品牌排序有变。")
    if sample.skus < len(row.member_skus):
        parts.append("同款未覆盖全场。")
    return "".join(parts)


def _turnover(row):
    changes = row.head_changes
    if not changes:
        return row.battlefield_code + "的头部名单无法作两期对照。"
    parts = [row.battlefield_code + "同款头部名单"]
    for label, names in (("新增", changes.joined), ("不再列入", changes.departed), ("保留", changes.retained)):
        if names:
            parts.append(label + _names(names))
    return "，".join(parts) + "。离开名单不能推断退市。"


def _describe(data, query):
    writer = Writer()
    peaks, changes, omissions, names, details = [], [], [], [], []
    for i, group in enumerate(data.channel_extremes):
        path = f"/channel_extremes/{i}"
        label = f"{group.channel} · 集中度有效{group.eligible}/{group.total}场，头部变化可比{group.comparable}场"
        ref = writer.add(label, _ends(group), path, "同渠道全部战场及未取整销额份额平方和", "conditional")
        peaks.append(ref)
        omissions.append(group.channel + _excluded(group))
        if group.focus is not None:
            row = group.rows[group.focus]
            name = group.channel + " " + row.battlefield_code
            detail = f"{path}/rows/{group.focus}"
            changes.append(group.channel + _shift(row))
            details.append((name + " · 头部名单", _turnover(row), detail))
        for j in _featured(group):
            row = group.rows[j]
            names.append(f"{group.channel}{row.battlefield_code}接近者" + (_names(row.result.current.close_rivals) or "无"))
    no_comparison = "没有可判断头部变化的有效战场。"
    contrast = "".join(changes) or no_comparison
    movement = writer.add("同款对照", contrast, "/channel_extremes", "两期每周量额均可见的同一批机型", "conditional")
    c = data.coverage
    counts = (f"所选{c.members}款，{c.with_fields}款关联战场，其中{c.with_multiple_fields}款进入多场。"
              f"仅基础市场{c.base_only}款，未归属{c.unassigned}款，归属冲突{c.conflicts}款。")
    coverage = writer.add("样本与排除", counts + "".join(omissions), "/coverage", "MR-03 范围及战场交集", "coverage")
    for label, text, pointer in details:
        writer.add(label, text, pointer, "同款领先及接近者集合", "conditional")

    def include(index, refs):
        item = writer.findings[index]
        writer.findings[index] = item.model_copy(update={"evidence_refs": item.evidence_refs + tuple(refs)})

    movement_refs = [writer.cite(label, pointer + "/result/comparable", "同款两期集中度和冠亚差")
                     for label, _, pointer in details]
    include(len(peaks), movement_refs)
    include(len(peaks) + 1, peaks)
    for i, group in enumerate(data.channel_extremes):
        path = f"/channel_extremes/{i}/rows"
        indices = _featured(group)
        include(i, [writer.cite(group.rows[j].battlefield_code, f"{path}/{j}", "具名战场及同渠道品牌份额")
                    for j in indices])
    limit = "销额集中度不能代表竞争强弱。短窗变化不足以证明竞争持续加剧。"
    writer.gaps.append(limit + "渠道分列，同款跨场，不能加总。")
    rivals = "，".join(names[:6]) or "当前没有可核的接近名单"
    if len(names) > 6:
        rivals += "，其余并列场次见完整名单"
    questions = (
        answer("哪些品牌追得近？", f"达到领先销额份额的{CLOSE_RATIO:.0%}且低于领先者，才计作接近对手。"
               f"并列领先另列。{rivals}。", *(peaks or [coverage])),
        answer("能判断竞争加剧了吗？", contrast + limit, movement, *movement_refs),
        answer("哪些战场不能比？", counts + "".join(omissions) + "单品牌没有冠亚差。", coverage, *peaks),
    )
    context = (f"本期{'、'.join(data.windows.current)}，对比期{'、'.join(data.windows.previous) or '未覆盖'}。"
               "一格为一款在一个渠道的一周。按本场观察销额算品牌份额，HHI 越高越集中。"
               "接近对手达到第一名销额的八成且低于第一，并列领先另列。")
    return writer.finish(data, "价值战场竞争格局", context, "建议核对同款与全场覆盖，在下一完整周复查领先者和接近名单。",
                         questions, query)



def _validate(study, query):
    catalog = study.market_map
    require(query.view == "competition" and query.category_code == catalog.scope.category_code
            and query.dimension == "market" and query.coverage == "all" and len(query.fields) <= 1,
            "请指定授权品类、基础市场或单一战场")
    require((not query.version or query.version == catalog.version)
            and catalog.weekly_version == study.weekly_edition.version
            and study.windows == week_windows(study.weekly_edition, query), "市场版本或周窗不符")
    require(not query.offset or (query.channel and query.version), "翻页需指定渠道和版本")
    require(len(set(study.channels)) == len(study.channels)
            and (not query.channel or query.channel in study.channels), "渠道未发布或重复")
    skus = {m.sku for m in catalog.members}
    require(len(skus) == len(catalog.members) == catalog.authorized == catalog.matches, "授权目录成员不完整")
    weeks = set(study.windows.current + study.windows.previous)
    cells = {(r.sku, r.channel, r.week) for r in study.observations}
    require(len(cells) == len(study.observations) and all(
        sku in skus and channel in study.channels and week in weeks for sku, channel, week in cells),
        "周成交重复或超出授权范围")


def competition_report(study: MarketStudy, query: "CompetitionInput") -> CompetitionReport:
    _validate(study, query)
    members = market_members(study, query)
    catalog = study.market_map
    channels = (query.channel,) if query.channel else study.channels
    fields = tuple(battlefield_competition(study, market=m.name, field=f.code, channel=query.channel)
                   for m in catalog.markets if not query.market or query.market == m.name
                   for f in m.fields if not query.fields or f.code in query.fields)
    if query.offset and query.offset >= len(fields):
        raise RoutingError("该页超出战场范围。")
    end = query.offset + query.limit
    groups = tuple(rank_battlefields(fields, channel) for channel in channels)
    summary = "。".join(_headline(group) for group in groups) or "授权范围内暂无已发布渠道"
    intersections = tuple(FieldIntersection(left=left, right=right, members=count)
                          for (left, right), count in battlefield_intersections(members).items())
    roster = tuple(CompetitorMember(sku=m.sku, market=m.market, fields=[f.code for f in m.fields],
                                    source=m.source, brand=known(m.brand)) for m in members)
    data = CompetitionData(scope=ProductScope(**catalog.scope.model_dump(include=set(ProductScope.model_fields))),
                           version=catalog.version, edition=catalog.edition, weekly_edition=study.weekly_edition,
                           windows=study.windows, coverage=coverage_counts(members), intersections=intersections,
                           selection=MarketSlice(market=query.market, fields=query.fields), roster=roster,
                           available_channels=study.channels, channel_extremes=groups, total_battlefields=len(fields),
                           offset=query.offset,
                           battlefields=fields[query.offset:end], next_offset=end if end < len(fields) else None,
                           summary=summary + "。")
    return CompetitionReport(**data.model_dump(), **_describe(data, query))


def collect_battlefields(pages: Iterable[CompetitionReport]) -> tuple[BattlefieldCompetition, ...]:
    """Reconcile a full page sequence with the global table of every channel."""
    rows = []
    baseline = None
    offset = 0
    for page in pages:
        require(page.offset == offset and (page.battlefields or not page.total_battlefields), "战场分页缺失或重复")
        header = (page.scope, page.version, page.edition, page.weekly_edition, page.windows, page.selection, page.roster,
                  page.coverage, page.intersections, page.channel_extremes, page.total_battlefields)
        if baseline is None:
            baseline = header
        require(header == baseline, "战场分页口径不一致")
        for field in page.battlefields:
            require(len(page.channel_extremes) == len(field.channels), "战场分页渠道数不符")
            for channel, group in zip(field.channels, page.channel_extremes):
                require(len(group.rows) == page.total_battlefields and len(rows) < len(group.rows), "排名表不完整")
                row = group.rows[len(rows)]
                require((row.market, row.battlefield_code, row.battlefield, row.member_skus, row.result) ==
                        (field.market, field.battlefield_code, field.battlefield, field.member_skus, channel),
                        "战场分页与排名表不符")
            rows.append(field)
        offset = page.next_offset
        require(len(rows) <= page.total_battlefields and offset == (
            len(rows) if len(rows) < page.total_battlefields else None), "战场分页游标错误")
    require(baseline and offset is None and len({(f.market, f.battlefield_code) for f in rows}) == len(rows),
            "战场分页不完整或重复")
    return tuple(rows)
