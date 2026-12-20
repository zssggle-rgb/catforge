"""PI-01 scoped prototype briefs built from authorized observed layout cells."""

from decimal import Decimal
from typing import Literal

from .battlefield_strength import PriceCell, StrengthMap, read_battlefield_strength, require_strength_coverage
from .catalog import ProductScope, Record, Text, require
from .consumer_map import ConsumerMap, project_consumer_map
from .market_size import ChannelSize, MarketSlice, MarketStudy, SizingFilter, channel_sizes, market_members, read_market_study
from .new_product_paths import DesignReview, compare_design_paths
from .product_layout import CoverageCell, ProductLayout, project_product_layout
from .product_value import ProductValueMap, read_product_value_map
from .release import Snapshot
from .retail import WeeklyEdition


class PrototypeReference(Record):
    sku: Text
    model: Text
    question_nodes: tuple[Text, ...]
    tasks: tuple[Text, ...]
    audiences: tuple[Text, ...]
    scenes: tuple[Text, ...]
    core_standards: tuple[Text, ...]
    other_standards: tuple[Text, ...]
    linked_responses: tuple[Text, ...]
    evidence_ids: tuple[Text, ...]


class NewProductCandidate(Record):
    position: CoverageCell
    market_field: Text
    field_name: Text
    competition: PriceCell
    need: Text
    value: Text
    references: tuple[PrototypeReference, ...]
    required: tuple[Text, ...]
    required_basis: Literal["core_question", "prototype_check", "unknown"]
    optional: tuple[Text, ...]
    defer: tuple[Text, ...]
    verification: tuple[Text, ...]
    confidence: Literal["conditional"] = "conditional"


class NewProductPlan(Record):
    question_id: Literal["PI-01"] = "PI-01"
    method_version: Literal["1.0", "1.1"] = "1.0"
    scope: ProductScope
    version: Text
    weekly_edition: WeeklyEdition
    week: Text
    price_period: Text | None
    source_methods: dict[Text, Text]
    market: Text
    channel: Text
    market_observation: ChannelSize
    selected_band: Text | None
    selected_need: Text | None
    candidates: tuple[NewProductCandidate, ...]
    gaps: tuple[Text, ...]
    review: DesignReview | None = None


def _unique(values):
    return tuple(dict.fromkeys(values))


def _references(layout, consumer, candidates):
    for sku, nodes in candidates:
        member = layout.members[sku]
        questions = [need for need in consumer.members[sku].needs if need.node in nodes]
        criteria = [c for need in questions for c in need.criteria]
        yield PrototypeReference(sku=sku, model=member.model, question_nodes=[n.node for n in questions],
                                 tasks=_unique(t.name for n in questions for t in n.tasks),
                                 audiences=_unique(a.name for n in questions for a in n.audiences),
                                 scenes=_unique(s.name for n in questions for s in n.scenes),
                                 core_standards=_unique(c.standard for n in questions if n.role == "核心选购因素"
                                                        for c in n.criteria),
                                 other_standards=_unique(c.standard for n in questions if n.role != "核心选购因素"
                                                         for c in n.criteria),
                                 linked_responses=_unique(r.point.name for c in criteria for r in c.responses if r.point),
                                 evidence_ids=_unique(q.evidence_id for c in criteria for r in c.responses for q in r.quotes))


def _options(layout: ProductLayout, consumer: ConsumerMap, strength: StrengthMap, field_questions, *,
             market: str, channel: str, band: str | None, need: str | None):
    competing = {}
    for field in strength.battlefields:
        if field.market != market:
            continue
        for row in field.channels:
            if row.channel == channel:
                for cell in row.price_cells:
                    competing.setdefault(cell.band, []).append((field, cell))
    for entry in layout.coverage:
        if entry.market != market or (band and entry.band != band) or (need and entry.need != need):
            continue
        if not entry.market_reference or entry.status == "covered":
            continue
        match = []
        for field, cell in competing.get(entry.band, ()):
            candidates = []
            for sku in sorted(set(entry.market_reference).intersection(cell.competitor_skus)):
                nodes = {node for pair in layout.members[sku].pairs if (pair.value, pair.need) == (entry.value, entry.need)
                         for node in pair.question_nodes}
                nodes &= field_questions.get((sku, field.code), set())
                if nodes:
                    candidates.append((sku, nodes))
            if candidates:
                match.append((len(candidates), field, cell, candidates))
        if match:
            _, field, cell, candidates = max(match, key=lambda row: (row[0], row[1].code))
            yield entry, field, cell, tuple(_references(layout, consumer, candidates[:3]))


def _briefs(review, strength, channel):
    fields = {f.code: f for f in strength.battlefields}
    for example in review.examples:
        if example.index not in review.trials:
            continue
        decision = review.directions[example.index]
        trace = example.reference
        p = trace.response
        field = fields[example.field]
        cell = next(c for ch in field.channels if ch.channel == channel
                    for c in ch.price_cells if c.band == decision.cell.band)
        ref = PrototypeReference(
            sku=p.sku, model=p.model, question_nodes=(p.question_node,), tasks=trace.tasks,
            audiences=trace.people, scenes=trace.scenes, core_standards=(p.standard,) if trace.core else (),
            other_standards=() if trace.core else (p.standard,), linked_responses=(p.solution,),
            evidence_ids=(p.evidence_id,))
        yield NewProductCandidate(
            position=decision.cell, market_field=field.code, field_name=field.name, competition=cell,
            need=example.need, value=example.value, references=(ref,), required=(p.standard,),
            required_basis="core_question" if trace.core else "prototype_check", optional=(),
            defer=("暂缓未证明能改善本任务的附加功能。取消后若核心任务受损，恢复该项。",),
            verification=(decision.reason,
                          "产品经理用同一任务核实客群和使用条件。现款通过就停止新增。",
                          "渠道先排除缺货。工程按同一标准对照改款、样机和参考款，保住原任务并通过公差复测。",
                          "财务复核成本，渠道核实意愿价格。没有独立收益或代价超限就退回。"))


def build_new_product_plan(study: MarketStudy, layout: ProductLayout, consumer: ConsumerMap, strength: StrengthMap, *,
                           market: str, channel: str, band: str | None = None,
                           need: str | None = None, limit: int = 3,
                           product: ProductValueMap | None = None, proofs: dict | None = None) -> NewProductPlan:
    source, current = study.market_map, study.windows.current
    require(limit > 0, "至少返回一个候选或缺证说明")
    scope_fields = set(ProductScope.model_fields)
    scope_data = source.scope.model_dump(include=scope_fields)
    require(len(current) == 1 and layout.week == current[0] and layout.channel == channel
            and all(p.version == source.version and p.scope.model_dump(include=scope_fields) == scope_data
                    for p in (layout, consumer, strength))
            and layout.weekly_version == study.weekly_edition.version
            and consumer.weekly_edition == strength.weekly_edition == study.weekly_edition
            and consumer.windows == strength.windows == study.windows
            and layout.price_period == strength.price_period == source.price_period
            and layout.band_basis == source.band_basis
            and layout.members.keys() == consumer.members.keys() == {m.sku for m in source.members},
            "新品定义的品类、周窗、价带、版本或授权成员不一致")
    segment = next((s for s in source.markets if s.name == market), None)
    require(segment is not None and (band is None or not segment.labels or band in segment.labels), "未找到授权市场或发布价带")
    require(need is None or need in layout.needs, "未找到授权需求分组")
    market_rows = market_members(study, MarketSlice(market=market))
    require(channel in study.channels, "未找到授权观察渠道")
    require((proofs is None) == (product is None), "请同时提供价值图和同题原文")
    if channel in source.channels or proofs is None:
        require_strength_coverage(study, strength, market=market, channel=channel)
    observation, = (c for c in channel_sizes(study, market_rows) if c.channel == channel)
    if proofs is not None:
        review = compare_design_paths(study, layout, consumer, product, strength, proofs,
                                      segment=segment, members=market_rows, band=band, need=need, limit=limit)
        gaps = ["价带只供试验，不能当作目标零售价。顾客选择、实际体验、成本及量产可行性待验。",
                "单周成交不能证明持续在售。重叠需求和战场的成交不能相加或当成增量。"]
        if not review.rules:
            gaps.insert(0, "本版缺少该渠道在所选市场的价格带分界。暂不能确认哪个价档需要补新品。")
        elif not review.directions:
            gaps.insert(0, "没有同时具备可分档成交与同题直接回应的组合，不能判为市场空缺。")
        return NewProductPlan(
            method_version="1.1", scope=ProductScope(**scope_data), version=source.version,
            weekly_edition=study.weekly_edition, week=current[0], price_period=source.price_period,
            source_methods={p.question_id: p.method_version for p in (study, layout, consumer, strength)},
            market=market, channel=channel, market_observation=observation, selected_band=band, selected_need=need,
            candidates=tuple(_briefs(review, strength, channel)), gaps=gaps, review=review)
    # Legacy 1.0 callers supplied four projections without criterion-level
    # proofs. Their historical shortlist is never eligible for a 1.1 decision.
    field_questions = {(m.sku, f.code): {q.node for q in f.questions} for m in market_rows for f in m.fields}
    options = sorted(_options(layout, consumer, strength, field_questions,
                              market=market, channel=channel, band=band, need=need),
                     key=lambda row: (row[0].status == "data_unknown", -(row[0].observed_revenue or Decimal(0)),
                                      row[0].need, row[0].value))
    seen = set()
    candidates = []
    for entry, field, cell, refs in options:
        key = entry.band, entry.need
        if key in seen:
            continue
        seen.add(key)
        required = _unique(s for r in refs for s in r.core_standards)
        other = _unique(s for r in refs for s in r.other_standards)
        basis = "core_question" if required else "prototype_check" if other else "unknown"
        if not required:
            required = other[:1]
        optional = tuple(s for s in other if s not in required)
        candidates.append(NewProductCandidate(
            position=entry, market_field=field.code, field_name=field.name, competition=cell,
            need=layout.needs[entry.need], value=layout.values[entry.value], references=refs,
            required=required, required_basis=basis, optional=optional,
            defer=("首轮原型先搁置没有同题证据、且会增加成本或操作复杂度的额外功能。",
                   "可选能力须经任务试验明确独立收益后再纳入首发规格。"),
            verification=("核实目标客群在所列场景中是否仍有未解决的问题。",
                          "在相同使用条件下对照现有型号。逐项实测拟定标准、方案价值和使用代价。",
                          "复核渠道报价、竞品在售及本品供给，核定成本、制造公差和合规约束。")))
        if len(candidates) == min(3, limit):
            break
    gaps = ["所选价带是发布观察范围，实际目标零售价与意愿价格仍需单独验证。",
            "消费者未满足程度、真实买家和收益待验证。本品资料未齐时先补齐相同价带与原题证据。"]
    if not candidates:
        gaps.append("所选条件下缺少可同时追溯的比较范围和需求组合。")
    return NewProductPlan(scope=ProductScope(**scope_data), version=source.version,
                          weekly_edition=study.weekly_edition, week=current[0], price_period=source.price_period,
                          source_methods={study.question_id: study.method_version, layout.question_id: layout.method_version,
                                          consumer.question_id: consumer.method_version, strength.question_id: strength.method_version},
                          market=market, channel=channel, market_observation=observation, selected_band=band,
                          selected_need=need, candidates=candidates, gaps=gaps)


def read_new_product_plan(snapshot: Snapshot, selection: SizingFilter, *, market: str, channel: str,
                          band: str | None = None, need: str | None = None,
                          version: str | None = None, value: ProductValueMap | None = None,
                          limit: int = 3) -> NewProductPlan:
    study = read_market_study(snapshot, selection, version=version)
    product = value if value is not None else read_product_value_map(snapshot, selection, version=version)
    consumer = project_consumer_map(snapshot, study)
    proofs = {}
    layout = project_product_layout(snapshot, study, product, consumer, channel, proofs=proofs)
    strength = read_battlefield_strength(study, product, snapshot.catalog.grant.own, market=market, channel=channel)
    return build_new_product_plan(study, layout, consumer, strength, market=market, channel=channel,
                                  band=band, need=need, limit=limit, product=product, proofs=proofs)
