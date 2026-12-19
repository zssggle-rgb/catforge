"""PI-01 scoped prototype briefs built from authorized observed layout cells."""

from decimal import Decimal
from typing import Literal

from .battlefield_strength import PriceCell, StrengthMap, read_battlefield_strength, require_strength_coverage
from .catalog import ProductScope, Record, Text, require
from .consumer_map import ConsumerMap, read_consumer_map
from .market_size import ChannelSize, MarketSlice, MarketStudy, SizingFilter, channel_sizes, market_members, read_market_study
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
    method_version: Literal["1.0"] = "1.0"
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


def build_new_product_plan(study: MarketStudy, layout: ProductLayout, consumer: ConsumerMap, strength: StrengthMap, *,
                           market: str, channel: str, band: str | None = None,
                           need: str | None = None, limit: int = 3) -> NewProductPlan:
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
    require(segment is not None and (band is None or band in (segment.labels or ())), "未找到授权市场或发布价带")
    require(need is None or need in layout.needs, "未找到授权需求分组")
    market_rows = market_members(study, MarketSlice(market=market))
    require(channel in study.channels, "未找到授权观察渠道")
    require_strength_coverage(study, strength, market=market, channel=channel)
    observation, = (c for c in channel_sizes(study, market_rows) if c.channel == channel)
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
    consumer = read_consumer_map(snapshot, selection, version=version)
    layout = project_product_layout(snapshot, study, product, consumer, channel)
    strength = read_battlefield_strength(study, product, snapshot.catalog.grant.own, market=market, channel=channel)
    return build_new_product_plan(study, layout, consumer, strength, market=market, channel=channel,
                                  band=band, need=need, limit=limit)
