import pytest

from catforge_gtm.market_size_report import SizingRequest
from catforge_gtm.pricing_trial import PricingTrial, after_price


def item(sku="A", basis="3199", candidate="2969", **kwargs):
    data = dict(sku=sku, brand="样牌", model="XY-" + sku, channel="电商", role="upper",
                basis_cny=basis, source={"kind": "hypothesis"}, can_stack=None,
                valid_from="2026-12-21", valid_until="2026-12-28")
    if candidate is not None:
        data["candidate_cny"] = candidate
    return data | kwargs


def test_request_limits_and_binding():
    common = dict(category_code="REFRIGERATOR", channel="电商", version="edition")
    assert "pricing_trial" not in SizingRequest(**common).model_dump()
    trial = dict(items=[item(), item("B", "2999", "2899", role="lower")])
    query = SizingRequest(**common, view="pricing_ladder", pricing_trial=trial)
    assert query.model_dump(mode="json")["pricing_trial"] == trial
    for change in ({"view": "size"}, {"version": None}, {"market": "样例"}, {"weeks": 2}):
        with pytest.raises(ValueError):
            SizingRequest.model_validate(query.model_dump() | change)
    for other in (item("B"), item("A", role="lower"), item("B", "3200", role="lower"),
                  item("B", "3199", role="lower"), item("B", "2900", role="lower", channel="其他"),
                  item("B", "2900", role="lower", valid_until="2026-12-29")):
        with pytest.raises(ValueError):
            PricingTrial(items=[item(), other])


def test_price_terms_are_explicit_and_stack_only_by_confirmation():
    direct = dict(kind="amount", value="150", condition="直减")
    coupon = dict(kind="amount", value="80", condition="平台券")
    stacked = item(candidate=None, can_stack=True, discounts=[direct, coupon])
    row = PricingTrial(items=[stacked]).items[0]
    assert after_price(row) == 2969 and after_price(row, 1) == 3049 and after_price(row, 0) == 3119
    for kind, value in (("reduction", "0.05"), ("discount", "0.95")):
        term = dict(kind=kind, value=value, condition="折扣")
        row = PricingTrial(items=[item(basis="100", candidate=None, discounts=[term])]).items[0]
        assert after_price(row) == 95
    for change in ({"candidate_cny": "100"}, {"discounts": []}, {"discounts": [direct, direct]},
                   {"basis_cny": "0"}, {"basis_cny": "3199.001"}, {"valid_until": "2026-02-30"},
                   {"can_stack": False}, {"can_stack": None}, {"basis_cny": "230"},
                   {"source": {"kind": "PS-01", "analysis_id": "unverified"}},
                   {"discounts": [dict(coupon, kind="discount", value="95")]},
                   {"discounts": [dict(coupon, value="-3")]}):
        with pytest.raises(ValueError):
            PricingTrial(items=[stacked | change])
