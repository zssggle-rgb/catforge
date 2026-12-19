"""Explain the published choice graph or the explicitly requested original rankings."""

import re
from decimal import Decimal
from typing import Literal

from pydantic import model_validator

from .analysis import Report
from .brief import Options, Presentation, Writer, answer
from .catalog import require
from .competitor_dynamics import dynamics_report, read_competitor_dynamics
from .impact import Impact, ImpactQuery, impact
from .own_competitors import OwnCompetitors
from .release import Snapshot
from .recommendations import Suggestions


class ImpactRequest(ImpactQuery, Options):
    view: Literal["auto", "choices", "rankings", "both", "dynamics"] = "auto"

    @model_validator(mode="after")
    def dynamics_requires_competitor(self):
        require(self.view != "dynamics" or self.competitor is not None, "竞争变化请按竞品反查")
        return self


class ChoiceReport(Impact, Presentation):
    pass


class RankingReport(Report, Presentation):
    pass


class OwnCompetitorReport(OwnCompetitors, Presentation):
    pass


def _price_free(text, quote):
    """Drop a whole field rather than changing its meaning by removing just a price."""
    if re.search(r"元|￥|¥|CNY|RMB|价格|价差|均价|同价|降价|低价|更贵|便宜|多付|少付|多花|少花|预算", text, re.I):
        return False
    if quote:
        values = {abs(quote.anchor), abs(quote.peer), abs(quote.difference)}
        if any(abs(Decimal(n)) in values for n in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))):
            return False
    return True


def _choices(w, data, query):
    edges = []
    for i, match in enumerate(data.matches):
        for name, edge in (("own_to_competitor", match.own_to_competitor),
                           ("competitor_to_own", match.competitor_to_own)):
            if not edge:
                continue
            own = match.own.model
            forward = name == "own_to_competitor"
            anchor, peer = (own, data.competitor.model) if forward else (data.competitor.model, own)
            detail = f"考虑 {anchor} 时，{peer} 也在备选中。"
            reason = edge.rationale
            if reason and _price_free(reason.decision.task, reason.quote):
                # A legacy choice quote is not a weekly transaction. Keep the raw edge for audit only.
                detail += f"图谱中的选购任务是“{reason.decision.task}”。"
            ref = w.add(own, detail, f"/matches/{i}/{name}", "选购关系", "conditional")
            edges.append((match, name, reason, ref, detail, i))

    c = data.coverage
    coverage = f"负责 {c.own_count} 款，图中覆盖 {c.covered_own} 款，命中 {c.distinct_hits} 款。"
    gap = f"{len(data.no_link_own)} 款未见关系，{len(data.uncovered_own)} 款未入图。"
    if c.covered_own != c.distinct_hits or data.uncovered_own:
        w.gaps.append(gap + "两组都不能据此排除竞争。")
    if not data.evidence_visible:
        w.gaps.append("当前权限只展示关系，购买条件和报价依据不可见。")
    if not c.covered_own:
        return coverage, "补齐我品选购关系后重查。", []
    cov = w.add("覆盖范围", coverage, "/coverage", "选购图与责任清单", "coverage")
    bound = w.cite(gap, "/coverage", "责任款数减覆盖数、覆盖数减命中数")
    title = coverage
    if c.distinct_hits == 1:
        row = data.matches[0]
        title = f"本版命中 {row.own.brand or ''} {row.own.model}。" + coverage
        rationale = edges[0][2]
        if row.direction != "mutual" and rationale and _price_free(rationale.reason, rationale.quote):
            title += rationale.reason
    focus = "按选购关系的方向，逐款比较配置、卖点和成交表现。" if edges else "先核对已覆盖型号和未入图清单。"
    pool = Suggestions(query.displayed_summary or title)
    for match, name, reason, ref, detail, i in edges:
        if not reason:
            continue
        d = reason.decision
        pointer = f"/matches/{i}/{name}/rationale"
        priority = 1 if match.direction == "mutual" else 2
        if all(_price_free(x, reason.quote) for x in (d.required, d.preference)):
            boundary = reason.reason if _price_free(reason.reason, reason.quote) else ""
            action = (f"图谱将“{d.required}”作为从 {reason.anchor.model} 换到 {reason.peer.model} 的前提，"
                      f"将“{d.preference}”列为对照项。{boundary}")
            pool.offer("condition", priority, f"图谱如何比较两款的「{d.preference}」？",
                       action, ref, w.cite(action, pointer, "选购条件"), anchors=(d.preference, match.own.model))
        if not all(_price_free(x, reason.quote) for x in (d.gain, d.tradeoff)):
            continue
        cost = f"从 {reason.anchor.model} 换到 {reason.peer.model}，可能得到“{d.gain}”，需权衡“{d.tradeoff}”。"
        pool.offer("tradeoff", 4, f"从 {reason.anchor.model} 换到 {reason.peer.model}，顾客要取舍什么？",
                   cost + "还要核实同日同权益的可比报价，不能据此推断实际转单。",
                   ref, w.cite(cost, pointer + "/decision", "有向选购取舍"), anchors=(d.gain, d.tradeoff, match.own.model))
    if edges:
        directions = (f"从我品出发命中 {c.own_to_competitor} 款，从竞品出发命中 {c.competitor_to_own} 款，"
                      f"其中双向 {c.mutual} 款。双向只计一次。")
        pool.offer("direction", 3 if c.distinct_hits > 1 else 8, "换个方向查，双方还会互相进入备选吗？",
                   directions, w.cite(directions, "/coverage", "选购关系方向"), anchors=("双向",))
    else:
        pool.offer("absence", 1, "这次没命中，是因为没入图吗？",
                   coverage + gap + "已覆盖的型号在本版双向均未见关系。", cov, bound)
    if c.distinct_hits < c.own_count:
        advice = "先补未入图的型号，再看相同需求下的选购条件。" if data.uncovered_own else "本版无边不能排除其他使用场景下的竞争。"
        pool.offer("coverage", 5, "其他我品也能排除竞争吗？" if edges else "还需要核查哪些型号？",
                   gap + advice, cov, bound, anchors=("覆盖", "未入图"))
    if data.rankings and data.rankings.coverage:
        rank = data.rankings
        text = f"原榜前 {rank.top_n} 名含并列命中 {rank.coverage.distinct_hits} 款，选购关系命中 {c.distinct_hits} 款。"
        pool.offer("rank", 3, "原榜和选购图的命中数能相加吗？", text + "两者判定依据不同，同款可能重叠，不能相加。",
                   cov, w.cite(text, "/rankings/coverage", "原榜与选购图"))
    if edges and not data.evidence_visible:
        pool.offer("access", 4, "能看出顾客在权衡什么吗？", "当前授权只展示方向，不能据此推断具体购买理由。",
                   cov, w.cite("当前权限不展示选购依据。", "/evidence_visible", "授权范围"))
    pool.offer("threat", 12, "能据此判断哪些我品会丢单吗？",
               "选购图只反映本版备选关系。判断订单转移还需同渠道多期成交和明确比较双方的顾客取舍记录。", cov)
    pool.offer("price_action", 13, "现在就需要跟价吗？",
               "先对照同周同渠道的销量和成交价差，再核实同日同店报价。仅凭选购关系无法确定调价幅度。", cov)
    pool.offer("scope", 14, "换一批我品，结论还适用吗？", coverage + "责任范围变化后要重新反查，不能把结果外推到整个品牌。", cov)
    return title, focus, pool.choose()


def _rankings(w, data, query):
    c = data.coverage
    detail = f"原榜前 {data.top_n} 名及并列覆盖的关联中，{c.own_count} 款我品命中 {c.distinct_hits} 款。"
    ref = w.add("榜单范围", detail, "/coverage", "原榜", "coverage")
    pool = Suggestions(query.displayed_summary or data.summary)
    for i, pair in enumerate(data.comparisons):
        ranks = [f"{label}第 {d.pair.rank} 名" for label, d in (
            ("我品榜", pair.own_to_competitor), ("竞品榜", pair.competitor_to_own)) if d.status == "matched"]
        if ranks:
            body = "，".join(ranks) + "。"
            key = w.add(pair.own.model, body, f"/comparisons/{i}", "已发布原榜")
            pool.offer("direction", 2 if len(ranks) == 2 else 4, f"{pair.own.model} 和竞品分别在哪边入榜？",
                       body + "保留各自原榜名次，不能跨榜比较分数。", key, anchors=(pair.own.model,))
    for i, q in enumerate(data.purchase_questions):
        text = f"围绕“{q.name}”，比较标准是“{q.standard}”，适用条件是“{q.condition}”。"
        pool.offer("task", 1, f"顾客比较「{q.name}」时，具体看什么？", text + q.next_check,
                   w.cite(text, f"/purchase_questions/{i}", "双方购买依据"), anchors=(q.name,))
    w.gaps.append(data.limits)
    pool.offer("threat", 8, "名次靠前就意味着威胁更大吗？",
               "名次只反映本期相关性。判断动态威胁还需要多期成交和实际取舍。", ref)
    gap = f"本次有 {c.incomplete} 款判断不完整。缺榜、截断或落在范围外都不能排除竞争。"
    pool.offer("scope", 5 if c.incomplete else 10, "没进前几名的型号可以排除吗？", gap,
               w.cite(gap, "/coverage", "原榜完整性"))
    pool.offer("ties", 11, "卡在榜单边界的并列款怎么算？", detail + "边界同名次全部保留，两边命中同款只计一次。", ref)
    pool.offer("transfer", 13, "能从榜单直接看出购买条件吗？", "只有名次时无法确定。需核对双方购买问题、原文和适用条件。", ref)
    return data.summary, "回到两款的购买条件，核实哪些要求会改变入选。", pool.choose()


def explain_impact(snapshot: Snapshot, query: ImpactRequest):
    require(snapshot.choices or snapshot.rankings, "缺少竞品关系")
    if query.view == "dynamics":
        return dynamics_report(read_competitor_dynamics(snapshot, query), query)
    return format_impact(impact(snapshot, query), query)


def _own_report(data: OwnCompetitors, query: ImpactRequest) -> OwnCompetitorReport:
    w = Writer()
    title = f"{data.own.model} 与哪些竞品争取同次选购？" if data.own else "我品竞品查询"
    focus = "用选购条件和已发布名次选择要逐款对照的竞品。"
    questions = []
    if data.choices or data.rankings:
        if data.choices:
            for index, row in enumerate(data.choices.rows[:4]):
                direction = "own_to_competitor" if row.own_to_competitor else "competitor_to_own"
                edge = row.own_to_competitor or row.competitor_to_own
                anchor, peer = ((data.own, row.competitor) if row.own_to_competitor else
                                (row.competitor, data.own))
                detail = f"从 {anchor.model} 出发，{peer.model} 是{edge.types[0]}。"
                if edge.rationale and _price_free(edge.rationale.decision.task, edge.rationale.quote):
                    detail += f"对应选购任务为“{edge.rationale.decision.task}”。"
                w.add(row.competitor.model, detail, f"/choices/rows/{index}/{direction}", "选购关系", "conditional")
        if data.rankings:
            for index, row in enumerate(data.rankings.rows[:4]):
                places = []
                if row.own_to_competitor.status == "matched":
                    places.append(f"在我品原榜第 {row.own_to_competitor.pair.rank} 名")
                if row.competitor_to_own.status == "matched":
                    places.append(f"我品在该款原榜第 {row.competitor_to_own.pair.rank} 名")
                w.add(row.competitor.model, "，".join(places) + "。", f"/rankings/rows/{index}", "原榜")
        scope = w.add("当前范围", data.summary, "/summary", "授权清单与发布图", "coverage")
        questions = [
            answer("哪边把对方列为备选？", "从我品出发与从竞品出发分别读取。同款两边都命中时计作双向。", scope),
            answer("名单的先后怎么理解？", "选购关系按类型展示。同类型内没有名次。原榜沿用原名次及其并列。", scope),
            answer("这次未出现的对手还要核实吗？", "本次只覆盖授权机型及已发布关系，检查是否入图、是否有原榜及榜单范围。", scope),
        ]
    if not data.evidence_visible:
        w.gaps.append("当前授权只包含关系和名次，选择条件与原文依据不可见。")
    w.gaps.append("本次未命中只适用于当前清单与所选范围。")
    fields = w.finish(data, title, "选购关系观察期 " + data.scope.period, focus, questions, query)
    return OwnCompetitorReport(**data.model_dump(), **fields)


def format_impact(data: Impact | Report | OwnCompetitors, query: ImpactRequest):
    if isinstance(data, OwnCompetitors):
        return _own_report(data, query)
    w = Writer()
    model = ChoiceReport if isinstance(data, Impact) else RankingReport
    title = (((data.competitor.brand or "") + " " + data.competitor.model).strip()
             if data.competitor else "竞品") + " 会和哪些我品争取顾客？"
    summary, focus, questions = data.summary, "请核对型号和可用范围。", []
    if isinstance(data, Impact) and data.status == "partial" and data.competitor and not data.coverage:
        focus = "可指定本品与这款机型比较。"
    if data.coverage:
        if isinstance(data, Impact):
            summary, focus, questions = _choices(w, data, query)
            if any(edge.peer not in {m.own.sku for m in data.matches} for edge in data.alternatives):
                count = len(data.alternatives)
                names = "、".join(e.rationale.peer.model if e.rationale else e.peer for e in data.alternatives[:3])
                detail = f"从该竞品出发有 {count} 款选购替代，包括 {names}。"
                w.add("选购替代", detail, "/alternatives", "该竞品出发的有向关系", "conditional")
                summary += detail
                if not data.matches:
                    focus = "按共同购买任务比较这些备选机型，单独核对与我品的关系。"
            if query.view == "both" and not data.rankings:
                w.gaps.append("未绑定品牌原榜。")
        else:
            summary, focus, questions = _rankings(w, data, query)
    else:
        w.gaps.append(focus)
    fields = w.finish(data, title, "选购关系观察期 " + data.scope.period, focus, questions, query)
    return model(**{**data.model_dump(), "summary": summary}, **fields)
