"""PI-02 candidate actions grounded in the current model and an explicit reference."""

from typing import Literal

from pydantic import Field

from .benchmark import Capability, NoBandTable, ProductBenchmark, ReferenceScope, _capability
from .brief import Presentation
from .catalog import Digest, ProductScope, Record, Text, known, require
from .competitive_comparison import CompetitiveComparison, competitive_report
from .conditions import Check, Dimension
from .demand import ConsumerDemand, Need
from .demand_report import describe_demand
from .market import MarketMember
from .profile import ProfileRequest, get_sku_profile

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
    prerequisites: tuple[Text, ...] = ()
    audiences: tuple[Text, ...] = ()
    scenes: tuple[Text, ...] = ()
    standards: tuple[Text, ...] = ()
    condition_index: int | None = None
    comparison_row: int | None = None


class Obstacle(Record):
    target: Check
    competitor: Check | None
    competitor_source: Literal["peer", "direct", "unknown"]
    question_nodes: tuple[Text, ...]
    evidence_ids: tuple[Text, ...]
    verdict: Literal["pass", "verify", "blocked", "both_blocked", "alternative"]


class Alignment(Record):
    comparison_row: int
    axes: tuple[Text, ...]
    question_nodes: tuple[Text, Text]
    evidence_ids: tuple[Text, ...]
    status: Literal["verify_equivalence", "verify_evidence", "trial"]
    conditions: tuple[int, ...] = ()


class Trial(Record):
    action: Action | Literal["verify"]
    index: int
    core: bool
    affected_questions: int
    cited: int
    urgency: Literal["冻结前", "试制前", "精简前"]


class IterationPlan(Record):
    question_id: Literal["PI-02"] = "PI-02"
    method_version: Literal["1.0", "1.1"] = "1.0"
    scope: ProductScope
    version: Text
    source_methods: dict[Text, Text]
    source_analyses: dict[Text, Digest] = Field(default_factory=dict)
    channel: Text
    benchmark_week: Text | None
    benchmark_cohort: int | None
    benchmark_edition: Text
    capabilities: tuple[Capability, ...]
    comparison: CompetitiveComparison
    actions: dict[Action, tuple[Candidate, ...]]
    gaps: tuple[Text, ...]
    status: Literal["partial", "unavailable"]
    market: MarketMember | None = None
    band_basis: Text | None = None
    same_market_without_band: int | None = None
    reference_scope: ReferenceScope | None = None
    reference_state: Literal["no_band_table", "unassigned", "grouped"] | None = None
    in_group: bool | None = None
    obstacles: tuple[Obstacle, ...] = ()
    alignments: tuple[Alignment, ...] = ()
    order: tuple[Trial, ...] = ()
    requirement: Literal["fail", "pass", "unknown"] | None = None


def _points(need: Need, axes=()):
    return {r.point.node: r for c in need.criteria for r in c.responses
            if _cited(r) and (not axes or any(code in axes for code in r.common_codes))}


def _cited(response):
    return response.point and response.quotes and all(
        known(q.evidence_id) and known(q.excerpt) for q in response.quotes)


def _evidence(responses):
    return tuple(dict.fromkeys(q.evidence_id for r in responses for q in r.quotes))


def _context(need, responses):
    return dict(audiences=tuple(dict.fromkeys(a.name for a in need.audiences)),
                scenes=tuple(dict.fromkeys(s.name for s in need.scenes)),
                standards=tuple(dict.fromkeys(c.standard for c in need.criteria
                                               if any(r in responses for r in c.responses))),
                prerequisites=tuple(dict.fromkeys(x for r in responses for x in r.prerequisites)))


def _current_candidates(demand: ConsumerDemand):
    for need in demand.needs:
        points = _points(need)
        if need.role == "核心选购因素" and points:
            names = "、".join(dict.fromkeys(r.point.name for r in points.values()))
            yield Candidate(action="retain", priority="P1", subject=need.factor,
                            proposal=f"保住核心使用任务，复核「{names}」的适用条件，允许更换实现方式。",
                            user_goal=need.question,
                            acceptance="同型号条件下逐条演示现款和样机的选择标准，样机须继续满足已核实的条件。",
                            constraint="厂家资料先作产品基线。升级不得削弱已验证功能，现款体验需补同条件对照。",
                            evidence_ids=_evidence(points.values()), question_nodes=(need.node,),
                            **_context(need, tuple(points.values())))
        if need.role == "辅助考虑因素":
            for criterion in need.criteria:
                direct = {r.point.node: r for r in criterion.responses if _cited(r)}
                if len(direct) < 2:
                    continue
                names = "、".join(dict.fromkeys(r.point.name for r in direct.values()))
                yield Candidate(action="simplify", priority="P3", subject=criterion.name,
                                proposal=f"「{names}」同属该辅助标准，可先验证能否合并设计或减少操作步骤。",
                                user_goal=criterion.standard,
                                acceptance="同任务比较成功次数除以有效尝试次数、步骤和异常恢复。零次不计算成功率。",
                                constraint="独立收益、使用频率、成本和可维护性待核，验证通过前保留原能力。",
                                evidence_ids=_evidence(direct.values()), question_nodes=(need.node,),
                                **_context(need, tuple(direct.values())))


def _matches(side, check, axes=()):
    """Match measurement to the actual T8 path, never to another use of the same quote."""
    for placement in side.questions:
        for path in placement.question.paths:
            if not path.point or axes and not set(path.common).intersection(axes):
                continue
            if any(o.excerpt and path.quote == o.excerpt and set(o.evidence_ids) == set(path.evidence_ids)
                   for o in check.observations):
                yield placement.question.node, path.point


def classify_obstacle(pair, target, peer, source, *, grouped):
    if peer is not None:
        require(target.condition == peer.condition, "对手条件不一致")
    verdict = {"pass": "pass", "unknown": "verify", "fail": "blocked"}[target.status]
    if grouped and target.status == "fail" and peer is not None:
        verdict = {"pass": "alternative", "fail": "both_blocked", "unknown": "blocked"}[peer.status]
    nodes = sorted({node for node, _ in _matches(pair.comparison.left, target)})
    return Obstacle(target=target, competitor=peer, competitor_source=source, verdict=verdict,
                    question_nodes=nodes, evidence_ids=tuple(dict.fromkeys(
                        e for o in target.observations for e in o.evidence_ids)))


def _installation(obstacles, pair):
    for i, item in enumerate(obstacles):
        check = item.target
        if check.status != "fail":
            continue
        condition = check.condition
        name = METRICS[condition.metric]
        target = f"{name}不超 {condition.maximum:f} {condition.unit}" if isinstance(condition, Dimension) else name
        change = "调整门铰链及抽屉行程" if not isinstance(condition, Dimension) else f"缩减{name}，复核可用容积"
        matches = set(_matches(pair.comparison.left, check))
        context = {}
        for need in pair.own.demand.needs:
            direct = tuple(r for r in _points(need).values() if (need.node, r.point.code) in matches)
            if direct:
                context = _context(need, direct)
                break
        yield Candidate(action="improve", priority="P1", subject=name, condition_index=i,
                        proposal=f"对受该条件限制的家庭，先验证能否{change}。",
                        user_goal=f"使受限家庭能满足「{target}」这项要求。",
                        acceptance=f"同部位、同预留和装载下对照现款、对标款和样机，样机须满足「{target}」。",
                        constraint="复测散热留缝、开门取物和核心任务。若上限放宽至标称值或取消该要求，撤下此项。"
                        if isinstance(condition, Dimension) else "核实导轨安全、装载空间和核心任务。取消取物要求则撤下。",
                        evidence_ids=item.evidence_ids, question_nodes=item.question_nodes, **context)


def _alignment(pair, obstacles):
    left = {n.number: n for n in pair.own.demand.needs}
    right = {n.number: n for n in pair.competitor.demand.needs}
    for i, row in enumerate(pair.comparison.rows):
        if row.basis != "shared_axis":
            continue
        require(row.left in left and row.right in right and row.axes, "双品共同问题未能回查原题")
        own, other = left[row.left], right[row.right]
        current, alternatives = _points(own, row.axes), _points(other, row.axes)
        both = (*current.values(), *alternatives.values())
        evidence = _evidence(both)
        # An axis is a shortlist only. Require both an actual contrast on the
        # same test and a cited response on that exact question on each side.
        trials = []
        for j, obs in enumerate(obstacles):
            if obs.verdict != "alternative":
                continue
            for axis in row.axes:
                a = set(_matches(pair.comparison.left, obs.target, (axis,)))
                b = set(_matches(pair.comparison.right, obs.competitor, (axis,)))
                if (any((own.node, r.point.code) in a and axis in r.common_codes for r in current.values())
                        and any((other.node, r.point.code) in b and axis in r.common_codes for r in alternatives.values())):
                    trials.append(j)
                    break
        shared = set(row.axes).intersection(*(set(code for r in group.values() for code in r.common_codes)
                                              for group in (current, alternatives)))
        status = "trial" if trials else "verify_equivalence" if shared else "verify_evidence"
        yield Alignment(comparison_row=i, axes=row.axes, question_nodes=(own.node, other.node),
                        evidence_ids=evidence, status=status, conditions=trials)


def _new_candidates(alignments, pair, obstacles):
    needs = {n.node: n for n in pair.own.demand.needs}
    for row in alignments:
        need = needs[row.question_nodes[0]]
        for i in row.conditions:
            metric = METRICS[obstacles[i].target.condition.metric]
            yield Candidate(action="add", priority="P2", subject=need.factor, condition_index=i,
                            comparison_row=row.comparison_row, evidence_ids=row.evidence_ids,
                            question_nodes=row.question_nodes, user_goal=need.question,
                            proposal=f"同题对标款通过「{metric}」，试验能否新增或替换该任务的实现方式。",
                            acceptance="按原标准对照样机和两款实物，核实达标且原任务不退步。",
                            constraint="先排除同功能异名。若对手同样未通过或本款已有等效方案，取消新增试验。",
                            **_context(need, tuple(_points(need, row.axes).values())))


def prioritize_trials(actions, obstacles, demand):
    core = {n.node for n in demand.needs if n.role == "核心选购因素"}
    groups = {"improve": 0, "retain": 1, "verify": 2, "add": 3, "simplify": 4}
    trials = []
    for kind, rows in {**actions, "verify": obstacles}.items():
        for i, item in enumerate(rows):
            if kind == "verify" and item.target.status != "unknown":
                continue
            nodes = set(item.question_nodes)
            trials.append(Trial(action=kind, index=i, core=bool(nodes & core), affected_questions=len(nodes),
                                cited=len(set(item.evidence_ids)), urgency="冻结前" if groups[kind] <= 2 else
                                "试制前" if kind == "add" else "精简前"))
    return tuple(sorted(trials, key=lambda t: (groups[t.action], -int(t.core), -t.affected_questions,
                                                -t.cited, t.index)))


def _validate_responses(product, side):
    questions = {p.question.node: p.question for p in side.questions}
    originals = {m.evidence_id for m in (*product.definition.positioning, *product.definition.originals)}
    for need in product.demand.needs:
        q = questions.get(need.node)
        require(q and (q.number, q.text, q.role) == (need.number, need.question, need.role), "选购问题或角色不一致")
        for criterion in need.criteria:
            for r in criterion.responses:
                if not _cited(r):
                    continue
                point = product.definition.points.get(r.point.code)
                require(point and (point.node, point.name) == (r.point.node, r.point.name)
                        and all(x in point.quotes and x.evidence_id in originals for x in r.quotes)
                        and any(path.criterion == criterion.code and path.position == criterion.position
                                and path.standard == criterion.standard and path.point == point.code
                                and set(path.common) == set(r.common_codes) for path in q.paths),
                        "选购依据或厂家引文与同款原题不符")


def _validate_sources(benchmark, pair):
    t8 = pair.comparison
    scope = ProductScope.model_validate(pair.scope.model_dump(include=set(ProductScope.model_fields)))
    require(t8.other_role == "competitor" and t8.left.identity.sku != t8.right.identity.sku
            and benchmark.channel in pair.channels and len(pair.channels) == 1
            and benchmark.version == pair.version == t8.version
            and benchmark.market_edition == t8.editions["battlefield"]
            and all(p.scope.model_dump(include=set(ProductScope.model_fields)) == scope.model_dump()
                    and p.version == pair.version for p in (benchmark, t8, pair.own.demand, pair.competitor.demand,
                                                           pair.own.definition, pair.competitor.definition)),
            "同档能力、消费者需求和双品对照的版本或机型不一致")
    for product, side in ((pair.own, t8.left), (pair.competitor, t8.right)):
        require(product.definition.product == product.demand.product == side.identity
                and all(t8.editions.get(k) == v for obj in (product.definition, product.demand)
                        for k, v in obj.editions.items()), "双品身份或期次不一致")
        _validate_responses(product, side)
    m = benchmark.market
    p = t8.left.identity
    require((p.sku, p.model, p.node, p.brand) == (m.sku, m.model, m.node, m.brand)
            and (not benchmark.definition or benchmark.definition.model_dump() == pair.own.definition.model_dump()),
            "本款资料与同档依据不符")
    if isinstance(benchmark, ProductBenchmark):
        require(pair.weekly_edition and pair.weekly_edition.version == benchmark.weekly_version
                and benchmark.price_period in pair.weekly_edition.weeks, "同档业务周或周表版本不一致")
        peers = [p.sku for p in benchmark.peers]
        require(len(set(peers)) == len(peers) and m.sku not in peers and (m.band or not peers),
                "同档参考款重复或含自身")
        for c in benchmark.capabilities:
            require([v.sku for v in c.peer_checks] == peers and all(
                v.check.condition == c.target.condition for v in c.peer_checks)
                and c == _capability(c.target, c.peer_checks, m.band), "同档条件、票数或多数不一致")
    return scope


def build_iteration_plan(benchmark: ProductBenchmark | NoBandTable, pair: CompetitiveComparison, *,
                         reference: ReferenceScope | None = None, direct: tuple[Check, ...] = ()) -> IterationPlan:
    scope = _validate_sources(benchmark, pair)
    released = isinstance(benchmark, ProductBenchmark)
    peer = pair.competitor.definition.product
    state = "no_band_table" if not released else "grouped" if benchmark.market.band else "unassigned"
    capabilities = benchmark.capabilities if released else ()
    checks = tuple(c.target for c in capabilities) if released else benchmark.checks
    require(not direct or len(direct) == len(checks), "指定对手核对条件不完整")
    in_group = any(x.sku == peer.sku for x in benchmark.peers) if state == "grouped" else None
    obstacles = []
    for i, check in enumerate(checks):
        other = next((r.check for r in capabilities[i].peer_checks if r.sku == peer.sku), None) if released else None
        source = "peer" if other else "direct" if direct else "unknown"
        if direct:
            require(not other or direct[i] == other, "点名对手和同档原文不一致")
            other = direct[i]
        obstacles.append(classify_obstacle(pair, check, other, source, grouped=state == "grouped"))
    demand = pair.own.demand
    grouped = state == "grouped"
    alignments = tuple(_alignment(pair, obstacles)) if grouped else ()
    records = (*_current_candidates(demand), *_installation(obstacles, pair),
               *_new_candidates(alignments, pair, obstacles)) if grouped else ()
    actions = {kind: tuple(record for record in records if record.action == kind) for kind in LABELS}
    gaps = ["使用频率、实际体验、成本与制造可行性待核。缺在投原稿，不能诊断宣传不足。"]
    if not grouped:
        gaps.append("本版未绑定价格带表。" if not released else "本款未取得已核实的同档归属。")
    if grouped and not actions["add"]:
        gaps.append("没有足够同条件差异支持新增试验。不能以资料缺口推断缺功能。")
    if grouped and not actions["simplify"]:
        gaps.append("暂无同一辅助标准下可核的精简试验，保留原能力。")
    outcomes = {c.status for c in checks}
    return IterationPlan(method_version="1.1", scope=scope, version=pair.version, channel=benchmark.channel,
                         market=benchmark.market, reference_scope=reference, reference_state=state, in_group=in_group,
                         band_basis=benchmark.band_basis if released else None,
                         same_market_without_band=benchmark.same_market_without_band if released else None,
                         benchmark_week=benchmark.price_period if released else None,
                         benchmark_cohort=len(benchmark.peers) if grouped else None,
                         benchmark_edition=benchmark.market_edition.version, capabilities=capabilities,
                         comparison=pair, source_methods={benchmark.question_id: benchmark.method_version,
                                                         demand.question_id: demand.method_version,
                                                         pair.question_id: pair.method_version},
                         requirement=None if not checks else "fail" if "fail" in outcomes else
                         "unknown" if "unknown" in outcomes else "pass",
                         obstacles=obstacles, alignments=alignments, actions=actions, gaps=gaps,
                         order=prioritize_trials(actions, obstacles, demand) if grouped else (),
                         status="partial" if records else "unavailable")


def read_iteration(snapshot, query, pair):
    def read_profile(product):
        request = ProfileRequest(sku=product.definition.product.sku, profile_type="product_benchmark",
                                 channel=query.channel, version=pair.version, conditions=query.conditions)
        return get_sku_profile({snapshot.scope.category_code: snapshot}, request)

    own = read_profile(pair.own)
    benchmark, reference = own.benchmark, own.reference_scope
    comparison = query.model_copy(update={"view": "competitive_comparison", "conditions": (), "displayed_summary": None})
    sources = {"PR-06/own": own.analysis_id, "CR-06": competitive_report(pair, comparison).analysis_id}
    for role in ("own", "competitor"):
        demand = getattr(pair, role).demand
        request = ProfileRequest(sku=demand.product.sku, profile_type="consumer_demand", version=pair.version)
        sources["CI-04/" + role] = describe_demand(demand, request)["analysis_id"]
    direct = ()
    if query.conditions and (isinstance(benchmark, NoBandTable) or not benchmark.market.band or not any(
            r.sku == pair.competitor.definition.product.sku for r in benchmark.peers)):
        other = read_profile(pair.competitor)
        study = other.benchmark
        require(study.scope == benchmark.scope and study.version == pair.version and study.channel == query.channel
                and study.market_edition == benchmark.market_edition and type(study) is type(benchmark)
                and study.definition and study.definition.model_dump() == pair.competitor.definition.model_dump(),
                "指定对标款的资料范围不一致")
        if isinstance(study, ProductBenchmark):
            require((study.weekly_version, study.price_period, study.band_basis)
                    == (benchmark.weekly_version, benchmark.price_period, benchmark.band_basis), "对标分档周不一致")
            direct = tuple(c.target for c in study.capabilities)
        else:
            direct = study.checks
        sources["PR-06/competitor"] = other.analysis_id
    snapshot.check_current()
    result = build_iteration_plan(benchmark, pair, reference=reference, direct=direct)
    return result.model_copy(update={"source_analyses": sources})


class IterationData(Record):
    scope: ProductScope
    version: Text
    summary: Text
    iteration_plan: IterationPlan
    number_literals: dict[Text, Text] = Field(default_factory=dict)

    @property
    def weekly_edition(self):
        return self.iteration_plan.comparison.weekly_edition


class IterationReport(IterationData, Presentation):
    pass


def iteration_report(plan, query):
    """Preserve the public Python entry while keeping presentation code separate."""
    from .iteration_report import describe_iteration
    return describe_iteration(plan, query)
