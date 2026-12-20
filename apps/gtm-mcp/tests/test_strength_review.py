import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.battlefield_strength import read_battlefield_strength
from catforge_gtm.battlefield_strength_report import strength_report
from catforge_gtm.catalog import Weekly
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.product_value import read_product_value_map
from catforge_gtm.product_value_report import ValueMapRequest, get_product_value_map
from catforge_gtm.strength_review import HIGH, LOW, classify, contrast_price_cells
from test_product_value import bundle, sized, snap, valued
from test_transport import client


def query(**extra):
    return dict(category_code="REFRIGERATOR", view="battlefield_strength", limit=15, weeks=1) | extra


def report(snapshot, **extra):
    return get_product_value_map({"REFRIGERATOR": snapshot}, ValueMapRequest(**query(**extra)))


def matched(valued, side=3):
    selection = SizingFilter(weeks=2)
    study = read_market_study(valued, selection)
    values = read_product_value_map(valued, selection)
    source = next(m for m in values.members if m.market.sku == "X")
    segment, = study.market_map.markets
    products, observations = [], []
    for i in range(2 * side):
        own = i < side
        sku = str(i)
        product = source.market.model_copy(update={"sku": sku, "model": "model" + sku,
                                                   "brand": "own" if own else "other"})
        # The second value has a valid quote, but not for a question in these fields.
        evidence = dict(source.values)
        proof = evidence["VALUE2"][0]
        evidence["VALUE2"] = (proof.model_copy(update={"solutions": tuple(
            s.model_copy(update={"question_nodes": ("different",)}) for s in proof.solutions)}),)
        products.append(source.model_copy(update={"market": product, "role": "own" if own else "competitor",
                                                  "values": evidence}))
        for week, units, amount in [("26W02", 3, 165 if own else 135), ("26W03", 1, 135 if own else 165)]:
            observations.append(Weekly(sku=sku, channel="电商", week=week, quantity=units, amount=amount,
                                       evidence_id=sku + week, source="test"))
    fields = tuple(f.model_copy(update={"count": len(products)}) for f in segment.fields)
    catalog = study.market_map.model_copy(update={
        "markets": (segment.model_copy(update={"fields": fields, "count": len(products)}),),
        "members": tuple(m.market for m in products),
    })
    study = study.model_copy(update={"market_map": catalog, "observations": tuple(observations),
                                     "channels": ("电商",)})
    return study, values.model_copy(update={"members": tuple(products)})


def analysis(study, values):
    own = frozenset(m.market.sku for m in values.members if m.role == "own")
    return read_battlefield_strength(study, values, own)


def contrast(study, values, strength):
    return contrast_price_cells(study, values, strength, market=None, field=None, channel=None)


def describe(study, values, **extra):
    args = ValueMapRequest(**query(weeks=2, **extra))
    return strength_report(analysis(study, values), args, field=args.field, offset=args.offset, limit=args.limit,
                           study=study, values=values)


def test_opposite_bands_share_gap_and_repeated_roster(valued):
    study, products = matched(valued)
    first = describe(study, products, limit=1)
    other = describe(study, products, offset=1, limit=1, version=first.version)
    whole = describe(study, products)
    r = first.position_review
    assert first.next_offset == 1 and other.next_offset is None
    assert r == other.position_review == whole.position_review and len(r.fields) == 2
    assert first.report == whole.report == other.report
    assert len(r.observations) == 12 and len(r.baselines) == 2 and len(r.positions) == 4
    assert r.baselines[0].own_share_pct == 50 and r.baselines[0].own.revenue == 900
    a, b = r.positions[:2]
    assert (a.own_share_pct, a.gap_pp, a.own_units, a.competitor_units) == (55, 5, 9, 9)
    assert (b.own_share_pct, b.gap_pp, b.own_units, b.competitor_units) == (45, -5, 3, 3)
    assert (a.at_five, b.at_five, a.opposite, b.opposite) == (HIGH, LOW, (1,), (0,))
    assert r.counts == {"at_three": {HIGH: 2, LOW: 2}, "at_five": {HIGH: 2, LOW: 2},
                        "at_ten": {"balanced": 4}, "four_each": {"insufficient": 4}}
    assert {x.positions for x in r.repeated} == {(0, 2), (1, 3)}
    assert all(x.own_skus == ("0", "1", "2") for x in r.repeated)
    assert all(not c.question for f in r.fields for c in f.citations if c.value == "VALUE2")
    assert r.fields[0].values[1].no_linked_scheme == ("0", "1", "2", "3", "4", "5")
    assert "份额偏低但已有响应" in first.follow_ups[0].answer
    assert "同一组3款" in first.follow_ups[1].answer and "4格不再可比" in first.follow_ups[2].answer
    assert any(e.excerpt == "节能" for e in whole.provenance.evidence)


def test_thresholds_and_missing_observations(valued):
    assert classify(range(2), range(30), 50) == "insufficient"
    assert classify(range(3), range(3), Decimal("4.99999999")) == "balanced"
    assert classify(range(3), range(3), Decimal("-4.99999999")) == "balanced"
    assert classify(range(3), (), 100) == "competitor_not_observed"
    assert classify((), range(3), None) == "own_not_observed"
    assert classify((), (), None) == "none_observed"
    assert classify(range(4), range(4), None) == "insufficient"
    assert classify(range(4), range(4), -10, 10, 4) == LOW
    no_rules = report(replace(valued, market_bands=None))
    r = no_rules.position_review
    assert not r.positions and not r.rules and len(r.baselines) == 4 and len(r.fields) == 2
    assert "不能排出价位强弱" in no_rules.report.findings[0].detail
    assert all(b.no_observed_price_skus == ("X",) for b in r.baselines)
    assert r.baselines[0].unpriced.revenue == 140 and r.baselines[1].unpriced.revenue is None
    assert "不能据此认定没有弱点" in no_rules.follow_ups[0].answer
    blank = report(valued, market="厨房", field="M1", channel="电商")
    assert len(blank.position_review.fields) == 1 and blank.total_battlefields == 1
    assert blank.position_review.counts["at_five"] == {"none_observed": 2}
    assert blank.position_review.baselines[0].own_share_pct is None


def test_unpriced_revenue_remains_in_baseline_and_rejects_lost_fields(valued):
    study, values = matched(valued, 4)
    original = analysis(study, values)
    rows = list(study.observations)
    rows[0] = rows[0].model_copy(update={"quantity": None})
    partial = study.model_copy(update={"observations": tuple(rows)})
    result = describe(partial, values).position_review
    baseline = result.baselines[0]
    assert baseline.own_share_pct == 50 and baseline.unpriced.revenue == 165
    assert not baseline.no_observed_price_skus and result.positions[0].own_amount == 495
    assert result.positions[0].four_each == "insufficient" and result.positions[1].four_each == LOW
    with pytest.raises(ValueError, match="价带成员"):
        contrast(partial, values, original)
    with pytest.raises(ValueError, match="机型周成交重复"):
        contrast(study.model_copy(update={"observations": (*rows, rows[0])}), values, original)
    for changes in ({"battlefields": original.battlefields[1:]}, {"version": "other"}, {"price_period": None}):
        with pytest.raises(ValueError):
            contrast(study, values, original.model_copy(update=changes))
