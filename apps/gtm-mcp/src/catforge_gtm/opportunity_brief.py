"""Original MR-02 findings and follow-ups for the whole opportunity review, independent of page size."""

from .brand_opportunity import BrandOpportunity
from .brand_position_brief import _fmt
from .brief import Finding, Writer, answer
from .categories import LABELS
from .opportunity_review import OpportunityReview


def _threshold(x, suffix):
    # A rounded cutoff would make an otherwise exact comparison look inclusive.
    if x is None or x.as_tuple().exponent >= -2:
        return _fmt(x, suffix)
    return f"{x:,f}" + suffix


def _name(entry):
    p = entry.row.position
    return p.market + (f" · {p.field} {p.field_name}" if p.field else "")


def _describe(entry):
    row, b = entry.row, entry.bridge
    p = row.position
    g = p.market_growth
    labels = {"growth_candidate": "增长候选", "strong_low_growth": "优势低增长",
              "unknown": "待补证", "other": "其他观察"}
    own = p.brand and p.brand.revenue_share_pct
    text = (f"{_name(entry)}（{labels[row.status]}）　市场观察销额{_fmt(p.denominator.revenue, '元')}，"
            f"品牌额份额{_fmt(own, '%')}，同渠道品类{_fmt(p.baseline_revenue_share_pct, '%')}，"
            f"同期差{_fmt(p.revenue_share_gap_pp, '个百分点')}。"
            f"同款{g.matched_skus}款，覆盖{_fmt(row.comparable_members_pct, '%')}。"
            f"市场销额{_fmt(g.previous_revenue)}→{_fmt(g.current_revenue, '元')}，"
            f"差额{_fmt(b.market_delta, '元')}，增速{_fmt(g.revenue_pct, '%')}。")
    if b.share_delta_pp is not None:
        change = "份额追赶" if b.share_delta_pp > 0 else "份额回落" if b.share_delta_pp < 0 else "份额持平"
        if (b.market_delta or 0) > 0 and b.share_delta_pp < 0:
            change = "市场扩大但品牌失份额"
        text += (f"同款品牌份额{_fmt(b.share_previous_pct, '%')}→{_fmt(b.share_current_pct, '%')}，"
                 f"{change}（{_fmt(b.share_delta_pp, '个百分点')}）。"
                 f"同款品牌销额{_fmt(b.brand_previous)}→{_fmt(b.brand_current, '元')}，"
                 f"市场变化贡献{_fmt(b.market_effect, '元')}，份额变化贡献{_fmt(b.share_effect, '元')}，"
                 f"合计{_fmt(b.brand_delta, '元')}。")
    if g.previous_revenue == 0:
        text += "同款市场前期为零，不算增速。"
    return text + "".join(note + "。" for note in (*row.missing, *entry.cautions))


def _period(weeks):
    return (weeks[0] if len(weeks) == 1 else f"{weeks[0]}至{weeks[-1]}") if weeks else "缺完整前期"


def _membership(entries, indices):
    group = [entries[i].row.position for i in indices]
    return "、".join(p.field or p.market for p in group) or "无"


def _summary(entries, c):
    lead = f"{c.channel}有{len(c.candidates)}个候选位置"
    if c.candidates:
        first = entries[c.candidates[0]]
        lead += "，先查" + _name(first)
        if first.cautions:
            lead += "（" + "、".join(first.cautions) + "）"
    if c.losing_share:
        lead += "，" + _name(entries[c.losing_share[0]]) + "市场扩大但品牌失份额"
    if c.strong_slow:
        lead += "，" + _name(entries[c.strong_slow[0]]) + "本期优势低增长"
    if c.incomplete:
        lead += f"，{len(c.incomplete)}处缺证据，先补" + _name(entries[c.incomplete[0]])
    return lead + "。"


def opportunity_findings(result: BrandOpportunity, review: OpportunityReview):
    position, rules = result.brand_position, result.rules
    category = LABELS.get(position.scope.category_code, position.scope.category_code)
    entries = review.entries
    w = Writer()
    title = (f"{position.brand_name} · {category} · {_period(position.windows.current)}"
             f"对{_period(position.windows.previous)}，优先核查。")
    table = w.cite(title, "/review", "全量机会位置 " + review.rows_sha256)
    threshold = (f"观察销额达到{_threshold(rules.min_market_revenue, '元') if rules.min_market_revenue else '同渠道全部基础市场已知销额中位数'}，"
                 f"同款销额增速高于{_threshold(rules.fast_growth_pct, '%')}且品牌份额低于同期品类，"
                 f"可比覆盖至少{_threshold(rules.min_matched_pct, '%')}才入选。"
                 f"优势低增长看份额高于品类、增速不高于{_threshold(rules.slow_growth_pct, '%')}，不设规模门槛。")
    rule = w.cite(threshold, "/rules", "本次条件")
    for n, c in enumerate(review.channels):
        title += _summary(entries, c)
        detail = (f"规模门槛{_threshold(c.capacity_floor, '元')}，同款前期销额中位数{_fmt(c.previous_median, '元')}。"
                  f"增长候选{len(c.candidates)}处，优势低增长{len(c.strong_slow)}处，待补证{len(c.incomplete)}处。")
        if not c.candidates:
            detail += "没有入选不等于没有空间。"
        if rules.min_matched_pct != review.reference_coverage_pct:
            detail += (f"只把覆盖门槛从{_fmt(review.reference_coverage_pct, '%')}改为{_threshold(rules.min_matched_pct, '%')}，"
                       f"新增{_membership(entries, c.added)}，退出{_membership(entries, c.removed)}。")
        if not c.benchmarks:
            detail += "没有可核的基础市场。"
        text = detail + "".join(" " + _describe(entries[i]) for i in c.selected)
        refs = [w.cite(text, f"/review/channels/{n}", "同渠道筛选与基准"),
                w.cite(text, f"/brand_position/rows/{n}", "同渠道主品牌基线")]
        refs.extend(w.cite(text, f"/review/entries/{i}", "同版周成交 " + entries[i].row.position.weekly_evidence_sha256)
                    for i in c.selected)
        w.findings.append(Finding(label=c.channel + " · 机会与反例", detail=text, evidence_refs=[*refs, table, rule],
                                  confidence="coverage" if c.incomplete or c.added else "conditional"))
        if c.footprint is not None:
            fp = result.footprints[c.footprint]
            observed = fp.observed_capacity
            w.add(c.channel + " · 去重容量",
                  f"{fp.market_rows}个位置合并去重后为{fp.members}款，"
                  f"本期市场观察销额{_fmt(observed.current.revenue, '元')}。不代表品牌可取得的增量。",
                  f"/footprints/{c.footprint}", "渠道并集周成交 " + observed.evidence_sha256, "observed")
    w.gaps.append("渠道准入、在售及供货能力未核实。不能由已有成交推断可进入或承诺未来销量。")
    context = (threshold + "同款指两期每周量额均齐报的机型。低基数看同款前期销额是否低于同渠道基础市场中位数。"
               "同款两项贡献只解释历史销额差，优势低增长不代表长期趋势。战场可能重叠，渠道不可合计。全量筛选后分页。")
    questions = (
        answer("如何筛出增长机会？", threshold, rule, table),
        answer("能否把候选市场容量直接相加？", "不能。基础市场和战场可能包含同款，只能分渠道按机型并集核对历史容量。", table),
        answer("市场在增长，为什么品牌反而落后？", "看两期同款。用市场销额增量乘前期品牌份额，再用本期市场销额乘品牌份额变化，两项加回品牌销额差。还需核对准入、在售和供货。", table),
    )
    return w, title, context, questions
