"""Introduce the candidate portfolio choices with their review gates."""

from collections import Counter

from .brief import Finding, Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text
from .portfolio_coverage_review import PortfolioCoverageReview
from .portfolio_plan import PortfolioPlan

LABELS = {"core_sales_candidate": "主销候选", "upgrade_candidate": "升级候选",
          "coverage_candidate": "覆盖或补位候选", "verify": "分工待核"}


class PortfolioPlanData(Record):
    scope: ProductScope
    version: Text
    summary: Text
    portfolio_plan: PortfolioPlan
    coverage_review: PortfolioCoverageReview

    @property
    def weekly_edition(self):
        return self.portfolio_plan.weekly_edition


class PortfolioPlanReport(PortfolioPlanData, Presentation):
    pass


ACTIONS = {"protect": "优先保留", "verify": "先核资料", "test_swap": "可试换验证",
           "observe": "维持观察", "unavailable": "承接待核"}
DIRECTIONS = {"coordinate": "先核同门供给", "verify": "补齐资料", "test_new": "验证补位"}
KINDS = {"band": "价档", "combination": "任务", "field": "战场", "audience": "客群", "scene": "场景"}


def _add(writer, label, detail, *paths, confidence="conditional"):
    refs = tuple(writer.cite(detail, path, label) for path in paths)
    row = Finding(label=label, detail=detail, evidence_refs=refs, confidence=confidence)
    writer.findings.append(row)
    return row


def _list(names, count=3):
    return "、".join(names[:count]) + (f"等 {len(names)} 款" if len(names) > count else "")


def _observation(plan):
    channel, = plan.business.channels
    current = channel.own.current
    q = f"{current.units:,f} 台" if current.units is not None else "销量待核"
    r = f"{current.revenue:,.2f} 元" if current.revenue is not None else "销额待核"
    line = (f"本窗已报 {q}、{r}。量、额各报 {current.units_cells}、{current.revenue_cells} 格，"
            f"应有 {current.expected_cells} 个款周。")
    delta = channel.matched_change
    if delta:
        line += f"同款齐报部分较对照期销额 {delta.revenue_delta:+,.2f} 元。"
    return line


def _roles(plan, review):
    counts = Counter(r.role for r in plan.roles)
    detail = f"{len(review.eligible_skus)} 款达到分工比较条件。"
    if not review.comparable_bands:
        return f"本版缺少该渠道的价格带分界。{len(plan.roles)} 款仅核实名单与成交，暂不能确认撤款后由谁承接。"
    for role, label in LABELS.items():
        names = [r.identity.model for r in plan.roles if r.role == role]
        detail += f"{label} {counts[role]} 款" + ("，如 " + _list(names) if names else "") + "。"
    tied = Counter(r.identity.market for r in plan.roles if r.role == "core_sales_candidate")
    if any(n > 1 for n in tied.values()):
        detail += "同一市场最高销量有并列，均需保供。"
    upgrade = next((r for r in plan.roles if r.role == "upgrade_candidate"), None)
    if upgrade:
        detail += upgrade.identity.model + " " + upgrade.reasoning
    return detail


def _change(action, review, models):
    names = _list([m.model for m in action.removed])
    if action.lost is None:
        return names + " 未取得可比价档，不能判断移除影响。"
    text = f"若移除 {names}，"
    if action.lost:
        cells = [review.coverage[i] for i in action.lost]
        counts = Counter(c.kind for c in cells)
        detail = "、".join(f"{label} {counts[k]}" for k, label in KINDS.items() if counts[k])
        sample = next((c for c in cells if c.kind == "combination"), cells[0])
        text += f"失去已证覆盖（{detail}）。例如 {sample.market} · {sample.band} · {sample.label}。"
        if action.other_bands:
            alternates = sorted({models[s] for row in action.other_bands for s in row.skus})
            text += (f"其他档有 {_list(alternates)}。假设能移至本档承接相同任务，"
                     f"仍有 {len(action.after_assumed_transfer)} 项需补齐。跨档假设不抵扣原缺口。")
    elif not action.retained:
        text += "本次缺少可验证的覆盖记录，不能判断断档或替代。"
    else:
        text += "在已证范围未见断档，仍需核实使用条件。"
    if action.retained:
        row = next((r for r in action.retained if review.coverage[r.coverage].kind == "combination"),
                   action.retained[0])
        text += f"「{review.coverage[row.coverage].label}」仍有 {_list([models[s] for s in row.skus])} 覆盖。"
    if action.unresolved:
        text += f"{len(action.unresolved)} 款资料未齐，实际缺口待核。"
    if any(r.role == "core_sales_candidate" for r in action.removed):
        text += "涉及主销候选，优先保供。"
    if action.exposed_revenue is not None:
        text += f"涉及本窗销额 {action.exposed_revenue:,.2f} 元，不代表预计损失。"
    if action.overlap_reviews:
        text += f"有 {len(action.overlap_reviews)} 对同档重叠下滑记录。"
    else:
        text += "未满足同档重叠且可比销额下降的复核条件。"
    return text


def _gap(gap):
    text = f"{gap.market} · {gap.band}，{gap.need} × {gap.value}。"
    if gap.other_own:
        text += f"同门有 {_list([s.model for s in gap.other_own])}，先核渠道、权益与可售。"
    if gap.competitors:
        text += f"同题对手有 {_list([s.model for s in gap.competitors])}。"
    if gap.fields:
        field = gap.fields[0]
        reason = "未观察到本品有效成交" if field.position == "own_not_observed" else "本品份额相对偏弱"
        text += f"战场 {field.code} 在此档{reason}。"
    text += f"期末周去重参考销额 {gap.observed_revenue:,.2f} 元，不可跨任务相加。"
    if gap.unresolved:
        text += f"仍有 {len(gap.unresolved)} 款未核清，先补资料。"
    if gap.partial:
        text += f"另有 {len(gap.partial)} 款仅部分关联，需核同题原文。"
    if gap.competitors and not gap.comparable:
        text += "对手的适用前提或同题参数支持未齐，先查标准。"
    if gap.direction == "test_new":
        text += "先排查断供。现款无法覆盖时再验证新品。"
    return text


def describe_portfolio_plan(plan: PortfolioPlan, query: Options, review: PortfolioCoverageReview) -> PortfolioPlanReport:
    business = plan.business
    scope = " · ".join([business.brand or "全体本品", business.selection.market or "全品类", plan.channel])
    w = Writer()
    models = {r.identity.sku: r.identity.model for r in plan.roles}
    indices = {r.identity.sku: i for i, r in enumerate(plan.roles)}
    action_count = Counter(a.status for a in review.actions)
    summary = f"{scope}。该范围授权本品 {review.own_count} 款，本次纳入 {len(models)} 款。"
    if not review.comparable_bands:
        summary += review.limitations[0]
    elif review.remove_skus:
        summary += "联合移除试算。" + ACTIONS[review.actions[0].status] + "，不执行撤款。"
    else:
        summary += (f"优先保留 {action_count['protect']} 款，先核资料 {action_count['verify']} 款，"
                    f"可试换验证 {action_count['test_swap']} 款。")
    _add(w, "分工依据", _roles(plan, review), "/portfolio_plan/roles", "/coverage_review/eligible_skus",
         "/coverage_review/comparable_bands")
    _add(w, "组合成交", _observation(plan) + " BA-04 分析号 " + review.contribution_analysis_id,
         "/portfolio_plan/business/channels/0", "/coverage_review/contribution_analysis_id", confidence="observed")
    actions = []
    for i, action in enumerate(review.actions):
        paths = [f"/coverage_review/actions/{i}", "/coverage_review/coverage"]
        paths.extend(f"/portfolio_plan/roles/{indices[m.sku]}" for m in action.removed)
        actions.append(_add(w, ACTIONS[action.status], _change(action, review, models), *paths))
    weak = {s for r in plan.replacement_reviews for s in r.weak_skus}
    review_text = (f"同档重叠且可比销额下降共 {len(plan.replacement_reviews)} 对，去重涉及减额款 {len(weak)} 款。"
                   "同题重合仍需核对配置、供应和使用约束。")
    if not review.comparable_bands:
        review_text = "缺同版价格带，不能判断重合、断档、补位或替换。"
    _add(w, "合并复核", review_text, "/portfolio_plan/replacement_reviews", "/coverage_review/comparable_bands")
    count = len(review.opportunities)
    line = f"本次有 {count} 条补位核查线索，先分清同门可供、资料欠缺和有同题成交的对手。" if count else (
        "暂未得到可确认的补位线索。先核价档、直接选购证据和实际可售范围。")
    gap_paths = ["/coverage_review/opportunities"]
    for direction in DIRECTIONS:
        index = next((i for i, r in enumerate(review.opportunities) if r.direction == direction), None)
        if index is not None:
            gap_paths.append(f"/coverage_review/opportunities/{index}")
            line += DIRECTIONS[direction] + "。" + _gap(review.opportunities[index])
    gap = _add(w, "补位顺序", line, *gap_paths)
    gate = _add(w, "试换条件", "先核库存、可售和生命周期，再看现款补供、改款或新品。"
                "验证通过后小范围新旧并售，同渠道同窗观察组合量额、缺货和同门价序。"
                "关键需求无人承接、供应中断或触及约定损失线时暂停替换，恢复原供给。",
                "/portfolio_plan/gates", "/coverage_review/limitations")
    w.gaps.extend(review.limitations)
    if plan.unknown_series:
        w.gaps.append(f"{len(plan.unknown_series)} 款没有确认系列，按型号核查。")
    if review.unknown_brand:
        w.gaps.append(f"{len(review.unknown_brand)} 款主品牌未知，不能从型号推定。")
    check = w.cite("按本次移除组查看剩余成员", "/coverage_review/actions", "逐项覆盖变化")
    support = w.cite("同档任务与证据", "/coverage_review/coverage", "覆盖索引")
    first = "独立单撤按逐款结果核对，不能拼成联撤。" if not review.remove_skus else "仅核本次联合移除。"
    if not review.comparable_bands or not actions:
        first = "缺可比价档或授权本品，暂不能确认撤款后由谁承接。"
    elif review.remove_skus:
        first += actions[0].detail
    else:
        first += "先保护已证唯一覆盖和主销供给。其他款须核对同档任务、适用条件及实际可售。"
        for action in review.actions:
            name = action.removed[0].model
            left = sorted({models[s] for item in action.retained for s in item.skus
                           if review.coverage[item.coverage].kind == "combination"})
            detail = (f"{name} 撤下后仍有 {_list(left)} 覆盖部分同档任务" if left
                      else f"{name} 撤下后暂无已证同档任务承接款")
            detail += f"，仍失去 {len(action.lost)} 项已证覆盖。" if action.lost else "，实际替换待核。"
            if len(first + detail) > 1160:
                first += "其余单撤结果请逐款核对原表。"
                break
            first += detail
    questions = (answer("移除后谁能承接？", first, check, support),
                 answer("哪些缺口先补资料？", gap.detail, *gap.evidence_refs),
                 answer("先验证什么再换代？", gate.detail, *gate.evidence_refs))
    data = PortfolioPlanData(scope=plan.scope, version=plan.version, summary=summary, portfolio_plan=plan,
                             coverage_review=review)
    window = business.windows
    context = f"组合成交 {window.current[0]} 至 {window.current[-1]}。"
    if window.previous:
        context += f"对照 {window.previous[0]} 至 {window.previous[-1]}。"
    context += (f"按 {plan.layout_week} 成交定位，分界发布期 {plan.price_period}。" if review.comparable_bands
                else "缺同版价带，未确认分工。")
    meta = w.finish(data, "产品线布局方案", context, plan.gates[0], questions, query)
    return PortfolioPlanReport(**data.model_dump(), **meta)
