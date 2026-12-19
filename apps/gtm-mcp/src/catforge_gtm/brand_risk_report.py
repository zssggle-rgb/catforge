"""Render BA-02 flags with impact, confidence and observation conditions."""

from .brand_risk import BrandRisk, RiskSignal
from .brief import Presentation, Writer, answer
from .catalog import Text
from .categories import RoutingError


class BrandRiskPage(BrandRisk):
    summary: Text
    signal_count: int
    next_offset: int | None
    priority_signals: tuple[RiskSignal, ...]


class BrandRiskReport(BrandRiskPage, Presentation):
    pass


def _priorities(data):
    seen = set()
    for flag in ("persistent_share_loss", "growing_scope", "share_loss_watch"):
        for c in data.concentration:
            item = next((r for r in data.signals if r.channel == c.channel and flag in r.flags), None)
            if item and (item.channel, item.kind, item.key) not in seen:
                seen.add((item.channel, item.kind, item.key))
                yield item


def brand_risk_report(data: BrandRisk, query):
    if query.offset and query.offset >= len(data.signals):
        raise RoutingError("该页超出品牌经营风险与机会范围。")
    stop = query.offset + query.limit
    priority = tuple(_priorities(data))
    scope = data.market_name or data.scope.category_code
    summary = f"{data.brand_name}在{scope}有 {data.brand_members} 款授权机型，所选市场有 {data.market_members} 款。"
    page = BrandRiskPage(**data.model_dump(exclude={"signals"}), summary=summary, signal_count=len(data.signals),
                         signals=data.signals[query.offset:stop], next_offset=stop if stop < len(data.signals) else None,
                         priority_signals=priority)
    writer = Writer()
    ref = writer.add("范围", summary, "/brand_members", "BA-01 事实主品牌授权范围", "coverage")
    for index, c in enumerate(page.concentration):
        if c.growth_contributors:
            lead = c.growth_contributors[0]
            detail = (f"{lead.model}占正向销额增量的 {c.largest_growth_share_pct:.2f}%，"
                      f"前三款合计 {c.top_three_growth_share_pct:.2f}%。"
                      "同渠道正向与负向增量各自计算。")
        else:
            detail = ("可比机型本期无正向销额增量。" if c.matched_skus else "品牌缺两期量额齐备的可比机型。")
        if c.decline_contributors:
            detail += f"降幅前三款占总负向增量的 {c.top_three_decline_share_pct:.2f}%。"
        writer.add(f"{c.channel}单款贡献", detail, f"/concentration/{index}", "BA-01 同成员单款销额贡献",
                   "conditional" if c.matched_skus else "coverage")
    for index, item in enumerate(page.priority_signals):
        parts = []
        if "persistent_share_loss" in item.flags:
            shares = "、".join(f"{p:.2f}%" for p in item.persistent.share_pct)
            parts.append(f"三期同一组机型的品牌份额为 {shares}，连续下降。"
                         f"可比范围 {item.persistent.market_skus} 款，品牌 {item.persistent.brand_skus} 款。")
        elif "share_loss_watch" in item.flags:
            parts.append(f"两期可比品牌份额变动 {item.brand_share_delta_pp:+.2f} 个百分点，连续性待核。")
        if "growing_scope" in item.flags:
            parts.append(f"关联货品观察销额增加 {item.market_revenue_delta:,.2f} 元，"
                         f"占所选市场比重变化 {item.market_weight_delta_pp:+.2f} 个百分点。")
        if "insufficient_evidence" in item.flags:
            parts.append("品牌承接或周度可比证据不足。")
        writer.add(f"{item.channel} · {item.label}", "".join(parts) + item.next_check,
                   f"/priority_signals/{index}", "同渠道份额与 BA-03 观察成交", "conditional")
    if not page.earlier_window:
        writer.gaps.append("缺少相邻的第三个完整窗口，当前只能列两期份额变化与待核信号。")
    writer.gaps.append("渠道可加性尚未核实，品类分析限定所选品类，渠道和品类间的依赖指标留空。")
    writer.gaps.append("战场与需求组可能交叠。成交通常反映关联货品变化，偏好和执行效果需独立证据。")
    qa = (
        answer("怎样判断对少数爆款的依赖？", "使用同渠道排名，分别以正向和负向销额增量之和为分母，"
               "核查首款和前三款的占比。", ref),
        answer("什么时候能说某市场持续失份额？", "品牌和市场均使用三段窗口每周都齐报的同一组机型，"
               "并观察到份额连续两次下行。", ref),
        answer("怎样验证候选增长机会？", "用下一等长窗口复核同渠道市场的销额及结构占比，再核品牌承接与可比覆盖。", ref),
    )
    now = "、".join(data.windows.current)
    before = "、".join(data.windows.previous) or "未覆盖"
    return BrandRiskReport(**page.model_dump(), **writer.finish(
        page, f"{data.brand_name}品牌经营风险与机会", f"本期 {now}，对比期 {before}。", "先看影响大的持续失份额项，再验证增长线索。",
        qa, query))
