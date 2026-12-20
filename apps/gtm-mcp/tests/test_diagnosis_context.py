from decimal import Decimal as D

import pytest
from jsonschema import FormatChecker, validate

from catforge_gtm.catalog import OfferDetail
from catforge_gtm.categories import RoutingError
from catforge_gtm.brand_performance import read_brand_performance
from catforge_gtm.diagnosis_context import benchmark, brand_change
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.product_diagnosis import read_diagnosis, review_window
from catforge_gtm.products import PerformanceRequest, resolve_short_name
from catforge_gtm.sample import sample
from test_business_performance import offer
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_product_diagnosis import OWN, with_history


def test_cross_year_with_and_without_iso_week_53():
    assert review_window("26W50") == ("26W51", "26W52", "26W53", "27W01")
    assert review_window("25W52")[0] == "26W01"


def test_gap_uses_unrounded_share_and_growth_excludes_subject():
    b = benchmark(tuple(map(D, (37, 6, 2))), tuple(map(D, (183, 51, 9))))
    assert b.gap == D(6) - D(37) * 51 / 183
    assert b.other_growth_pct == D(-10100) / 146
    assert b.recovery == "restored" and b.delta_pp < 0
    empty = benchmark((D(0), D(0), D(0)), (D(0), D(10), D(0)))
    assert empty.gap is empty.other_growth_pct is None and empty.recovery == "unknown"


def test_fixed_members_and_missing_week(sized):
    snapshot = with_history(sized)
    data = read_diagnosis(snapshot, OWN)
    c, = data.channels
    assert data.investigate_channels == data.largest_unit_gaps == ("电商",)
    assert c.market.units.delta_pp == c.market.own_units_share_delta_pp
    assert c.market.units.recovery == "below"
    assert data.own.channel_trends["电商"].latest_units_weight_pct == 25
    snapshot.catalog.retail["A"] = snapshot.catalog.retail["A"][:-1]
    missing = read_diagnosis(snapshot, OWN)
    assert not missing.investigate_channels and missing.channels[0].market is None
    assert missing.own.channel_trends["电商"].latest.units_growth_pct is None


def test_brand_field_with_two_complete_products(sized):
    snapshot = with_history(sized)
    study = read_market_study(snapshot, SizingFilter(weeks=4))
    position = read_diagnosis(snapshot, OWN).position
    field = next(m for m in study.market_map.members if m.sku == "X").fields[0]
    with_field = position.product.model_copy(update={"fields": (field,)})
    members = [with_field if m.sku == "A" else m for m in study.market_map.members]
    brand = read_brand_performance(snapshot, study, with_field.brand)
    scoped = study.model_copy(update={"market_map": study.market_map.model_copy(update={"members": members})})
    result = brand_change(scoped, position.model_copy(update={"product": with_field}),
                          next(c for c in brand.channels if c.channel == "电商"))
    assert result.fields[0].comparable_skus == 2
    assert result.fields[0].role == field.role
    assert result.product_decline_rank == 1


def test_reverse_case_and_duplicate_week(sized):
    snapshot = with_history(sized)
    rows = snapshot.catalog.retail["A"]
    snapshot.catalog.retail["A"] = rows[:4] + tuple(
        r.model_copy(update={"quantity": D(80), "amount": D(8000)}) for r in rows[4:])
    result = read_diagnosis(snapshot, OWN)
    assert result.channels[0].market.signal == "resilient"
    assert not result.investigate_channels and not result.largest_unit_gaps
    snapshot.catalog.retail["A"] += rows[:1]
    with pytest.raises(ValueError):
        read_diagnosis(snapshot, OWN)


def test_strict_client_wall_clock_and_offset():
    schema = OfferDetail.model_json_schema(mode="serialization")
    for instant in ("2026-01-01T08:00:00", "2026-01-01T08:00:00+08:00"):
        row = offer(1, 1, 100, collected_at=instant).model_dump(mode="json")
        assert row["collected_at"] == instant
        validate(row, schema, format_checker=FormatChecker())


def test_name_is_scoped_and_ambiguity_never_guesses():
    snapshot = sample()
    products = snapshot.catalog.products
    for sku, model in (("A", "BCD-405A"), ("B", "BCD-4050"), ("X", "BCD-405X")):
        products[sku] = products[sku].model_copy(update=dict(brand="试验", model=model))
    query = PerformanceRequest(own="试验 405L", lookup="model")
    assert resolve_short_name({"TV": snapshot}, query) == query
    assert resolve_short_name({"REFRIGERATOR": snapshot}, query).own == "BCD-405A"
    full = PerformanceRequest(own="试验 BCD-405A", lookup="model")
    assert resolve_short_name({"REFRIGERATOR": snapshot}, full).own == "BCD-405A"
    products["B"] = products["B"].model_copy(update={"model": "BCD-405B"})
    with pytest.raises(RoutingError, match="多款") as err:
        resolve_short_name({"REFRIGERATOR": snapshot}, query)
    assert "BCD-405X" not in str(err.value)
