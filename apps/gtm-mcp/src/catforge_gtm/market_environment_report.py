"""Page the BA-03 evidence while retaining a summary across all selected groups."""

from .brief import Presentation, Writer, answer
from .catalog import Record, Text
from .categories import RoutingError
from .market_environment import Environment, Shift, ShiftChannel


class Highlight(Record):
    kind: Text
    key: Text
    label: Text
    channel: ShiftChannel


class EnvironmentPage(Environment):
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


def environment_report(data: Environment, query) -> EnvironmentReport:
    if query.offset and query.offset >= len(data.shifts):
        raise RoutingError("该页超出经营环境报告范围。")
    stop = query.offset + query.limit
    highlights = tuple(_highlights(data))
    summary = (f"{data.scope.category_code} 经营环境覆盖 {data.coverage.members} 款，含 {data.own_members} 款授权本品。"
               "逐渠道比较固定成员的销额与结构，跟踪市场、战场和需求关联货品。")
    page = EnvironmentPage(**data.model_dump(exclude={"shifts"}), shifts=data.shifts[query.offset:stop],
                           total_shifts=len(data.shifts), next_offset=stop if stop < len(data.shifts) else None,
                           highlights=highlights, summary=summary)
    writer = Writer()
    scope_ref = writer.add("范围", f"{data.coverage.with_multiple_fields} 款参加多个战场，"
                           f"{data.unclassified_demand_members} 款缺分组。"
                           f"有 {data.overlap_pairs} 对战场与 {data.demand_overlap_pairs} 对需求组重叠。",
                           "/coverage", "MR-04 及 CI-03 冻结名单", "coverage")
    titles = {"market": "基础市场", "battlefield": "价值战场", "need": "需求关联货品"}
    own = {"gained_share": "本品观察份额上升", "lost_share": "本品观察份额下降",
           "stable_share": "本品观察份额持平", "unknown": "本品变化缺可比分母"}
    for i, item in enumerate(highlights):
        c = item.channel
        detail = (f"{item.label} 的同成员销额变化 {c.market.revenue_delta:+,.2f} 元，"
                  f"占选择范围的销额结构变化 {c.market.share_delta_pp:+.2f} 个百分点。"
                  f"覆盖 {c.market.comparable_skus} 款。{own[c.own_position]}。")
        if c.gaining_rivals:
            detail += f"销额增加最多的非本品品牌为 {c.gaining_rivals[0].brand}。"
        writer.add(f"{c.channel} · {titles[item.kind]}", detail, f"/highlights/{i}", "逐周同渠道同成员成交",
                   "conditional")
    if not highlights:
        writer.gaps.append("未见可判定为销额与选择范围内结构占比均上升的分组。各组的覆盖和变动见明细。")
    writer.gaps.extend(("各分组可能重叠，渠道及分组分别阅读。历次归属未核，变化使用当前冻结成员。",
                        "需求组只说明相关产品的观察变化。消费者偏好和竞争动作需直接证据。"))
    questions = (
        answer("怎样判断观察增长转向哪些组？", "看同渠道、同成员的销额变化和所选范围内结构变化。"
               "战场和需求组可重叠，合计时先按机型去重。", scope_ref),
        answer("这些变化代表消费者偏好改变吗？", "需求组的成交是关联货品观察。实际偏好和变化原因需历次关系及消费者直接证据。", scope_ref),
        answer("怎么看我方是否跟上？", "沿用该组、该渠道的同成员销额分母，比对授权本品的同期份额变化，"
               "同时看基期以及本期可比覆盖。", scope_ref),
    )
    now = "、".join(page.windows.current)
    prior = "、".join(page.windows.previous) or "未覆盖"
    return EnvironmentReport(**page.model_dump(), **writer.finish(
        page, "品类经营环境变化", f"本期 {now}，对比期 {prior}。", "结合可比覆盖核查结构变化、对手表现与本品份额。",
        questions, query))
