"""BA-05 and BA-06 projections. The expert modules own the periods, splits and signals."""
from .diagnosis_findings import urgency
from .manager_brief import movement, name, quote
from .public_report import Document, amount, bounds, pct, price, qty, rounded, shares, trading_scope


def _path(w):
    return f"{qty(w.previous.units)} → {qty(w.current.units)}"


def _trend(t):
    return dict(units=[t.previous.units, t.current.units], change_pct=t.units_growth_pct,
                revenue_cny=[t.previous.revenue, t.current.revenue],
                average_cny=[t.previous.average_cny, t.current.average_cny])


def _diagnose(doc, report, p, records):
    channels = {c.channel: c for c in report.channels}
    assessment = report.assessment
    order = ("investigate", "mixed", "rebound", "resilient", "unknown")
    ranked = sorted(assessment.channels, key=lambda row: order.index(row.signal))
    first = ranked[0]
    priority = first.channel if first.signal in ("investigate", "mixed") else None
    doc.data["priority_channel"] = priority
    doc.details.update(basis="fixed_8w", share_order=["previous", "current", "last_week"])
    notes = []
    paths, splits, relative = [], [], []
    refs = []
    for i, row in enumerate(ranked):
        ch = row.channel
        source = channels[ch]
        t = p.channel_trends[ch]
        market = source.market
        count = market.comparable_other_skus + 1 if market else None
        vol = shares(market.units if market else None)
        rev = shares(market.revenue if market else None)
        ref = doc.cite(f"M{i+1}", f"{ch} · {row.market or '同市场'}固定样本和份额拆解",
                       [source, row, t])
        refs.append(ref)
        a, b = row.units, row.revenue
        records[ch].update(members=count, market=row.market, signal=row.signal,
                           unit_share_pct=vol, revenue_share_pct=rev,
                           market_component_units=rounded(a.market_delta), relative_component_units=rounded(a.relative_delta),
                           market_component_cny=rounded(b.market_delta), relative_component_cny=rounded(b.relative_delta))
        if source.sibling:
            records[ch]["sibling"] = _trend(source.sibling)
        verdict = {"investigate": "两项份额近四周都下降，末周仍未完全恢复",
                   "mixed": "末周仍有份额低于前四周",
                   "rebound": "末周两项份额已回到前四周水平或以上，再看下一周",
                   "resilient": "近四周和末周两项份额均守住基线",
                   "unknown": "缺少可比市场基准，暂不能判断是否恢复"}[row.signal]
        if len(row.below_baseline) == 2:
            verdict = "末周销量份额和销额份额仍低于前四周"
        if row.signal == "unknown":
            doc.gap(f"{ch}的固定市场样本或成交记录不足。")
        latest = t.latest
        direction = "为"
        if latest.units_growth_pct:
            direction = "回升到" if latest.units_growth_pct > 0 else "降至"
        notes.append(f"{ch}末周销量{direction} {qty(latest.current.units)}，{verdict}。")
        detail = f"前四周至近四周销量 {_path(t.recent)}。"
        if t.latest_units_weight_pct is not None:
            detail += f"末周占近四周的 {pct(t.latest_units_weight_pct)}。"
        if vol[0] is not None and vol[2] is not None:
            detail += f"末周销量份额 {pct(vol[2])}，前四周基线 {pct(vol[0])}。"
        doc.add(ch, detail, ref, confidence="conditional")
        paths.append((ch, f"{count} 款" if count else "待核", " → ".join(map(pct, vol)),
                      " → ".join(map(pct, rev))))
        splits.append((ch, qty(a.actual), qty(rounded(a.market_delta)), qty(rounded(a.relative_delta)), amount(b.relative_delta)))
        if b.relative_delta is not None:
            relative.append(f"{ch} {amount(b.relative_delta)}")
        if i == 0 and a.relative_delta is not None:
            doc.ask(f"{ch}销量变化中，有多少与市场同步？",
                    f"实际变化 {qty(a.actual)}。按原份额折算，市场变化对应约 {qty(rounded(a.market_delta))}，"
                    f"相对差额约 {qty(rounded(a.relative_delta))}。这项对照无法确认转单。", ref)
    for i, row in enumerate(ranked):
        if row.signal != "rebound":
            continue
        t = p.channel_trends[row.channel]
        pts = [x for x in p.retail.channels.get(row.channel, ())
               if x.week in p.weekly_edition.weeks[-4:]] if p.weekly_edition else []
        if len(pts) == 4:
            doc.ask(f"{row.channel}为什么还要再看一周？",
                    "近四周销量依次为 " + "、".join(qty(x.units) for x in pts)
                    + f"，末周占 {pct(t.latest_units_weight_pct)}。末周份额回升能否持续，还要看下一完整周。", refs[i])
            break
    primary = channels[first.channel].market
    if primary and first.signal != "unknown":
        doc.ask(f"下一周怎样核对{first.channel}的份额？",
                f"沿用 {primary.comparable_other_skus+1} 款固定样本，复查销量份额和销额份额能否同时达到前四周基线，"
                f"约 {pct(primary.units.previous_share_pct)} 和 {pct(primary.revenue.previous_share_pct)}。"
                "判断时使用未舍入值。", refs[0])
    doc.summary = (f"先查{priority}。" if priority else "") + "".join(notes[:3])
    doc.section("各渠道的恢复节奏", "固定同渠道连续八周可比机型。份额依次为前四周、近四周、末周。",
                refs, ("渠道", "样本", "销量份额", "销额份额"), paths)
    doc.section("四周销量变化怎么拆", "按前期份额乘本期市场销量得到参照销量。参照减前期为市场项，实际减参照为相对项。",
                refs, ("渠道", "实际变化", "市场项", "相对项", "销额相对项"), splits)
    doc.section(f"为什么先查{priority}" if priority else "下一周怎么看",
                ("按原份额折算的销额差额为 " + "，".join(relative) + "。" if relative else "") + urgency(assessment), refs)
    if report.sibling:
        doc.section("同门产品对照", name(report.sibling) + "，分别核对同一渠道，不能推断同门分流。", refs,
                    ("渠道", "本款", "同门"), [(c.channel, _path(c.own), _path(c.sibling))
                                           for c in report.channels if c.sibling])
    doc.next_checks.append((f"核对{priority}主要链接的在售、库存、到手价和活动权益。" if priority else "")
                           + "下一完整周按同一名单复查两项份额。")
    doc.gap("成交变化不能确定原因，库存、活动执行和实际转单需另行核实。", partial=False)


def business(report, diagnosis):
    p = report.own if diagnosis else report.business_performance
    trends = p.channel_trends
    first = next(iter(trends.values()))
    doc = Document(name(p.identity) + (" · 经营诊断" if diagnosis else " · 单品量价"),
                   "各渠道分开观察。", trading_scope(p.scope.category_code, trends, first.recent))
    ref = doc.cite("T", "分渠道周成交 · 相邻一周、四周和十三周", trends)
    doc.details.update(long_previous=bounds(first.long_term.previous), long_current=bounds(first.long_term.current))
    records, rows = {}, []
    for ch, t in trends.items():
        records[ch] = dict(channel=ch, **_trend(t.recent), latest=_trend(t.latest), long_term=_trend(t.long_term))
        rows.append((ch, _path(t.long_term), _path(t.recent), _path(t.latest), pct(t.latest.units_growth_pct),
                     price(t.latest.current.average_cny)))
        for label, w in (("一周", t.latest), ("四周", t.recent), ("十三周", t.long_term)):
            if None in (w.previous.units, w.current.units, w.previous.revenue, w.current.revenue):
                doc.gap(f"{ch}相邻{label}的量额资料不全，缺报按未知处理。")
    doc.details["channels"] = list(records.values())
    contrast = all(t.long_term.units_growth_pct is not None and t.long_term.units_growth_pct > 0
                   and t.recent.units_growth_pct is not None and t.recent.units_growth_pct < 0 for t in trends.values())
    doc.section("一周变化能否改变四周判断", "分渠道对照相邻两期，不合并销量。"
                + ("各渠道近十三周销量增长，近四周却低于前四周。" if contrast else ""), [ref],
                ("渠道", "十三周", "四周", "一周", "周环比", "末周均价"), rows)
    if diagnosis:
        _diagnose(doc, report, p, records)
    else:
        doc.summary = " ".join(f"{ch}近四周{movement(t.recent)}。" for ch, t in list(trends.items())[:3])
        for ch, t in trends.items():
            doc.add(ch, f"末周销量 {_path(t.latest)}，环比 {pct(t.latest.units_growth_pct)}。"
                    f"十三周销量 {_path(t.long_term)}。", ref)
        evidence = doc.cite("O", "同链接到手报价采样", p.offers)
        doc.section("报价与成交", quote(p), [evidence])
        doc.next_checks.append("按同渠道核对下一周成交，单日采价单独核对优惠与库存。")
        doc.ask("近期和较长期走势一致吗？", " ".join(f"{ch}四周 {pct(t.recent.units_growth_pct)}，"
                f"十三周 {pct(t.long_term.units_growth_pct)}。" for ch, t in trends.items()), ref)
        doc.ask("监控报价能否当作成交均价？", quote(p) + " 周成交均价按销额除以销量计算。", evidence, ref)
        doc.ask("末周对四周销量的贡献有多大？", "、".join(f"{ch} {pct(t.latest_units_weight_pct)}"
                for ch, t in trends.items()), ref)
    return doc
