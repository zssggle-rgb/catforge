"""MR-01 findings reference the complete, channel-scoped table, never another page's offset."""

from decimal import Decimal

from .brand_landscape import BrandLandscape, PositionLine
from .brand_position import BrandPosition
from .brief import Finding, Writer, answer
from .categories import LABELS


def _fmt(x, suffix=""):
    if x is None:
        return "未知"
    if x and abs(x) < Decimal("0.01"):
        return ("负" if x < 0 else "") + "不足0.01" + suffix
    return f"{x:,.2f}" + suffix


def _rank(row, metric):
    rank = getattr(row, metric + "_rank")
    pool = getattr(row, "brands_with_" + metric)
    if hasattr(row, "denominator") and getattr(row.denominator, metric) == 0:
        return f"零分母（有值{pool}家）"
    return f"第{rank}/{pool}" if rank else f"未排位（有值{pool}家）"


def _shift(line):
    change = line.change
    if not change:
        return "缺完整对照窗，不判升降。"
    parts = []
    for name, metric in [("量", "units"), ("额", "revenue")]:
        diff = getattr(change, metric + "_pp")
        if diff is None:
            parts.append(f"{name}缺可比品牌或有效分母")
            continue
        old, now = change.previous, change.current
        before = getattr(old.brand, metric + "_share_pct")
        after = getattr(now.brand, metric + "_share_pct")
        parts.append(f"{name}{_fmt(before, '%')}→{_fmt(after, '%')}（{_fmt(diff, '个百分点')}），"
                     f"{_rank(old, metric)}→{_rank(now, metric)}")
    return f"同款{change.matched_skus}款，" + "，".join(parts) + "。"


def _describe(line: PositionLine, compare):
    row, b = line.row, line.row.brand
    d = row.denominator
    available = str(d.expected_cells) if d.expected_cells is not None else "未知"
    parts = [f"品牌销量{_fmt(b and b.units, '台')}/{_fmt(d.units, '台')}，"
             f"量份额{_fmt(b and b.units_share_pct, '%')}，{_rank(row, 'units')}。"
             f"品牌销额{_fmt(b and b.revenue, '元')}/{_fmt(d.revenue, '元')}，"
             f"额份额{_fmt(b and b.revenue_share_pct, '%')}，{_rank(row, 'revenue')}。"]
    if row.market:
        gap = row.revenue_share_gap_pp
        if gap is not None:
            direction = "高于" if gap > 0 else "低于" if gap < 0 else "持平于"
            delta = _fmt(abs(gap), "个百分点") if gap else ""
            parts.append(f"额份额{direction}同期品类基线（{_fmt(row.baseline_revenue_share_pct, '%')}）{delta}。")
        else:
            parts.append("缺有效额份额或基线，强弱待核。")
    if line.contribution_pct is not None:
        parts.append(f"占该渠道品牌销额{_fmt(line.contribution_pct, '%')}。")
    if row.units_rank and row.revenue_rank and row.units_rank != row.revenue_rank and d.units and d.revenue:
        parts.append("量额名次不同，不能据此推断溢价。")
    parts.append(f"量、额实报{d.units_cells}、{d.revenue_cells}格，应报各{available}格。")
    if not b:
        parts.append("范围内没有可核品牌成员。")
    elif b.units is None or b.revenue is None:
        parts.append("缺报项不作零或末位。")
    if d.units == 0 or d.revenue == 0:
        parts.append("零分母指标不判领先。")
    if line.unidentified and line.unidentified.observed_cells:
        parts.append("品牌未知的成交计入分母，不入排名。")
    if line.thin:
        parts.append("品牌或成交覆盖有限，位置仅供核查。")
    if compare:
        parts.append(_shift(line))
    return "".join(parts)


def _name(line):
    r = line.row
    return " · ".join(x for x in (r.market or "品类", r.field, r.field_name, r.band) if x)


def _market_summary(lines, channel, market):
    if market:
        lead = f"核对{market}与同期品类基线"
        return lead + ("，该市场跨渠道方向相反" if channel.reversals else "")
    main = channel.primary_markets
    names = "、".join(_name(lines[i]) for i in main)
    lead = ("已归属销额" + ("并列" if len(main) > 1 else "") + "最高为" + names if main
            else "已归属市场无可确认的正销额")
    for picks, text in [(channel.stronger, "高于基线"), (channel.weaker, "低于基线")]:
        if picks:
            lead += "，" + text + "的有" + _name(lines[picks[0]])
    if set(main) & set(channel.weaker):
        lead += "，主力市场有额份额偏弱的反例"
    if channel.reversals:
        lead += "，" + "、".join(_name(lines[i]) for i in channel.reversals) + "跨渠道方向相反"
    return lead


def _attribution(channel):
    parts = []
    for gap in channel.gaps:
        name = "未归属" if gap.source == "unassigned" else "归属冲突"
        parts.append(f"{name}{gap.members}款，品牌销额{_fmt(gap.revenue, '元')}，"
                     f"占品牌{_fmt(gap.contribution_pct, '%')}。")
    if channel.uncovered_bands:
        parts.append("、".join(channel.uncovered_bands) + "缺同版分档依据，不判断该范围价带地位。")
    return "".join(parts)


def _details(lines, indices, compare):
    return " ".join(_name(lines[i]) + "　" + _describe(lines[i], compare) for i in indices)


def landscape_findings(position: BrandPosition, data: BrandLandscape):
    w = Writer()
    lines = data.lines
    category = LABELS.get(position.scope.category_code, position.scope.category_code)
    weeks = position.windows.current
    when = weeks[0] if len(weeks) == 1 else weeks[0] + "至" + weeks[-1]
    summary = f"{position.brand_name} · {category} · {when}。"
    table = w.cite(summary, "/landscape", "全量品牌位置 " + data.rows_sha256)
    for n, channel in enumerate(data.channels):
        name = channel.channel
        key = channel.baseline
        summary += name + _market_summary(lines, channel, data.market) + "。"
        anchor = _describe(lines[key], data.compare) + _attribution(channel)
        ref = w.cite(anchor, f"/landscape/channels/{n}", "同渠道品牌归属和分档范围")

        def finding(label, indices, detail):
            refs = [w.cite(detail, f"/landscape/lines/{i}",
                           "同范围周成交 " + lines[i].row.weekly_evidence_sha256) for i in indices]
            refs.extend((ref, table))
            w.findings.append(Finding(label=name + " · " + label, detail=detail, evidence_refs=refs,
                                      confidence="coverage" if any(lines[i].thin for i in indices) else "conditional"))

        finding("品类基线", [key], anchor)
        local = [i for i, line in enumerate(lines) if line.row.channel == name and line.row.market]
        bases = [i for i in local if not lines[i].row.field and not lines[i].row.band]
        selected = list(dict.fromkeys([*channel.selected, *channel.primary_markets,
                                       *channel.stronger[:1], *channel.weaker[:1], *channel.reversals]))
        if not selected or data.market:
            selected = list(dict.fromkeys([*selected, *bases[:1]]))
        if selected:
            finding("点名与相对位置" if data.market or channel.selected else "主力与强弱",
                    selected, _details(lines, selected, data.compare))
        if data.breakdown == "field" and not channel.selected:
            w.gaps.append(name + "未见可核实的直接战场。")
        if not bases:
            w.gaps.append(name + "没有已归属的基础市场，不能判断主力市场。")
        for attr, label in [("field", "战场核查"), ("band", "价带核查")]:
            extras = [i for i in local if getattr(lines[i].row, attr) and i not in selected
                      and lines[i].row.brand and lines[i].row.brand.revenue is not None]
            if extras:
                pick = min(extras, key=lambda i: (-lines[i].row.brand.revenue, _name(lines[i])))
                finding(label, [pick], _details(lines, [pick], data.compare))
    if not data.channels:
        w.gaps.append("周表没有可核实的渠道。")
    basis = (f"按分界周{position.price_period}逐周定档。" if any(x.row.band for x in lines) else "")
    if data.compare:
        prior = position.windows.previous
        basis += (f"对照{prior[0]}至{prior[-1]}，仅两期量额全报的同款参与变化比较。"
                  if prior else "没有完整的前期周窗。")
    context = ("按授权主品牌观察，斜线后为同窗同渠道全部授权机型的观察量额。已知品牌分指标排名，并列后跳位。"
               "相对强弱看同期销额份额差，不代表跨期升降。战场重叠，价带可换档，渠道分列不相加。"
               + basis + "判断覆盖全量，原始行可分页核对。")
    questions = (
        answer("如何判断优势市场或薄弱市场？", "比较同渠道同期市场与品类的品牌销额份额，再看品牌成交、排名和覆盖。份额较高不一定贡献最大。", table),
        answer("份额的分母是什么？", "同周同渠道所选范围内全部授权机型的对应指标观察合计。品牌未知的成交也计入。", table),
        answer("为什么不把战场贡献相加？", "同款可能进入多个战场。品牌内部贡献只核对互斥基础市场、未归属与归属冲突。", table),
    )
    return w, summary, context, questions
