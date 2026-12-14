"""Explain the published choice graph or the explicitly requested original rankings."""

from .analysis import Report
from .brief import Options, Presentation, Writer, answer
from .catalog import require
from .impact import Impact, ImpactQuery, impact
from .release import Snapshot


class ImpactRequest(ImpactQuery, Options):
    pass


class ChoiceReport(Impact, Presentation):
    pass


class RankingReport(Report, Presentation):
    pass


def _choices(w, data):
    first = None
    for i, match in enumerate(data.matches):
        for name, edge in (("own_to_competitor", match.own_to_competitor),
                           ("competitor_to_own", match.competitor_to_own)):
            if not edge:
                continue
            own = match.own.model
            forward = name == "own_to_competitor"
            anchor, peer = (own, data.competitor.model) if forward else (data.competitor.model, own)
            detail = "我品的备选中出现了这款竞品。" if forward else "竞品的备选中出现了这款我品。"
            if len(data.matches) > 1:
                detail = f"考虑 {anchor} 时，{peer} 也在备选中。"
            reason = edge.rationale
            if reason:
                if len(data.matches) > 1 or match.direction == "mutual":
                    detail += reason.reason
                else:
                    detail += f"顾客要解决的是“{reason.decision.task}”。"
                if reason.quote and reason.channel:
                    q = reason.quote
                    diff = q.difference if forward else -q.difference
                    delta = f"{'高' if diff > 0 else '低'} {abs(diff):,.2f} 元" if diff else "相同"
                    detail += f" {data.scope.period} {reason.channel}，竞品均价与我品相同。" if not diff else (
                        f" {data.scope.period} {reason.channel}，竞品均价比我品{delta}。")
            label = own if len(data.matches) > 1 else "选购条件"
            ref = w.add(label, detail, f"/matches/{i}/{name}", "选购关系", "conditional")
            if first is None:
                first = (ref, reason, own)
    c = data.coverage
    coverage = f"负责 {c.own_count} 款，图中覆盖 {c.covered_own} 款，命中 {c.distinct_hits} 款。"
    gap = f"{len(data.no_link_own)} 款未见关系，{len(data.uncovered_own)} 款未入图。两组都不能据此排除竞争。"
    if c.covered_own != c.distinct_hits or data.uncovered_own:
        w.gaps.append(gap)
    if not data.evidence_visible:
        w.gaps.append("当前权限只展示关系，购买条件和报价依据不可见。")
    if not c.covered_own:
        return coverage, "补齐我品选购关系后重查。", []
    cov = w.add("覆盖范围", coverage, "/coverage", "选购图与责任清单", "coverage")
    scope_q = answer("其余我品能排除竞争吗？", gap if c.distinct_hits < c.own_count else
                     "本次范围内全部命中。范围之外的型号没有纳入判断。", cov)
    if first is None:
        return coverage, "先核对覆盖范围，再检查双方的购买条件。", [
            answer("本次反查查到了什么？", coverage + "已覆盖的我品没有命中本版关系。", cov),
            scope_q, answer("怎样进一步判断？", "补齐未覆盖型号，并核对相同需求下顾客会同时考虑的方案。", cov)]
    ref, reason, model = first
    label = (data.matches[0].own.brand or "") + " " + model
    title = f"先看{label.strip()}。" if c.distinct_hits == 1 else f"有 {c.distinct_hits} 款我品值得逐款对照。"
    focus = "核实顾客的硬性条件，再判断预算差异。"
    if reason:
        d = reason.decision
        if c.distinct_hits == 1 and data.matches[0].direction != "mutual":
            title += reason.reason
        choice = answer(f"什么条件会改变 {model} 与竞品的选择？",
                        f"先看是否满足“{d.required}”，再确认“{d.preference}”是否必须。{reason.reason}"[:1100], ref)
        if reason.quote and reason.channel:
            price = answer("这次价差意味着要跟价吗？",
                           f"两款在{reason.channel}的均价相差 {abs(reason.quote.difference):,.2f} 元。"
                           f"如果顾客首先要求“{d.required}”，要先核对两款是否满足。单周价差不能确定调价幅度。", ref)
        else:
            price = answer("预算会改变判断吗？", "缺少可比的渠道报价。需核对同日同权益的到手价和顾客预算。", ref)
    else:
        choice = answer("这次关系从哪一款出发？", w.findings[0].detail, ref)
        price = answer("能判断威胁程度吗？", "目前只看到选购关系。需要同渠道多期成交和顾客取舍证据。", ref)
    return title, focus, [choice, price, scope_q]


def _rankings(w, data):
    c = data.coverage
    detail = f"原榜前 {data.top_n} 名及并列覆盖的关联中，{c.own_count} 款我品命中 {c.distinct_hits} 款。"
    ref = w.add("榜单范围", detail, "/coverage", "原榜", "coverage")
    for i, pair in enumerate(data.comparisons):
        ranks = [f"{label}第 {d.pair.rank} 名" for label, d in (
            ("我品榜", pair.own_to_competitor), ("竞品榜", pair.competitor_to_own)) if d.status == "matched"]
        if ranks:
            w.add(pair.own.model, "，".join(ranks) + "。", f"/comparisons/{i}", "已发布原榜")
    w.gaps.append(data.limits)
    return data.summary, "回到两款的购买条件，核实哪些要求会改变入选。", [
        answer("本次按多大范围反查？", detail, ref),
        answer("名次靠前说明威胁大吗？", "名次只反映本期榜单相关性。判断动态威胁还需要多期成交和实际取舍。", ref),
        answer("没入榜就没有竞争吗？", f"本次有 {c.incomplete} 款判断不完整。缺榜、截断或落在范围外都不能排除竞争。", ref)]


def explain_impact(snapshot: Snapshot, query: ImpactRequest):
    require(snapshot.choices or snapshot.rankings, "缺少竞品关系")
    return format_impact(impact(snapshot, query), query)


def format_impact(data: Impact | Report, query: ImpactRequest):
    w = Writer()
    model = ChoiceReport if isinstance(data, Impact) else RankingReport
    title = (((data.competitor.brand or "") + " " + data.competitor.model).strip()
             if data.competitor else "竞品") + " 会和哪些我品争取顾客？"
    summary, focus, questions = data.summary, "请核对型号和可用范围。", []
    if data.coverage:
        if isinstance(data, Impact):
            summary, focus, questions = _choices(w, data)
            if query.view == "both" and not data.rankings:
                w.gaps.append("未绑定品牌原榜。")
        else:
            summary, focus, questions = _rankings(w, data)
    else:
        w.gaps.append(focus)
    fields = w.finish(data, title, "选购关系观察期 " + data.scope.period, focus, questions)
    return model(**{**data.model_dump(), "summary": summary}, **fields)
