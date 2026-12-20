"""PI-02 reports point to the measurements and buying questions behind each decision."""

import json

from .benchmark_report import STATUS, coverage_note
from .brief import Finding, Writer, answer
from .conditions import Dimension
from .iteration_plan import LABELS, METRICS, IterationData, IterationReport


def _observation(check):
    if not check or check.status == "unknown":
        return "原文冲突，待核" if check and check.reason == "conflicting" else "缺少同条件原文，待核"
    if not isinstance(check.condition, Dimension):
        return "明确可取出" if check.status == "pass" else "明确不可取出"
    c = check.condition
    outcome = f"超出 {check.excess:f} {c.unit}" if check.excess > 0 else "满足上限"
    return f"标称 {c.maximum + check.excess:f} {c.unit}，{outcome}"


def _obstacle(plan, i):
    row = plan.obstacles[i]
    c = row.target.condition
    label = METRICS[c.metric]
    if isinstance(c, Dimension):
        label += f" ≤ {c.maximum:f} {c.unit}"
    detail = f"本款{_observation(row.target)}。指定对标款{_observation(row.competitor)}。"
    if plan.reference_state == "grouped":
        cap = plan.capabilities[i]
        detail += coverage_note(cap)[1]
        if cap.benchmark:
            detail += "本款按已知多数判为" + STATUS[cap.status] + "。"
        else:
            detail += "同档强弱暂不可判。"
        if row.verdict == "both_blocked":
            detail += "两款都未通过，对标款不能作为达标样板。"
        elif row.verdict == "alternative":
            detail += "可对照这款的实现，仍需实物验证。"
    return label, detail


def _scope(plan):
    if plan.reference_state == "no_band_table":
        return f"{plan.channel}。本版未绑定价格带表，无法建立同档对照。请先补本渠道的价格带分界。"
    market = plan.market
    detail = f"{plan.channel} {plan.benchmark_week}，{market.market or '基础市场待核'}。"
    if plan.reference_state == "unassigned":
        if not market.market:
            return detail + "本款市场未确认，先核实归属。"
        return detail + f"同市场未分档 {plan.same_market_without_band} 款，含本款，先核分档周成交。"
    detail += f"{market.band}元。同档参考 {plan.benchmark_cohort} 款，排除本款，同市场未分档 {plan.same_market_without_band} 款。"
    return detail + ("指定对标款在组内。" if plan.in_group else "指定对标款未入组，仅按点名任务参照。")


def _summary(plan):
    if plan.reference_state != "grouped":
        reason = "本版未绑定价格带表" if not plan.band_basis else "本款未分档"
        return reason + "，无法核对同档表现，暂不能排改款优先级。" + (
            "以下仅核指定条件。" if plan.obstacles else "可先补充明确的机身上限或取物条件。")
    if plan.actions["improve"]:
        item = next(t for t in plan.order if t.action == "improve")
        first = plan.actions["improve"][item.index]
        return "先处理" + _obstacle(plan, first.condition_index)[0] + "的入选障碍。" + first.proposal
    if plan.requirement == "unknown":
        return "先补同条件原文或实测。缺证不能判为功能短板，暂不以此改结构。"
    return "本款在所核条件内符合要求，暂不据此改结构。仍需验证实际安装和核心任务。"


def _literals(value, path=""):
    # JSON.parse loses the spelling of source numbers such as 1.0.
    if isinstance(value, float) or isinstance(value, int) and abs(value) > 2**53 - 1:
        yield path, json.dumps(value)
    elif isinstance(value, (dict, list)):
        for key, item in (value.items() if isinstance(value, dict) else enumerate(value)):
            yield from _literals(item, path + "/" + str(key).replace("~", "~0").replace("/", "~1"))


def _detail(item):
    context = "、".join((*item.audiences[:1], *item.scenes[:1]))
    terms = "、".join((*item.standards[:1], *item.prerequisites[:1]))
    return (item.proposal + ("适用对象或场景为" + context + "。" if context else "") + item.user_goal +
            (" 按「" + terms + "」核实。" if terms else "") + item.acceptance + item.constraint)


def _add(w, label, detail, paths, confidence="conditional"):
    refs = tuple(w.cite(detail, "/iteration_plan/" + path, "同版机型、选购标准及条件核查") for path in paths)
    w.findings.append(Finding(label=label, detail=detail, confidence=confidence, evidence_refs=refs))
    return refs


def describe_iteration(plan, query):
    w = Writer()
    models = (plan.comparison.own.definition.product.model, plan.comparison.competitor.definition.product.model)
    scope = _add(w, "对照范围", _scope(plan), ["market", "reference_state", "comparison/comparison/left/identity",
                 "comparison/comparison/right/identity", "source_analyses"] +
                 (["reference_scope"] if plan.reference_scope else []), "coverage")
    conditions = []
    for i, row in enumerate(plan.obstacles):
        paths = [f"obstacles/{i}/target", f"obstacles/{i}/competitor" if row.competitor else f"obstacles/{i}/competitor_source"]
        if plan.capabilities:
            paths.append(f"capabilities/{i}")
        paths.append("source_analyses")
        conditions.extend(_add(w, *_obstacle(plan, i), paths))
    action_refs = {}
    for trial in plan.order:
        kind, i = trial.action, trial.index
        if kind == "verify":
            continue
        item = plan.actions[kind][i]
        paths = [f"actions/{kind}/{i}"]
        if item.condition_index is not None:
            paths.append(f"obstacles/{item.condition_index}")
        if item.comparison_row is not None:
            paths.append(f"comparison/comparison/rows/{item.comparison_row}")
        for key in ("own", "competitor"):
            needs = getattr(plan.comparison, key).demand.needs
            paths.extend(f"comparison/{key}/demand/needs/{n}" for n, need in enumerate(needs)
                         if need.node in item.question_nodes)
        refs = _add(w, f"{trial.urgency} · {LABELS[kind]} · {item.subject}", _detail(item), paths)
        action_refs.setdefault(kind, (refs, item))
    audit = [x for x in plan.alignments if x.status != "trial"]
    if not plan.band_basis or plan.reference_state == "unassigned":
        decision = "同档依据不足，保留、改进、新增和精简均暂停排序。不能从厂家资料缺口推断功能缺失。"
    else:
        decision = "、".join(f"{label} {len(plan.actions[key])} 项" for key, label in LABELS.items()) + "。"
        if audit:
            decision += f"另有 {len(audit)} 组共同关注点须核原文、任务和条件，排除同功能异名。"
        if not plan.alignments:
            decision += "没有可直接对齐的共同关注点，不能据此判定差距。"
        decision += "保留用户任务，结构冲突时另验实现。未核使用频率、成本和独立作用前不删功能。"
    decisions = _add(w, "四类取舍", decision, ["actions", "alignments", "order"], "coverage")
    w.gaps.extend(plan.gaps)
    w.gaps.append("机身尺寸不等于柜位净尺寸。安装预留、散热与开门空间须另核。")
    if plan.obstacles and not query.conditions:
        w.gaps.append("未指定上限，默认只核开门 90° 完整取出抽屉。")
    if plan.actions["retain"]:
        retain, current = action_refs["retain"]
        keep = current.proposal + current.acceptance
        if len(keep) > 1050:
            keep = "保留同题已核实的核心任务和适用条件，逐项对照保留清单。" + current.acceptance
    else:
        retain, keep = decisions, "暂无可核的保留清单。先核现款核心选购标准、厂家原文和适用条件。"
    detail = "换条件须重查两款。取消该要求或标称值不超过新上限时，撤下原障碍。"
    if plan.obstacles:
        detail = "".join(name + "，" + body for name, body in
                         (_obstacle(plan, i) for i in range(len(plan.obstacles)))) + detail
    else:
        detail = _scope(plan) + detail
    questions = (
        answer("换掉这个安装条件还要改吗？", detail, *(conditions or scope)),
        answer("哪些核心任务不能牺牲？", keep, *retain),
        answer("何时试新增或精简？", decision + "同任务比较有效尝试、成功次数、步骤及异常恢复。零次尝试不能算成功率。",
               *decisions, *(ref for k in ("add", "simplify") if k in action_refs for ref in action_refs[k][0])),
    )
    data = IterationData(scope=plan.scope, version=plan.version, summary=_summary(plan), iteration_plan=plan,
                         number_literals=dict(_literals(plan.model_dump(mode="json"))))
    context = "现款与对标款同版核验。标称条件仅作样机验证依据，不能保证实装。"
    focus = ("建议先核同档分界和两款安装图，再确认目标家庭的硬条件。" if plan.reference_state != "grouped"
             else "建议冻结样机前用同一测量方法复验已核障碍及原有核心任务。")
    meta = w.finish(data, f"{models[0]} 对照 {models[1]} · 现款迭代", context, focus, questions, query)
    return IterationReport(**data.model_dump(), **meta)
