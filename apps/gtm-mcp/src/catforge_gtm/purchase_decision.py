"""CI-05 evidence for shortlist and comparison hypotheses, plus direct accounts."""

from datetime import date
from typing import Literal

from .catalog import Product, ProductScope, Record, Selector, Text, known, require
from .definition import SellingPoint, read_product_definitions
from .demand import Need, read_consumer_demands
from .observations import Feedback, Selection, Window
from .release import Snapshot
from .semantic import Edition

Stage = Literal["shortlist", "compare", "other"]
DecisionStatus = Literal["ok", "partial", "unavailable"]
STAGES: dict[str, Stage] = {"核心选购因素": "shortlist", "重点比较因素": "compare"}


class Factor(Record):
    stage: Stage
    confidence: Literal["conditional"] = "conditional"
    need: Need


class Participant(Record):
    sku: Text
    node: Text
    model: Text
    brand: Text
    role: Literal["own", "competitor"]


class Direction(Record):
    """Keep a verified outcome without exposing an unresolved counterpart."""

    event: Text
    day: date
    evidence_id: Text
    chose_target: bool


class DirectEvidence(Record):
    review_window: Window | None = None
    selection_window: Window | None = None
    reasons: tuple[Feedback, ...] = ()
    choices: tuple[Selection, ...] = ()
    participants: dict[Text, Participant] = {}
    directions: tuple[Direction, ...] = ()


class PurchaseDecision(Record):
    question_id: Literal["CI-05"] = "CI-05"
    method_version: Literal["1.0"] = "1.0"
    version: Text
    scope: ProductScope
    product: Product
    source_methods: dict[Text, Text]
    editions: dict[str, Edition]
    factors: tuple[Factor, ...]
    points: dict[Text, SellingPoint]
    direct: DirectEvidence
    gaps: tuple[Text, ...]
    status: DecisionStatus


def _direct(snapshot: Snapshot, sku: str) -> DirectEvidence:
    observations = snapshot.observations
    if observations is None:
        return DirectEvidence()
    require(observations.scope == ProductScope(**snapshot.scope.model_dump(include=set(ProductScope.model_fields))),
            "购买证据超出本次授权版本")
    reasons = []
    for feedback in observations.feedback(sku):
        if feedback.phase != "reason" or not feedback.topic_known:
            continue
        rows = tuple(row for row in feedback.sources
                     if row.confidence == "verified" and row.stance != "unknown")
        reasons.append(feedback.model_copy(update={"sources": rows}))
    choices, directions, participants = [], [], {}
    catalog = snapshot.catalog
    for row in observations.selections:
        if not row.chosen or sku not in (row.own, row.competitor):
            continue
        # Observations.bind has already checked both literal models and the
        # chosen excerpt. Restrict the projection to this same grant.
        require(row.own in catalog.grant.own and row.competitor in catalog.grant.competitors
                and row.chosen in (row.own, row.competitor), "选择方向或授权范围错误")
        pair = [catalog.view(key) for key in (row.own, row.competitor)]
        if not all(known(item.brand) for item in pair):
            directions.append(Direction(event=row.event, day=row.day, evidence_id=row.evidence_id,
                                        chose_target=row.chosen == sku))
            continue
        for item in pair:
            participants[item.sku] = Participant(sku=item.sku, node=item.node, brand=item.brand, model=item.model,
                                                 role="own" if item.sku == row.own else "competitor")
        choices.append(row)
    return DirectEvidence(review_window=observations.windows.get("reviews"),
                          selection_window=observations.windows.get("selections"),
                          reasons=reasons, choices=choices, participants=participants, directions=directions)


def read_purchase_decision(snapshot: Snapshot, selector: Selector, *,
                           version: str | None = None) -> PurchaseDecision:
    demand, = read_consumer_demands(snapshot, [selector], version=version).values()
    definition, = read_product_definitions(snapshot, [selector], version=demand.version).values()
    require(demand.scope == definition.scope and demand.product.sku == definition.product.sku
            and demand.product.node == definition.product.node, "选购与产品证据的版本或机型不一致")
    require(all(demand.editions[name] == edition for name, edition in definition.editions.items()),
            "选购与产品证据的图谱期次不一致")

    factors = tuple(Factor(stage=STAGES.get(need.role, "other"), need=need) for need in demand.needs)
    points = {}
    for factor in factors:
        for criterion in factor.need.criteria:
            for response in criterion.responses:
                if response.point:
                    point = definition.points.get(response.point.code)
                    require(point is not None and point.node == response.point.node and point.name == response.point.name
                            and response.quotes and all(q in point.quotes for q in response.quotes),
                            "回应卖点或引文未关联同款产品")
                    points[point.code] = point

    direct = _direct(snapshot, demand.product.sku)
    gaps = list(demand.gaps)
    if not direct.reasons:
        gaps.append("当前范围未取得可核验的消费者自述购买理由。")
    if direct.directions:
        gaps.append("部分选择记录的品牌身份待核，仅保留选择方向。")
    elif not direct.choices:
        gaps.append("当前范围未取得有明确选择方向的双型号记录。")
    status = "unavailable"
    if factors or direct.reasons or direct.choices or direct.directions:
        status = "partial" if gaps else "ok"

    snapshot.check_current()
    return PurchaseDecision(version=demand.version, scope=demand.scope, product=demand.product,
                            source_methods={demand.question_id: demand.method_version,
                                            definition.question_id: definition.method_version},
                            editions=demand.editions, factors=factors, points=points, direct=direct,
                            gaps=gaps, status=status)
