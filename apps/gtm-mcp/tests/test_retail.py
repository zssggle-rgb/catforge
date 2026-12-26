import hashlib
import json
from dataclasses import replace
from decimal import Decimal

import pytest

from catforge_gtm.catalog import ProductScope, Weekly
from catforge_gtm.observations import Observations, Review, Selection
from catforge_gtm.release import load_release
from catforge_gtm.retail import MetricWeekly, compare_series, monday, series
from catforge_gtm.sample import sample
from test_release import release


def test_expert_additions_need_pinned_roster_and_role():
    stamp = "3" * 64
    edition = dict(version=stamp, weeks=["26W51"], input_sha256=stamp, weekly_sha256=stamp, release_sha256=stamp)
    claim = dict(slot=4, title="保温", description="断电保冷", tag=None, row_id=10, period="2026-11",
                 evidence_id=stamp)
    rows = [dict(model_code=sku, brand_name="B", model_name=sku, own=own, in_pool=not own,
                 claims=[claim]) for sku, own in (("new", True), ("other", False))]
    batch = MetricWeekly(edition=edition, nodes=[], roster=rows, pool_pairs=[])
    additions = frozenset({"new", "other"})
    assert set(batch.supplemental(frozenset(), expert=additions)) == additions
    with pytest.raises(ValueError):
        batch.supplemental(frozenset())
    with pytest.raises(ValueError):
        batch.supplemental(frozenset(), expert=additions | {"absent"})
    rows[1]["in_pool"] = False
    outside = MetricWeekly(edition=edition, nodes=[], roster=rows, pool_pairs=[])
    with pytest.raises(ValueError):
        outside.supplemental(frozenset(), expert=additions)


def period(sku, w, q, a, c="专业"):
    return Weekly(sku=sku, week=w, channel=c, quantity=q, amount=a, source="test",
                  evidence_id=f"{sku}-{w}-{c}")


def extra(snapshot, **data):
    scope = ProductScope(**snapshot.scope.model_dump(include=set(ProductScope.model_fields)))
    windows = {k: dict(start="2025-12-29" if k == "weekly" else "2026-01-01", end="2026-12-31")
               for k in data}
    obs = Observations(scope=scope, windows=windows, **data)
    obs.bind(snapshot.catalog, snapshot.scope)
    return replace(snapshot, observations=obs)


def test_gap_zero_and_same_channel():
    snapshot = sample()
    snapshot.catalog.retail.clear()
    snap = extra(snapshot, weekly=[
        period("A", "26W47", 2, 100), period("A", "26W47", 1, 110, "平台"),
        period("A", "26W48", 0, 0), period("A", "26W50", 4, None),
        period("X", "26W47", 3, 99), period("X", "26W48", 1, 3)])
    own = series(snap, "A")
    assert own.totals[0].average_cny == 70
    assert own.totals[1].missing_channels == ("平台",) and own.totals[1].units is None
    a, b, c = series(snap, "A", "专业").totals
    assert b.units == 0 and b.average_cny is None and b.change_units == -2
    assert b.growth_rate == -100 and c.growth_rate is None
    assert own.totals[1].growth_rate is None
    assert c.units == 4 and c.revenue is None and c.change_units is None
    rows = compare_series(own, series(snap, "X"))
    assert len(rows) == 2 and rows[0].other_minus_own_cny == -17
    assert rows[0].own_minus_other_units == -1 and rows[1].other_minus_own_cny is None
    with pytest.raises(ValueError):
        monday("26W54")
    with pytest.raises(ValueError):
        extra(snap, weekly=[period("A", "2026W47", 2, 20)])
    with pytest.raises(PermissionError):
        extra(sample(), weekly=[period("unlisted", "26W47", 2, 20)])


def test_growth_requires_adjacent_complete_base():
    from catforge_gtm.products import PerformanceRequest, performance
    snap = sample()
    snap.catalog.retail["A"] = tuple(period("A", week, q, None) for week, q in zip(
        ("26W53", "27W01", "27W02", "27W03", "27W04", "27W05", "27W07", "27W08", "27W09"),
        (32, 33, 33, None, 9, 6, 6, 0, 1)))
    report = performance(snap, PerformanceRequest(own="A"))
    points = report.own.retail.totals
    assert [p.growth_rate for p in points] == [
        None, Decimal("3.13"), 0, None, None, Decimal("-33.33"), None, -100, None]
    assert points[1].previous_evidence_ids == points[0].evidence_ids
    assert not points[6].previous_evidence_ids
    assert points[-1].change_units == 1 and "前周为零，不计算增长率" in report.text()


def test_total_growth_uses_total_units():
    snap = sample()
    snap.catalog.retail["A"] = tuple(period("A", week, q, None, channel)
                                    for week, quantities in (("26W01", (1, 9)), ("26W02", (2, 9)))
                                    for channel, q in zip(("a", "b"), quantities))
    s = series(snap, "A")
    assert s.totals[-1].growth_rate == 10
    assert s.channels["a"][-1].growth_rate == 100 and s.channels["b"][-1].growth_rate == 0


def test_release_observations_digest(release):
    snap = extra(load_release(release), weekly=[period("A", "26W47", 3, 10)])
    raw = snap.observations.model_dump_json().encode()
    path = release.parent / "observations.json"
    path.write_bytes(raw)
    original = json.loads(release.read_bytes())
    original.update(observations_sha256=hashlib.sha256(raw).hexdigest())
    release.write_text(json.dumps(original))
    check = load_release(release)
    assert series(check, "A").totals[0].average_cny == Decimal("3.33")
    path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="摘要"):
        load_release(release)


def review(i, **kwargs):
    return Review(**dict(dict(sku="A", event="a", topic="取放", phase="experience",
                              stance="support", evidence_id=str(i), day="2026-12-03",
                              source="fixture", excerpt="开门顺畅", quote="顺畅", offset=2,
                              confidence="verified"), **kwargs))


def test_feedback_event_and_quoted_prices():
    with pytest.raises(ValueError):
        review(1, offset=1)
    choice = Selection(event="first", own="A", competitor="X", evidence_id="c", source="fixture",
                       quote="样例-冰箱-A 比样例-冰箱-X 贵，因为取放方便选样例-冰箱-A", day="2026-12-02",
                       choice_quote="选样例-冰箱-A",
                       chosen="A", reason="取放方便", own_cny=3200, competitor_cny=3000,
                       comparable=True, terms_evidence="same", stated_delta=100)
    snap = extra(sample(), reviews=[review(1), review(2), review(3, stance="counter", excerpt="装满卡顿", quote="卡顿"),
                                    review(4, event="b", confidence="uncertain"), review(5, phase="reason")],
                 selections=[choice])
    a, b = snap.observations.feedback("A")
    assert a.mixed == a.denominator == a.unknown == 1 and a.support == a.counter == 0
    assert b.support == b.denominator == 1
    assert not snap.observations.feedback("X")
    event, = snap.observations.choices("A", "X")
    assert event.chosen_minus_other == 200 and event.conflict
    with pytest.raises(ValueError):
        extra(sample(), selections=[choice, choice])
    with pytest.raises(ValueError):
        extra(sample(), selections=[choice.model_copy(update={"quote": "提过别的机型"})])
    with pytest.raises(ValueError):
        extra(sample(), selections=[choice.model_copy(update={"quote": "选样例-冰箱-A和样例-冰箱-XZ"})])
    with pytest.raises(ValueError):
        extra(sample(), selections=[choice.model_copy(update={"choice_quote": "样例-冰箱-X"})])
    with pytest.raises(ValueError, match="时间窗口|授权窗口"):
        extra(sample(), weekly=[period("A", "27W10", 2, 10)])


def test_waiting_claim_not_negative():
    data = extra(sample(), reviews=[review(1, phase="reason"), review(2, phase="reason", topic="噪声",
                                                                     event="b", confidence="uncertain")])
    from catforge_gtm.products import PerformanceRequest, performance
    report = performance(data, PerformanceRequest(own="A"))
    assert not any("噪声" in x.detail for x in report.report.findings)
    assert "用户原声覆盖不足" not in report.text()
    assert report.status == "ok" and not report.gaps
    assert any(x.label == "用户原声" for x in report.report.findings)


def test_repeated_sources():
    fields = period("A", "26W47", 2, 20).model_dump()
    fields["content_sha256_counts"] = {"1" * 64: 2}
    assert Weekly(**fields).content_sha256_counts["1" * 64] == 2
    with pytest.raises(ValueError):
        Weekly(**{**fields, "content_sha256_counts": {"1" * 64: 0}})
