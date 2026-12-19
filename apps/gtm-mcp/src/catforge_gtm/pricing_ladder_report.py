"""PS-03 business summary with the complete category ledger in the structured result."""

from .brief import Presentation, Writer, answer
from .catalog import Record, Text
from .pricing_ladder import PricingLadder


class PricingLadderData(Record):
    summary: Text
    pricing_ladder: PricingLadder

    @property
    def scope(self):
        return self.pricing_ladder.scope

    @property
    def weekly_edition(self):
        return self.pricing_ladder.weekly_edition


class PricingLadderReport(PricingLadderData, Presentation):
    version: Text

    def text(self):
        data = self.pricing_ladder
        return "\n\n".join((super().text(), "常规价与活动价核对\n" + "\n".join(data.normal_and_promotion_checks)))


def pricing_ladder_report(data, query):
    own = sum(member.in_brand_scope for member in data.members.values())
    summary = f"{data.week} {data.channel}，授权池 {len(data.members)} 款，当前本品范围 {own} 款。"
    w = Writer()
    ref = w.add("价格梯度覆盖", f"发布价带 {len(data.tiers)} 个，价带待核 {len(data.unknown_band)} 款，"
                f"本品系列待核 {len(data.own_unknown_series)} 款。", "/pricing_ladder/tiers", "MR-04 与 PR-04", "coverage")
    ranges = data.series_ranges or data.brand_market_ranges
    key = "series_ranges" if data.series_ranges else "brand_market_ranges"
    for i, lineup in enumerate(ranges[:2]):
        w.add(f"{lineup.series or lineup.brand} · {lineup.market}",
              f"同渠道观察成交价 {lineup.lowest_observed_cny:,.2f}–{lineup.highest_observed_cny:,.2f} 元，"
              f"含 {len(lineup.priced_skus)} 款。",
              f"/pricing_ladder/{key}/{i}", "本品同口径观察区间", "conditional")
    for i, pair in enumerate(data.adjacent[:2]):
        left, right = (data.members[key].model for key in (pair.lower_sku, pair.upper_sku))
        detail = f"{left}与{right}相差 {pair.gap_cny:,.2f} 元。"
        if pair.coverage == "both_linked":
            detail += f"共同价值和需求组合 {len(pair.shared_value_needs)} 项，上档观察到的独有组合 {len(pair.upper_observed_only)} 项。"
        else:
            detail += "同题价值差异待核。"
        if pair.promotion_reference:
            preview = pair.promotion_reference
            detail += f"上档保留价序的活动试算区间为 {preview.minimum_cny:,.2f}–{preview.maximum_cny:,.2f} 元，待核准。"
        label = "同系列价差" if pair.basis == "confirmed_series" else "同品牌同市场邻档参考"
        w.add(label, detail, f"/pricing_ladder/adjacent/{i}", "观察价位及同题价值组合", "conditional")
    if data.compare_channel:
        matched = own - len(data.own_unpaired_prices)
        w.add("渠道关系", f"本品两渠道同周均有成交均价 {matched} 款；{len(data.own_unpaired_prices)} 款待补。"
              f" 参考渠道为{data.compare_channel}。", "/pricing_ladder/members", "逐款同周对照", "coverage")
    w.gaps.append("常规和活动执行价需以核准价单、渠道权益、成本和库存为依据。")
    focus = "按品牌、系列和完整型号复核价差，核定同一渠道的常规与活动价序。"
    questions = (answer("怎样核对本品的价格梯度？", summary, ref),
                 answer("如何避免同门价格倒挂？", data.normal_and_promotion_checks[1], ref),
                 answer("渠道价之间怎么对照？", "比较同一完整型号的同周观察价，实施前再核对权益与可购条件。", ref))
    result = PricingLadderData(summary=summary, pricing_ladder=data)
    meta = w.finish(result, "冰箱品类 · 价格体系方案", "观察成交价按单渠道和完整机型对齐。", focus, questions, query)
    return PricingLadderReport(**result.model_dump(), version=data.version, **meta)
