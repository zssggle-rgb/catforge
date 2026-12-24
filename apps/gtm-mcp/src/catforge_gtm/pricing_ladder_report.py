"""PS-03 business summary with the complete category ledger in the structured result."""

from decimal import Decimal

from .brief import Finding, Presentation, Writer, answer
from .catalog import Record, Text
from .pricing_ladder import PricingLadder
from .pricing_review import PricingReview, pricing_review


class PricingLadderData(Record):
    summary: Text
    pricing_ladder: PricingLadder
    pricing_review: PricingReview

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


def _finding(w, label, text, *paths, confidence="conditional"):
    refs = tuple(w.cite(text, path, label) for path in paths)
    result = Finding(label=label, detail=text, evidence_refs=refs, confidence=confidence)
    w.findings.append(result)
    return result


def _member(sku):
    return "/pricing_ladder/members/" + sku.replace("~", "~0").replace("/", "~1")


def _gap(value):
    if value is None:
        return "待核"
    if 0 < abs(value) < Decimal("0.01"):
        return ("低" if value < 0 else "高") + "不足一分"
    return f"{value:+,.2f} 元"


_STATUS = dict(unknown="缺另一渠道可比价", base_tie="基准同价，无高低之分", reversed="价序反转",
               tied="变为同价", narrowed="价差收窄", unchanged="价差不变", widened="价差拉开")


def _order(data, row):
    low, high = (data.members[k] for k in (row.lower_sku, row.upper_sku))
    label = "活动假设" if row.basis == "trial" else data.compare_channel or "本渠道"
    price = f"基准差 {_gap(row.before_gap_cny)}"
    if row.basis == "channel":
        price = f"成交均价 {high.price_cny:,.2f} 对 {low.price_cny:,.2f} 元，{price}"
    if row.after_gap_cny is not None:
        price += f"，对照差 {_gap(row.after_gap_cny)}"
    if row.basis == "channel" and not data.compare_channel and row.status == "unknown":
        return f"{high.model} 对 {low.model}，{price}。只有本渠道观察，不能判断反转。"
    return f"{high.model} 对 {low.model}，{price}。{label}{_STATUS[row.status]}。"


def _risk_findings(w, data, review):
    if not review.comparisons:
        return ()
    lead = review.comparisons[0]
    rows = [lead]
    example = next((r for r in review.comparisons if r.status != lead.status), None)
    if example:
        rows.append(example)
    results = []
    for i, row in enumerate(rows):
        index = review.comparisons.index(row)
        refs = [f"/pricing_review/comparisons/{index}", _member(row.lower_sku), _member(row.upper_sku)]
        detail = _order(data, row)
        if row.basis == "channel":
            pair = data.adjacent[row.adjacent_index]
            refs.append(f"/pricing_ladder/adjacent/{row.adjacent_index}")
            detail += f"确认同系列「{pair.series}」。" if pair.series else "同品牌同市场参考，系列待核。"
            if pair.promotion_reference:
                p = pair.promotion_reference
                detail += f"两价之间的分级参考为 {p.minimum_cny:,.2f} 至 {p.maximum_cny:,.2f} 元，不是核准底价。"
        else:
            refs.append("/pricing_review/items")
        results.append(_finding(w, "优先核价" if not i else "另一组对照", detail, *refs))
    return results


def _value_finding(w, data, review):
    if not review.comparisons:
        return _finding(w, "价值依据", "缺少可核的相邻价格对，不能判断升级价差。",
                        "/pricing_review/comparisons", "/pricing_ladder/unknown_band")
    pair = review.comparisons[0]
    refs = ["/pricing_review/comparisons/0", _member(pair.lower_sku), _member(pair.upper_sku)]
    lines = []
    for links, name in ((pair.shared, "双方共同"), (pair.upper_only, "上档另见")):
        if links:
            value, need = links[0]
            if data.values.get(value) and data.needs.get(need):
                lines.append(f"{name}「{data.values[value]}」对应「{data.needs[need]}」。")
            else:
                lines.append(f"{name}的价值或任务原名待核。")
    if lines:
        refs.extend(("/pricing_ladder/values", "/pricing_ladder/needs"))
    if not pair.shared:
        lines.append("未核实共同的价值与选购任务，不代表缺少功能。")
    lines.append("关键规格仍待同口径核实，不能据此认定溢价合理。")
    return _finding(w, "价值依据", "".join(lines), *refs)


def _series_finding(w, data, review):
    overlaps = [r for r in review.series if r.relation == "overlap"]
    touches = [r for r in review.series if r.relation == "touch"]
    refs = ["/pricing_review/series", "/pricing_ladder/series_ranges", "/pricing_ladder/brand_market_ranges",
            "/pricing_ladder/own_unknown_series"]
    body = (f"确认系列价域 {len(data.series_ranges)} 组，同品牌同市场观察组 {len(data.brand_market_ranges)} 组，"
            f"本品系列待核 {len(data.own_unknown_series)} 款。")
    if review.series:
        body += f"重叠 {len(overlaps)} 对，边界相接 {len(touches)} 对。"
        row = (overlaps or touches or review.series)[0]
        a, b = data.series_ranges[row.left], data.series_ranges[row.right]
        body += f"{a.market} 的{a.series}与{b.series}"
        if row.relation == "separate":
            body += f"相隔 {_gap(row.width_cny)}。"
        else:
            body += f"交集内实有 {len(row.inside)} 款，不能据此推断同价或互相替代。"
    else:
        body += "没有可核的确认系列对，重叠待核。"
    return _finding(w, "系列价域", body, *refs)


def _trial_findings(w, data, review):
    if not review.items:
        return None
    lines = []
    for item in review.items:
        lines.append(f"{item.model} 假设从 {item.before_cny:,.2f} 到 {item.after_cny:,.2f} 元。")
        if item.discounts:
            rule = {True: "按可叠加假设", False: "互斥，仅单项", None: "叠加待核，仅单项"}[item.can_stack]
            lines.append(f"{rule}试算。")
    first = review.items[0]
    lines.append(f"适用期 {first.valid_from} 至 {first.valid_until}。")
    refs = ["/pricing_review/items", "/pricing_review/withdrawals", *(_member(i.sku) for i in review.items)]
    if review.withdrawals:
        # Keep the named interaction visible if a third, unchanged model is the most urgent risk.
        named = {i.sku for i in review.items}
        lead = next(row for row in review.comparisons if row.basis == "trial" and
                    named <= {row.lower_sku, row.upper_sku})
        lines.append(_order(data, lead))
        refs.append(f"/pricing_review/comparisons/{review.comparisons.index(lead)}")
        refs.extend(_member(k) for k in (lead.lower_sku, lead.upper_sku) if _member(k) not in refs)
        for step in review.withdrawals:
            item = next(i for i in review.items if i.sku == step.removed_sku)
            if step.removed_sku not in (lead.lower_sku, lead.upper_sku):
                continue
            changed = next(r for r in step.comparisons if (r.lower_sku, r.upper_sku) == (lead.lower_sku, lead.upper_sku))
            term = item.discounts[step.removed_term] if step.removed_term is not None else None
            if term:
                label = {"amount": "减免额", "discount": "应付比例", "reduction": "降幅"}[term.kind]
                name = f"{term.condition}（{label} {term.value}{' 元' if term.kind == 'amount' else ''}）"
            else:
                name = "候选价"
            lines.append(f"单撤 {item.model} 的{name}，该对价差 {_gap(changed.after_gap_cny)}，{_STATUS[changed.status]}。")
        lines.append("全部撤回则恢复假设基准。")
    else:
        lines.append("无可比档位，不判断撤回后价序。")
    return _finding(w, "撤回试算", "".join(lines), *refs)


def pricing_ladder_report(data, query):
    review = pricing_review(data, query.pricing_trial)
    own = sum(member.in_brand_scope for member in data.members.values())
    w = Writer()
    w.gaps.extend(review.limitations)
    risk = sum(r.status in ("tied", "reversed", "narrowed") for r in review.comparisons)
    unknown = sum(r.status in ("unknown", "base_tie") for r in review.comparisons)
    total = len(review.comparisons)
    summary = f"{data.week} {data.channel}，{data.brand or '授权本品'}"
    if not review.bands_available:
        summary += "所在版本缺少该渠道的价格带分界，无法核对价序。"
    elif not total:
        summary += "暂无可核邻档，不代表没有重叠或倒挂。"
    else:
        summary += f"可核对 {total - unknown} 项价序，需核价 {risk} 项，无法判断 {unknown} 项。"
    orders = _risk_findings(w, data, review)
    trial = _trial_findings(w, data, review)
    value = _value_finding(w, data, review)
    coverage = f"整类 {len(data.members)} 款，选中本品 {own} 款，未分档 {len(data.unknown_band)} 款。"
    if data.compare_channel:
        coverage += f"与{data.compare_channel}同周可比的本品 {own - len(data.own_unpaired_prices)} 款。"
    elif review.bands_available:
        coverage += "未给对照渠道，单渠道排序不能证明没有倒挂。"
    if risk:
        coverage += f"需核价涉及去重本品 {len(review.risk_skus)} 款，同周观察销额 {review.risk_revenue_cny:,.2f} 元。"
    _finding(w, "核价覆盖", coverage, "/pricing_ladder/members", "/pricing_ladder/unknown_band",
             "/pricing_review/comparisons", "/pricing_review/missing_price", "/pricing_review/risk_skus",
             "/pricing_ladder/own_unpaired_prices", *(("/pricing_review/risk_revenue_cny",) if risk else ()),
             confidence="coverage")
    if review.bands_available:
        _series_finding(w, data, review)
        gaps = [data.tiers[g.tier] for g in review.vacancies if g.status == "observed_gap"]
        message = (f"有成交参照且本品未覆盖 {len(gaps)} 档，"
                   f"另有 {sum(g.status == 'check_unknown' for g in review.vacancies)} 档需先查未分档本品。")
        if gaps:
            message += f"先查{gaps[0].market}的{gaps[0].band}，不直接建议补款。"
        _finding(w, "观察缺档", message, "/pricing_ladder/tiers", "/pricing_review/vacancies", confidence="coverage")
    checks = _finding(w, "核价条件", "".join(review.limitations), "/pricing_review/limitations",
                      "/pricing_ladder/normal_and_promotion_checks")
    if not trial:
        for sku, member in data.members.items():
            if not member.in_brand_scope:
                continue
            price = f"{member.price_cny:,.2f} 元" if member.price_cny is not None else "待核"
            body = f"{member.model}，{data.channel}均价{price}。"
            if data.compare_channel:
                other = member.compare_price_cny
                body += f"{data.compare_channel}均价" + (f"{other:,.2f} 元。" if other is not None else "待核。")
            _finding(w, "本品成交", body, _member(sku), confidence="coverage")

    def follow(question, row):
        body = row.detail
        if len(body) > 1200 and row is trial and review.withdrawals:
            # Preserve whole statements and explicitly identify the abridged counterfactual.
            first = review.withdrawals[0]
            step = next(i for i in review.items if i.sku == first.removed_sku)
            term = step.discounts[first.removed_term].condition if step.discounts else "候选价"
            body = (f"仅列首项撤回。单撤 {step.model} 的{term}，其余条件不变，"
                    f"该款到手价为 {first.prices_cny[step.sku]:,.2f} 元。完整逐项价序见撤回试算。")
        return answer(question, body, *row.evidence_refs)

    questions = (follow("哪两款要先核？", orders[0] if orders else checks),
                 follow("价差对应什么价值？", value),
                 follow("取消叠加后价序如何？" if trial else "哪些条件还不能核准？", trial or checks))
    result = PricingLadderData(summary=summary, pricing_ladder=data, pricing_review=review)
    meta = w.finish(result, "冰箱品类 · 价格体系方案", "观察成交价按单渠道和完整机型对齐。优先核价按所选本品全范围排序。",
                    "先核对同款权益与成本，再决定是否保留价差或撤销叠加。", questions, query)
    return PricingLadderReport(**result.model_dump(), version=data.version, **meta)
