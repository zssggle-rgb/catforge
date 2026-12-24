"""Window the existing de-duplicated weekly facts. Missing cells remain null."""
from datetime import timedelta
from decimal import Decimal
from itertools import pairwise

from .catalog import Record, Text, canonical_hash
from .categories import MonitorRequest, RoutingError, monitor
from .public_contract import Scope
from .public_report import Document, change, pct, price, qty, subject
from .retail import monday


class Cell(Record):
    week: Text
    units: Decimal | None
    average_cny: Decimal | None
    growth_pct: Decimal | None
    revenue_cny: Decimal | None


def _cell(week, point):
    if point is None:
        return Cell(week=week, units=None, average_cny=None, growth_pct=None, revenue_cny=None)
    return Cell(week=week, units=point.units, revenue_cny=point.revenue,
                average_cny=point.average_cny, growth_pct=point.growth_rate)


def _delta(n, up, down, format_value):
    if n is None:
        return ""
    return "，与上周持平" if not n else "，比上周" + (up if n > 0 else down) + format_value(abs(n))


def overview(snapshots, query, all_weeks):
    args = query.model_dump(include=set(MonitorRequest.model_fields))
    if not query.category_code:
        args.pop("version")
    old = MonitorRequest.model_validate(args)
    result = monitor(snapshots, old)
    if not query.category_code:
        items = result.categories
        doc = Document("开放品类", result.summary, Scope(category_code=None), {"categories": items})
        ref = doc.cite("C", "当前授权品类与周表", items)
        doc.section("开放范围", "按授权清单统计。", [ref], ("品类", "本品款数", "竞品款数", "截止周"),
                    [(i.name, str(i.own_count), str(i.competitor_count), i.weeks[-1]) for i in items])
        for i in items:
            doc.add(i.name, f"{i.category_code}，本品 {i.own_count} 款，竞品 {i.competitor_count} 款。", ref)
        return doc, canonical_hash([i.version for i in items]), None

    info, = result.categories
    end = query.end_week or info.weeks[-1]
    if end not in info.weeks:
        raise RoutingError("截止周不在已发布范围内。")
    stop = info.weeks.index(end) + 1
    count = query.weeks or (stop if all_weeks else 1)
    if count > stop:
        raise RoutingError("周窗口超出已发布范围。")
    weeks = info.weeks[stop-count:stop]
    if any(monday(b) - monday(a) != timedelta(days=7) for a, b in pairwise(weeks)):
        raise RoutingError("所选周窗含未发布周，请调整起止范围。")
    channels = (query.channel,) if query.channel else info.channels
    doc = Document("机型监控与周成交", result.summary,
                   Scope(category_code=info.category_code, channels=channels, weeks=(weeks[0], end), last_week=end),
                   {"matches": result.matches, "next_offset": result.next_offset, "products": []},
                   {"series": [], "basis": result.basis})
    aggregates = [o for o in result.observations if o.week in weeks]
    if not query.product:
        doc.details["observations"] = aggregates
        doc.data["category"] = info
    rows = []
    refs = []
    summaries = []
    for item in result.products:
        who = subject(item, "own" if item.own else "competitor")
        for ch in channels:
            points = {p.week: p for p in item.channels.get(ch, ())}
            cells = [_cell(w, points.get(w)) for w in weeks]
            last = cells[-1]
            prev = points.get(info.weeks[stop-2]) if stop > 1 else None
            ref = doc.cite(f"W{len(refs)+1}", f"{item.model} · {ch} · {weeks[0]} 至 {end}",
                           [item.sku, ch, prev, [points.get(w) for w in weeks]])
            refs.append(ref)
            doc.data["products"].append({**who.model_dump(), "in_pool": item.in_pool, "channel": ch, "last_week": last})
            doc.details["series"].append(dict(sku=item.sku, channel=ch, rows=cells))
            if any(c.units is None or c.revenue_cny is None for c in cells):
                doc.gap("所选窗口部分成交缺报，缺报不计作零销量。")
            if query.product:
                line = f"{ch} {end} " + ("销量缺报" if last.units is None else "成交 " + qty(last.units))
                latest = points.get(end)
                if latest:
                    line += _delta(latest.change_units, "增加 ", "减少 ", qty)
                if last.average_cny is not None:
                    line += "。成交均价 " + price(last.average_cny)
                    if prev and latest.previous_evidence_ids:
                        line += _delta(change(last.average_cny, prev.average_cny), "高 ", "低 ", price)
                summaries.append(line + "。")
                if len(cells) > 1:
                    complete = all(c.units is not None for c in cells)
                    doc.add(f"{ch}近 {count} 周销量", " → ".join(qty(c.units) for c in cells)
                            + ("，各周均有记录。" if complete else "。"), ref)
                rate = "相邻周销量不完整或前周为零，不计算增幅。"
                if last.growth_pct is not None and prev:
                    rate = f"{last.growth_pct:+.2f}%，前一周为 {qty(prev.units)}。"
                doc.add(f"{ch}最近一周销量环比", rate, ref)
            rows.extend((item.model, ch, c.week, qty(c.units), price(c.revenue_cny),
                         price(c.average_cny) if c.average_cny is not None else "无法计算", pct(c.growth_pct))
                        for c in cells)
    if not refs:
        refs.append(doc.cite("W", "授权监控清单", [info, result.matches]))
    if query.product and summaries:
        item = result.products[0]
        doc.title = f"{item.brand or ''} {item.model} · 周成交"
        doc.summary = " ".join(summaries)
    elif not query.product:
        doc.summary = f"{info.name}共 {result.matches} 款授权机型，本页 {len(result.products)} 款，截止 {end}。"
        for i, item in enumerate(result.products):
            doc.add(item.model, f"{item.brand or ''} {item.sku}，{'本品' if item.own else '竞品'}。",
                    *refs[i*len(channels):(i+1)*len(channels)] or refs, confidence="coverage")
    doc.section("周成交明细", "只统计实报成交。环比沿用同渠道相邻周，窗口首周可引用上周。", refs,
                ("型号", "渠道", "周", "销量", "销额", "均价", "销量环比"), rows)
    return doc, info.version, info.weekly_version
