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
from catforge_gtm.catalog import Material, Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.competitor_layout import rank_brand_layouts
from catforge_gtm.competitor_profile import (AudienceEvidence, AudienceGroup, competitor_profile_report,
                                           read_competitor_profile)
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.market_size_report import OperatingInput, SizingRequest, get_market_size
from test_product_value import bundle, sized, snap, valued
from test_transport import client


@pytest.fixture
def mixed(valued):
    for sku in ("A", "B", "X", "Z"):
        product = valued.catalog.products[sku]
        valued.catalog.products[sku] = product.model_copy(update={"brand": "甲甲"})
    return valued


def query(**extra):
    return dict(category_code="REFRIGERATOR", brand="甲甲", view="competitor_profile") | extra


def report(snapshot, **extra):
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**query(**extra)))


def rows(snapshot, sku, amount, quantity, channel="电商", week="26W03"):
    snapshot.catalog.retail[sku] = (Weekly(sku=sku, week=week, channel=channel, quantity=quantity, amount=amount,
                                          source="test", evidence_id=f"{sku}:{week}:{channel}"),)


def test_multiweek_boundary_unknown_and_shared_fields(mixed):
    d = report(mixed, weeks=2)
    assert d.layout_version == "1.1" and d.method_version == "1.0"
    other, main = d.layout_comparison.channels
    assert other.channel == "另渠道" and other.leaders == ("X",)
    assert not other.bands and other.unpriced_revenue == 140
    assert other.overlapping_skus == ("X",) and other.field_ranking.first == (0, 1)
    assert all(g.skus == ("X",) and g.revenue == 140 and g.share_pct == 100 for g in other.fields)
    assert other.removals[0].remaining_revenue is None and not other.removals[0].fields.first
    assert main.channel == "电商" and main.complete_skus == ("A",)
    assert main.positive_skus == ("A", "B") and main.reported_skus == ("A", "B", "X")
    assert main.unpriced_skus == ("X", "Z") and main.unpriced_revenue == 0
    low, high = main.bands
    assert low.revenue == Decimal("259.999") and high.revenue == 300
    assert low.skus == ("A", "B") and high.skus == ("A",)
    assert main.band_ranking.first == (1,) and main.band_ranking.second == (0,)
    assert main.removals[0].bands.first == (0,) and main.removals[0].bands.first_pct == 100
    assert main.removals[0].remaining_revenue == Decimal("99.999")
    assert not main.field_ranking.first
    assert "首位变化" in d.follow_ups[1].answer and "系列" in d.follow_ups[2].answer
    assert "我品2款、竞品2款" in d.report.findings[2].detail
    assert len(d.layout_comparison.value_only) == 3 and not d.layout_comparison.shared
    scoped = report(mixed, market="厨房", channel="电商")
    assert len(scoped.members) == 3 and len(scoped.layouts) == 1
    assert scoped.layout_comparison.channels[0].bands[0].revenue == Decimal("99.999")


def test_brand_winner_outside_band_and_tied_models(mixed):
    rows(mixed, "A", 90, 1)
    rows(mixed, "B", 90, 1)
    rows(mixed, "X", 150, 1)
    channel, = report(mixed, channel="电商").layout_comparison.channels
    assert channel.leaders == ("X",)
    assert channel.bands[0].leaders == ("A", "B")
    assert [t.sku for t in channel.removals] == ["A", "B", "X"]
    for trial in channel.removals[:2]:
        assert not trial.brand_leader and trial.leading_bands == (0,) and trial.remaining_revenue == 240
        assert trial.bands.first == (1,) and trial.bands.first_pct == Decimal("62.5")
        assert trial.bands.lead_pp == 25
    assert channel.removals[-1].bands.first == (0,) and not channel.removals[-1].fields.first
    rows(mixed, "X", 180, 1)
    tied = report(mixed, channel="电商").layout_comparison.channels[0]
    assert tied.band_ranking.first == (0, 1) and tied.band_ranking.lead_pp == 0
    rows(mixed, "B", 180, 2)
    assert report(mixed, channel="电商").layout_comparison.channels[0].leaders == ("B", "X")


def test_unknown_and_zero_are_distinct(mixed):
    for sku in ("A", "B", "X"):
        rows(mixed, sku, None, None)
    missing = report(mixed, channel="电商")
    assert missing.layouts[0].totals.current.revenue is None
    assert "销额未知" in missing.report.findings[0].detail
    rows(mixed, "X", 0, 0)
    empty = report(mixed, channel="电商")
    assert empty.layouts[0].totals.current.revenue == 0
    c, = empty.layout_comparison.channels
    assert c.reported_skus == ("X",) and not c.positive_skus
    assert not c.field_ranking.first and not c.removals and not c.bands
    assert c.fields[0].share_pct is None and c.fields[0].revenue == 0
    rows(mixed, "A", 100, 1)
    limited = report(replace(mixed, market_bands=None), channel="电商")
    assert limited.layout_comparison.price_period is None and not limited.layout_comparison.channels[0].bands
    assert "价带重点待核" in limited.report.findings[0].detail


def test_shared_question_and_series_evidence(mixed):
    def series(value):
        return Material(kind="parameter", label="product_series", value=value, source="test", evidence_id=value)
    mixed.catalog.materials["X"] += (series("系列甲"),)
    mixed.catalog.materials["A"] += (series("系列乙"), series("系列丙"))
    selection = SizingFilter()
    study = read_market_study(mixed)
    data = read_competitor_profile(mixed, study, selection, brand="甲甲")
    assert data.series_status == "partial" and data.series_groups[0].series == "系列甲"
    assert "A" in data.series_unknown_skus
    x = next(m for m in data.members if m.market.sku == "X")
    question = x.market.fields[0].questions[0].node

    def paired(node, ids=("fixture",)):
        evidence = AudienceEvidence(sku="X", question_node=node, evidence_ids=ids)
        group = AudienceGroup(code="A1", name="家庭", skus=("X",), evidence=(evidence,))
        return data.model_copy(update={"audience_groups": (group,), "no_common_audience_skus": ("A", "B", "Z")})

    match = rank_brand_layouts(paired(question), study)
    assert match.both_skus == ("X",) and len(match.shared) == 4
    assert {g.field for g in match.shared} == {"M1", "M2"}
    assert not rank_brand_layouts(paired("wrong"), study).shared
    assert not rank_brand_layouts(paired(question, ()), study).shared
    assert "同题证据" in competitor_profile_report(paired(question), OperatingInput(**query()), study).report.findings[2].detail
    assert competitor_profile_report(data, OperatingInput(**query())).layout_version is None
    for patch in (dict(members=data.members[:-1]), dict(version="old"), dict(members=data.members * 2)):
        with pytest.raises(ValueError):
            rank_brand_layouts(data.model_copy(update=patch), study)
    with pytest.raises(ValueError):
        rank_brand_layouts(data, study.model_copy(update={"observations": study.observations * 2}))
    with pytest.raises((RoutingError, ValueError)):
        read_competitor_profile(mixed, study, SizingFilter(weeks=2), brand="甲甲")
    with pytest.raises((RoutingError, ValueError)):
        report(mixed, brand="不存在")
