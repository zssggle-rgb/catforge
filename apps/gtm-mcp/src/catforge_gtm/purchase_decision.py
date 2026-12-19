"""CI-05 evidence for shortlist and comparison hypotheses, plus direct accounts."""

from typing import Literal

from .catalog import Product, ProductScope, Record, Selector, Text, require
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


class DirectEvidence(Record):
    review_window: Window | None = None
    selection_window: Window | None = None
    reasons: tuple[Feedback, ...] = ()
    choices: tuple[Selection, ...] = ()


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


def _direct(observations, sku):
    if observations is None:
        return DirectEvidence()
    reasons = []
    for feedback in observations.feedback(sku):
        if feedback.phase != "reason" or not feedback.topic_known:
            continue
        rows = tuple(row for row in feedback.sources
                     if row.confidence == "verified" and row.stance != "unknown")
        reasons.append(feedback.model_copy(update={"sources": rows}))
    choices = tuple(row for row in observations.selections
                    if row.chosen and sku in (row.own, row.competitor))
    return DirectEvidence(review_window=observations.windows.get("reviews"),
                          selection_window=observations.windows.get("selections"),
                          reasons=reasons, choices=choices)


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
                    require(point is not None and point.node == response.point.node, "回应卖点未关联同款产品")
                    points[point.code] = point

    direct = _direct(snapshot.observations, demand.product.sku)
    gaps = list(demand.gaps)
    if not direct.reasons:
        gaps.append("当前范围未取得可核验的消费者自述购买理由。")
    if not direct.choices:
        gaps.append("当前范围未取得有明确选择方向的双型号记录。")
    status = "unavailable"
    if factors or direct.reasons or direct.choices:
        status = "partial" if gaps else "ok"

    snapshot.check_current()
    return PurchaseDecision(version=demand.version, scope=demand.scope, product=demand.product,
                            source_methods={demand.question_id: demand.method_version,
                                            definition.question_id: definition.method_version},
                            editions=demand.editions, factors=factors, points=points, direct=direct,
                            gaps=gaps, status=status)
