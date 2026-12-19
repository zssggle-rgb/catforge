"""8X05. Conjunction of explicit screening limits. No inferred fit or buying intent."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, model_validator

from .catalog import Offer, Record, Text, normalized, require
from .knowledge import Knowledge

Status = Literal["pass", "fail", "unknown"]
Limit = Annotated[Decimal, Field(gt=0, max_digits=16, decimal_places=3)]


class Dimension(Record):
    metric: Literal["body_width", "body_depth"]
    maximum: Limit
    unit: Literal["cm", "mm"]


class Budget(Record):
    metric: Literal["offer_price"]
    maximum: Decimal = Field(gt=0, max_digits=16, decimal_places=2)
    unit: Literal["CNY"]
    day: date
    platform: Text
    left_listing: Text
    right_listing: Text


class Drawer(Record):
    metric: Literal["drawer_removal_90"]


Constraint = Annotated[Dimension | Budget | Drawer, Field(discriminator="metric")]


class Scenario(Record):
    name: Text
    conditions: tuple[Constraint, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_metrics(self):
        require(len({c.metric for c in self.conditions}) == len(self.conditions), "同一条件重复")
        return self


class Observation(Record):
    value: Decimal | bool
    unit: Literal["cm", "mm", "CNY", "boolean"]
    evidence_ids: tuple[Text, ...]
    excerpt: str | None = None
    offer: Offer | None = None


class Check(Record):
    condition: Constraint
    status: Status
    reason: Literal["missing", "conflicting", "within_limit", "above_limit", "explicit_yes", "explicit_no"]
    observations: tuple[Observation, ...]
    # Signed difference in the caller's units. A positive value exceeds the limit.
    excess: Decimal | None = None


class Screen(Record):
    status: Status
    checks: tuple[Check, ...]


class ScenarioResult(Record):
    name: Text
    left: Screen
    right: Screen
    eligible: Literal["both", "left_only", "right_only", "neither", "unknown"]


# Strict, anchored nominal cabinet claims. A lid, gap, area, cutout or drawer is not a body dimension.
_SIZE = re.compile(r"(?P<n>\d{1,5}(?:\.\d{1,3})?)\s*(?P<u>cm|mm|厘米|毫米)")
_AXIS = {
    "body_width": re.compile(r"(?:黄金)?(?:宽度|宽距|宽)(?=$|零嵌|三侧|设计|机身|纯平)"),
    "body_depth": re.compile(r"(?:机身深度|机身厚度|整机深度)(?=$|设计|零嵌|纯平)"),
}
_MM = {"cm": 10, "mm": 1}
_DRAWER = re.compile(r"(?:开门|开门角度)90(?:°|度)(可|不可)(?:完整取出抽屉|取出整个抽屉)")


def _claims(product: Knowledge, condition: Dimension | Drawer):
    for q in product.questions:
        for path in q.paths:
            if not (path.point and path.response and path.quote and path.evidence_ids):
                continue
            title = normalized(path.response).strip()
            excerpts = [normalized(t).strip() for t in path.quote.split(" ｜ ")]
            if isinstance(condition, Drawer):
                match = _DRAWER.fullmatch(title)
                if match and title in excerpts:
                    yield Observation(value=match[1] == "可", unit="boolean", excerpt=path.quote,
                                      evidence_ids=path.evidence_ids)
                continue
            size = _SIZE.match(title)
            if not size or not _AXIS[condition.metric].match(title, size.end()):
                continue
            # Require the same measurement and object in a manufacturer excerpt, not just a parsed title.
            if not any(t.startswith(size[0]) and _AXIS[condition.metric].match(t, size.end()) for t in excerpts):
                continue
            unit = {"厘米": "cm", "毫米": "mm"}.get(size["u"], size["u"])
            if Decimal(size["n"]) > 0:
                yield Observation(value=size["n"], unit=unit, evidence_ids=path.evidence_ids, excerpt=path.quote)


def check_condition(product: Knowledge, condition: Constraint, *, offers: tuple[Offer, ...] = (),
                    left: bool = True) -> Check:
    if isinstance(condition, Budget):
        listing = condition.left_listing if left else condition.right_listing
        rows = tuple(Observation(value=o.low_hand_price_cny, unit="CNY", offer=o, evidence_ids=(o.evidence_id,))
                     for o in offers if (o.day, o.platform, o.platform_sku) == (condition.day, condition.platform, listing))
    else:
        rows = tuple(_claims(product, condition))
    if isinstance(condition, Dimension):
        values = {o.value * _MM[o.unit] / _MM[condition.unit] for o in rows}
    else:
        values = {o.value for o in rows}
    if len(values) != 1:
        return Check(condition=condition, status="unknown", reason="conflicting" if rows else "missing",
                     observations=rows)
    value = values.pop()
    if isinstance(condition, Drawer):
        return Check(condition=condition, status="pass" if value else "fail",
                     reason="explicit_yes" if value else "explicit_no", observations=rows)
    excess = value - condition.maximum
    return Check(condition=condition, status="fail" if excess > 0 else "pass",
                 reason="above_limit" if excess > 0 else "within_limit", observations=rows, excess=excess)


def _screen(product: Knowledge, offers: tuple[Offer, ...], scenario: Scenario, left: bool) -> Screen:
    checks = tuple(check_condition(product, c, offers=offers, left=left) for c in scenario.conditions)
    states = {c.status for c in checks}
    status = "fail" if "fail" in states else "unknown" if "unknown" in states else "pass"
    return Screen(status=status, checks=checks)


def evaluate(scenario: Scenario, left: Knowledge, right: Knowledge,
             left_offers: tuple[Offer, ...], right_offers: tuple[Offer, ...]) -> ScenarioResult:
    a = _screen(left, left_offers, scenario, True)
    b = _screen(right, right_offers, scenario, False)
    outcomes = {("pass", "pass"): "both", ("pass", "fail"): "left_only",
                ("fail", "pass"): "right_only", ("fail", "fail"): "neither"}
    return ScenarioResult(name=scenario.name, left=a, right=b, eligible=outcomes.get((a.status, b.status), "unknown"))
