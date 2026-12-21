"""Business wording for CI-04. The typed demand retains the unedited graph detail."""

import re
from typing import Literal

from .brief import Writer
from .catalog import ProductScope, Record, Text
from .demand import ConsumerDemand
from .recommendations import Suggestions


class DemandData(Record):
    version: Text
    scope: ProductScope
    summary: Text
    status: Literal["ok", "partial", "unavailable"]
    demand: ConsumerDemand


def _join(phrases):
    return "、".join(dict.fromkeys(p for p in phrases if p))


def _condition(text):
    # Raw identifiers stay in the machine-readable path, not in the manager's prose.
    text = re.sub(r"S\d+@T\d+的?", "", text)
    text = re.sub(r"(?:参数)?P\.[A-Za-z0-9_]+", "登记值", text)
    text = text.replace("登记值登记为", "登记为").replace("登记值=", "登记值为")
    text = re.sub(r"(?<![A-Za-z0-9])(?:AU|CR|[QSTUCM])\d+(?![A-Za-z0-9])", "相关项", text)
    return text.replace("；", "。").strip("。")


def _details(n, show_audience):
    parts = [n.question]
    if n.audiences and show_audience:
        parts.append("相关人群　" + _join(a.name for a in n.audiences))
    if n.scenes:
        parts.append("使用场景　" + _join(x.name for x in n.scenes))
    if n.tasks:
        parts.append("想完成的事　" + _join(x.name for x in n.tasks))
    for c in n.criteria:
        local = _join(v for k, v in c.local_audiences.items() if not any(a.local == k for a in n.audiences))
        if local:
            parts.append("该标准涉及的人群　" + local)
        parts.append("选择标准　" + c.standard)
        points = _join(r.point.name for r in c.responses if r.point)
        parts.append("本款回应　" + (points or "未找到直接关联的卖点"))
        conditions = _join(_condition(r.support) for r in c.responses if r.support)
        if conditions:
            parts.append("适用条件与限制　" + conditions)
    return "\n".join(parts)


def _summary(d):
    if not d.needs:
        if not d.originals:
            return "当前资料没有可展示的目标人群或选购问题。"
        return "当前仅能核对厂家写明的目标人群，尚无本款选购问题。"
    main = _join(n.factor for n in d.needs if n.role == "核心选购因素")
    if any(e.graph == "category-expert-v1" for e in d.editions.values()):
        intro = f"从厂家核心主张看，优先核对{main}。" if main else "未找到直接关联核心主张的选购依据。"
        return intro + f"本款共 {len(d.needs)} 个选购问题，不能据此推定实际购买动机。"
    intro = f"核心选购问题围绕{main}展开。" if main else "资料未标明核心选购因素。"
    return intro + f"本款共有 {len(d.needs)} 个选购问题。"


def describe_demand(d, query):
    w = Writer()
    summary = _summary(d)
    pool = Suggestions(query.displayed_summary or summary)
    for i, original in enumerate(d.originals):
        w.add("厂家目标人群", str(original.value), f"/demand/originals/{i}/value", "厂家原文")
    shared = bool(d.needs) and all(n.audiences == d.needs[0].audiences for n in d.needs)
    if shared and d.needs[0].audiences:
        people = d.needs[0].audiences
        labels = _join(t.name for a in people for t in a.tags)
        w.add("选购问题涉及的人群特征", labels, "/demand/needs/0/audiences", "同题目标客群", "conditional")
    for i, n in enumerate(d.needs):
        title = f"{n.role} · {n.factor}"
        ref = w.add(title, _details(n, not shared), f"/demand/needs/{i}", "同一选购问题的直接关系", "conditional")
        priority = 0 if n.role == "核心选购因素" else 4 if n.role == "重点比较因素" else 8
        anchors = (n.factor,)
        if n.tasks and n.criteria:
            tasks = _join(x.name for x in n.tasks)
            pool.offer("context", priority, f"要{tasks}，选购时需要看什么？",
                       f"需要核对{_join(c.standard for c in n.criteria)}。",
                       ref, anchors=anchors)
        for c in n.criteria:
            names = _join(r.point.name for r in c.responses if r.point)
            limits = _join(_condition(r.support) for r in c.responses if r.support)
            if names:
                # Let a secondary concern surface alongside the headline need.
                rank = 0 if n.role == "重点比较因素" else priority + 3
                pool.offer("response", rank, f"消费者关注「{n.factor}」时，本款靠什么回应？",
                           f"选购时要看{c.standard}。相关卖点包括{names}。", ref, anchors=anchors)
            if limits:
                rank = -1 if "登记" in limits and ("不一致" in limits or "差异" in limits) else priority + 2
                pool.offer("limits", rank, f"判断「{n.factor}」是否满足需求，还要核实什么？",
                           limits + "。", ref, anchors=anchors)
    w.gaps.extend(d.gaps)
    if w.findings:
        ref = w.cite(summary, "/summary", "研究范围")
        pool.offer("scope", 20, "这里的目标人群能代表实际购买者吗？",
                   "这里只能说明产品面向谁。判断实际买家构成还需要可核验的购买者资料。", ref)
        pool.offer("feedback", 21, "能判断顾客使用后是否满意吗？",
                   "现有画像描述选购需求和产品回应，实际体验还需用户评价或实测来验证。", ref)
        pool.offer("decision", 22, "从这些资料能看出顾客最终为什么下单吗？",
                   "厂家描述不能证明真实下单动因，需要另查消费者自述或选择记录。", ref)
    data = DemandData(version=d.version, scope=d.scope, demand=d, status=d.status, summary=summary)
    title = f"{d.product.brand or ''} {d.product.model} · 单款消费者需求画像".strip()
    context = "基于厂家资料和本款选购问题整理。人群特征可重叠，实际购买原因与使用体验仍需独立验证。"
    meta = w.finish(data, title, context, d.gaps[0] if d.gaps else summary, pool.choose(),
                    query.model_copy(update={"sku": d.product.sku, "category_code": d.scope.category_code}))
    return {**data.model_dump(), **meta}
