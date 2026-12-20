"""PS-03 conditional hand prices, independently scoped to the authorized own list."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import Field, StrictBool, model_serializer, model_validator

from .catalog import Record, Text, require
from .pricing_ladder import CENT

Money = Annotated[str, Field(pattern=r"^\d{1,14}(?:\.\d{1,2})?$")]
Day = Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")]


class Hypothesis(Record):
    # An analysis ID alone cannot establish a reread or transfer an entitlement.
    kind: Literal["hypothesis"]


class PriceTerm(Record):
    kind: Literal["amount", "discount", "reduction"]
    value: str = Field(pattern=r"^\d{1,14}(?:\.\d{1,8})?$")
    condition: Text = Field(max_length=128)

    @model_validator(mode="after")
    def check_term(self):
        value = Decimal(self.value)
        require(self.condition.strip() != "-" and value > 0, "优惠条件和数值须明确")
        if self.kind == "amount":
            require(value.as_tuple().exponent >= -2, "减免金额最多两位小数")
        else:
            require(self.value.startswith("0.") and value < 1, "折扣和降幅用零与一之间的小数")
        return self


class PriceItem(Record):
    role: Literal["lower", "upper"]
    sku: Text
    brand: Text
    model: Text
    channel: Text
    basis_cny: Money
    source: Hypothesis
    valid_from: Day
    valid_until: Day
    can_stack: StrictBool | None
    candidate_cny: Money | None = None
    discounts: tuple[PriceTerm, ...] | None = Field(None, min_length=1, max_length=3)

    @model_validator(mode="after")
    def check_terms(self):
        require(Decimal(self.basis_cny) > 0 and date.fromisoformat(self.valid_from) <= date.fromisoformat(self.valid_until),
                "请明确正的常规基准价与有效期")
        require(len(self.model_fields_set & {"discounts", "candidate_cny"}) == 1
                and (self.discounts is not None) != (self.candidate_cny is not None), "候选到手价和减免条件二选一")
        if self.discounts:
            require(len(self.discounts) == 1 or self.can_stack is True, "互斥或未知叠加条件须逐项另试")
            require(len({d.condition for d in self.discounts}) == len(self.discounts), "不能重复使用同一优惠条件")
        after_price(self)
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        result = handler(self)
        result.pop("discounts" if self.candidate_cny is not None else "candidate_cny", None)
        return result


def after_price(item: PriceItem, omit: int | None = None) -> Decimal:
    """Apply explicit conditions in declared order, rounding each step to cents."""
    price = Decimal(item.candidate_cny or item.basis_cny)
    for index, term in enumerate(item.discounts or ()):
        if index == omit:
            continue
        value = Decimal(term.value)
        if term.kind == "amount":
            price -= value
        else:
            price *= value if term.kind == "discount" else 1 - value
        price = price.quantize(CENT, rounding=ROUND_HALF_UP)
    require(price > 0, "试算到手价须大于零")
    return price


class PricingTrial(Record):
    items: tuple[PriceItem, ...] = Field(min_length=1, max_length=2)

    @model_validator(mode="after")
    def original_order(self):
        rows = {row.role: row for row in self.items}
        require(len(rows) == len(self.items) == len({row.sku for row in self.items})
                == len({row.model for row in self.items}), "试价角色与型号不能重复")
        require(len({(row.brand, row.channel, row.valid_from, row.valid_until) for row in self.items}) == 1,
                "试算须同品牌、同渠道、同一有效期")
        if len(rows) == 2:
            require(Decimal(rows["upper"].basis_cny) > Decimal(rows["lower"].basis_cny),
                    "原始基准不支持指定的高低价序")
        return self


class TrialPrice(PriceItem):
    before_cny: Decimal
    after_cny: Decimal


def authorize_trial(snapshot, study, query):
    """Check identities against the grant and MR-04 source before building a ladder."""
    if not query.pricing_trial:
        return
    require(query.version == snapshot.version == study.market_map.version
            and study.weekly_edition == snapshot.weekly_edition, "试算须固定本次授权图版和周版")
    source = {member.sku: member for member in study.market_map.members}
    markets = set()
    for item in query.pricing_trial.items:
        row = source.get(item.sku)
        require(item.sku in snapshot.catalog.grant.own and row and row.market
                and row.brand == item.brand and row.model == item.model and item.channel == query.channel
                and (not query.brand or query.brand == item.brand), "试价对象与授权本品、主品牌或渠道不符")
        markets.add(row.market)
    require(len(markets) == 1, "参与试算的款须在同一基础市场")
