"""PI-02 candidate actions grounded in the current model and an explicit reference."""

from typing import Literal

from .benchmark import Capability, ProductBenchmark
from .brief import Options, Presentation, Writer, answer
from .catalog import ProductScope, Record, Text, require
from .competitive_comparison import CompetitiveComparison
from .conditions import Dimension
from .demand import ConsumerDemand, Need

Action = Literal["retain", "improve", "add", "simplify"]
LABELS = {"retain": "保留", "improve": "改进", "add": "新增验证", "simplify": "精简验证"}
METRICS = {"body_width": "机身宽度", "body_depth": "机身深度", "drawer_removal_90": "90° 开门取出整个抽屉"}


class Candidate(Record):
    action: Action
    priority: Literal["P1", "P2", "P3"]
    subject: Text
    proposal: Text
    user_goal: Text
    acceptance: Text
    constraint: Text
    evidence_ids: tuple[Text, ...]
    question_nodes: tuple[Text, ...] = ()
    confidence: Literal["conditional"] = "conditional"


class IterationPlan(Record):
    question_id: Literal["PI-02"] = "PI-02"
    method_version: Literal["1.0"] = "1.0"
    scope: ProductScope
    version: Text
    source_methods: dict[Text, Text]
    channel: Text
    benchmark_week: Text
    benchmark_cohort: int
    benchmark_edition: Text
    capabilities: tuple[Capability, ...]
    comparison: CompetitiveComparison
    actions: dict[Action, tuple[Candidate, ...]]
    gaps: tuple[Text, ...]
    status: Literal["partial", "unavailable"]


def _points(need: Need, axes=()):
    return {r.point.node: r for c in need.criteria for r in c.responses
            if r.point and r.quotes and (not axes or any(code in axes for code in r.common_codes))}


def _evidence(responses):
    return tuple(dict.fromkeys(q.evidence_id for r in responses for q in r.quotes))


def _current_candidates(demand: ConsumerDemand):
    for need in demand.needs:
        points = _points(need)
        if need.role == "核心选购因素" and points:
            names = "、".join(dict.fromkeys(r.point.name for r in points.values()))
            yield Candidate(action="retain", priority="P1", subject=need.factor,
                            proposal=f"保留「{names}」对该核心选购问题的直接回应和适用条件。",
                            user_goal=need.question,
                            acceptance="同型号条件下逐条演示现款和样机的选择标准，样机须继续满足已核实的条件。",
                            constraint="厂家资料先作产品基线。升级不得削弱已验证功能，现款体验需补同条件对照。",
                            evidence_ids=_evidence(points.values()), question_nodes=(need.node,))
        if need.role == "辅助考虑因素":
            for criterion in need.criteria:
                direct = {r.point.node: r for r in criterion.responses if r.point and r.quotes}
                if len(direct) < 2:
                    continue
                names = "、".join(dict.fromkeys(r.point.name for r in direct.values()))
                yield Candidate(action="simplify", priority="P3", subject=criterion.name,
                                proposal=f"「{names}」同属该辅助标准，可先验证能否合并设计或减少操作步骤。",
                                user_goal=criterion.standard,
                                acceptance="逐一确认原回应的独立作用，样机测试该任务的成功率、步骤及异常场景。",
                                constraint="独立收益、使用频率、成本和可维护性待核，验证通过前保留原能力。",
                                evidence_ids=_evidence(direct.values()), question_nodes=(need.node,))


def _installation(capabilities):
    for capability in capabilities:
        check = capability.target
        if check.status != "fail":
            continue
        condition = check.condition
        name = METRICS[condition.metric]
        target = f"{name}不超 {condition.maximum} {condition.unit}" if isinstance(condition, Dimension) else name
        yield Candidate(action="improve", priority="P1", subject=name,
                        proposal=f"若目标使用场景要求「{target}」，将现款未达到的条件列为样机补强候选。",
                        user_goal="满足目标柜体安装或开门取物的明确约束。",
                        acceptance=f"在相同安装预留和开门条件下实测样机。验收条件为「{target}」。",
                        constraint="先核柜体实测、门体铰链、装载空间及制造公差。结论限于给定条件。",
                        evidence_ids=tuple(dict.fromkeys(e for o in check.observations for e in o.evidence_ids)))


def _new_candidates(pair: CompetitiveComparison):
    left = {n.number: n for n in pair.own.demand.needs}
    right = {n.number: n for n in pair.competitor.demand.needs}
    for row in pair.comparison.rows:
        if row.basis != "shared_axis" or row.left not in left or row.right not in right:
            continue
        own, other = left[row.left], right[row.right]
        current = _points(own, row.axes)
        current_names = {r.point.name for r in current.values()}
        alternative = [r for r in _points(other, row.axes).values() if r.point.name not in current_names]
        if not alternative:
            continue
        names = "、".join(dict.fromkeys(r.point.name for r in alternative))
        yield Candidate(action="add", priority="P2", subject=own.factor,
                        proposal=f"核对竞品方案「{names}」，评估本款是否值得试验新增或替换的实现方式。",
                        user_goal=own.question,
                        acceptance="核实现款是否已具备同等能力，再用同一选择标准做样机和对照款任务测试。",
                        constraint="配对仅支持共同关注点。本款证据缺失时功能状态未知，立项前核实成本和量产条件。",
                        evidence_ids=_evidence((*current.values(), *alternative)), question_nodes=(own.node, other.node))


def build_iteration_plan(benchmark: ProductBenchmark, pair: CompetitiveComparison) -> IterationPlan:
    own, demand = pair.own.definition, pair.own.demand
    competitor = pair.competitor
    scope_fields = set(ProductScope.model_fields)
    scope_data = pair.scope.model_dump(include=scope_fields)
    require(benchmark.version == pair.version == pair.comparison.version
            and all(p.version == pair.version and p.scope.model_dump(include=scope_fields) == scope_data
                    for p in (benchmark, own, demand, competitor.definition, competitor.demand, pair.comparison))
            and benchmark.definition.product.node == own.product.node == demand.product.node
            == pair.comparison.left.identity.node
            and competitor.definition.product.node == competitor.demand.product.node
            == pair.comparison.right.identity.node
            and (not pair.channels or benchmark.channel in pair.channels)
            and (pair.weekly_edition is None or pair.weekly_edition.version == benchmark.weekly_version),
            "同档能力、消费者需求和双品对照的版本或机型不一致")
    records = (*_current_candidates(demand), *_installation(benchmark.capabilities), *_new_candidates(pair))
    actions = {kind: tuple(record for record in records if record.action == kind) for kind in LABELS}
    gaps = ["消费者使用频率、实际体验、量产成本与可制造性待验证。"]
    if not actions["improve"]:
        gaps.append("给定条件下未确认可量化的现款差距，需要补齐同条件实测。")
    if not actions["add"]:
        gaps.append("当前未形成可追溯的新增候选。")
    if not actions["simplify"]:
        gaps.append("当前未形成可追溯的精简候选。")
    scope = ProductScope(**scope_data)
    return IterationPlan(scope=scope, version=pair.version, channel=benchmark.channel,
                         benchmark_week=benchmark.price_period, benchmark_cohort=len(benchmark.peers),
                         benchmark_edition=benchmark.market_edition.version, capabilities=benchmark.capabilities,
                         comparison=pair, source_methods={benchmark.question_id: benchmark.method_version,
                                                          demand.question_id: demand.method_version,
                                                          pair.question_id: pair.method_version},
                         actions=actions, gaps=gaps, status="partial" if records else "unavailable")


class IterationData(Record):
    scope: ProductScope
    version: Text
    summary: Text
    iteration_plan: IterationPlan

    @property
    def weekly_edition(self):
        return self.iteration_plan.comparison.weekly_edition


class IterationReport(IterationData, Presentation):
    pass


def iteration_report(plan: IterationPlan, query: Options) -> IterationReport:
    w = Writer()
    model = plan.comparison.own.definition.product.model
    summary = "本次形成" + "、".join(f"{label} {len(plan.actions[kind])} 项" for kind, label in LABELS.items()) + "。"
    for kind, items in plan.actions.items():
        for i, item in enumerate(items):
            detail = f"{item.proposal} 目标是{item.user_goal} 验收要求为{item.acceptance} {item.constraint}"
            w.add(f"{item.priority} {LABELS[kind]} · {item.subject}", detail,
                  f"/iteration_plan/actions/{kind}/{i}", "现款、同档或双品条件证据", "conditional")
    scope = w.add("对照范围", f"{plan.channel} {plan.benchmark_week} 的同档参考 {plan.benchmark_cohort} 款。",
                  "/iteration_plan/benchmark_cohort", "PR-06 同档参考组", "coverage")
    w.gaps.extend(plan.gaps)
    questions = (
        answer("优先保留什么？", "先复验清单里的现款核心回应及适用条件，再比较样机表现。", scope),
        answer("为什么某些方向要先做验证？", "核实现款和竞品在相同条件下的实测差距，再比较样机与现款的任务结果。", scope),
        answer("什么时候可以精简功能？", "核实独立收益和用量，验证合并后的任务、体验、成本与制造可行性。", scope),
    )
    data = IterationData(scope=plan.scope, version=plan.version, iteration_plan=plan, summary=summary)
    canonical = query.model_copy(update={"own": plan.comparison.own.definition.product.sku,
                                         "competitor": plan.comparison.competitor.definition.product.sku})
    meta = w.finish(data, f"{model} · 产品迭代方案", "本轮为可核验的候选方案，按条件评估并复测。",
                    "先核 P1 适用性及样机测试资源。", questions, canonical)
    return IterationReport(**data.model_dump(), **meta)
