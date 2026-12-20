"""Joint question, synthetic receipts only. The isolated full graph has a separate acceptance pass."""

from dataclasses import replace
from decimal import Decimal

import pytest

from catforge_gtm.consumer_map_report import ConsumerMapRequest, consumer_map_handler
from catforge_gtm.demand_coverage import project_coverage
from catforge_gtm.demand_coverage_report import collect_coverage_pages
from test_layout_findings import bundle, change, linked, maps, sized, snap, valued  # noqa: F401

ARGS = dict(category_code="REFRIGERATOR", view="demand_coverage", weeks=1, limit=5)


@pytest.fixture
def paired_layout(linked):
    left, right = (linked.knowledge.profiles[s] for s in ("A", "X"))
    for k in ("U1", "S"):
        right.definitions[k] = left.definitions[k]
    for edge in left.relations:
        if edge.name == "使用场景":
            right.relations.append(edge.model_copy(update={"source": right.questions[0].node}))
        elif edge.name == "归入通用场景":
            right.relations.append(edge)
    return linked


def query(snapshot, **kwargs):
    return consumer_map_handler({"REFRIGERATOR": snapshot})(ConsumerMapRequest(**(ARGS | kwargs)))


def test_full_channel_first_role_sets_overlap_and_ties(paired_layout):
    report = query(paired_layout)
    page = report.consumer_map
    assert page.total == 3 and len(page.roster) == 5
    other, retail = page.channels
    assert other.associated.current.revenue == 140 and not other.bands_available
    assert other.associated.current.revenue_cells == 1 and other.associated.current.expected_cells == 2
    assert retail.associated.current.revenue == 800 and retail.associated.current.units == 7
    assert retail.unclassified.skus == ("B", "Y", "Z") and retail.assigned["A"] == "高"
    first, second, third = page.groups
    assert first.need == "task:b" and first.sales[1].own.current.revenue == 300
    assert first.sales[1].reference.current.revenue == 500 and first.sales[1].unanswered.skus == ()
    assert first.sales[1].complete.skus == ("A", "X")
    assert first.sales[1].removed == "X" and first.sales[1].remaining.skus == ("A",)
    assert any(b.status == "covered" for b in first.sales[1].bands)
    assert all(b.partial == ("A",) and not b.investigate for b in second.sales[1].bands)
    assert retail.reference_only in (second.key, third.key) and retail.positive == 3
    assert retail.overlap.shared.skus == retail.overlap.same_question_skus == ("X",)
    assert retail.overlap.union.skus == ("A", "X")
    assert second.sales[1].increment.rank == third.sales[1].increment.rank == 2
    assert second.sales[1].increment.additional_skus == third.sales[1].increment.additional_skus == ()
    assert retail.tied_totals[0].additional_skus == ()
    assert other.tied_totals[0].additional_skus == ("A", "X")
    assert len(report.follow_ups) == 3 and "成交依赖单款" in report.follow_ups[-1].answer


def test_missing_scene_not_borrowed_and_unknown_supply(linked):
    page = query(linked, channel="电商").consumer_map
    one, = page.groups
    assert one.sales[0].associated.skus == ("A",) and one.sales[0].reference.skus == ()
    assert page.missing["缺客群、场景或唯一适用关系"][0].sku == "X"
    linked.knowledge.versions.pop("claim")
    result = query(linked)
    assert not result.consumer_map.value_evidence and "缺同版产品价值" in result.gaps[0]
    assert result.consumer_map.groups[0].sales[0].unanswered.skus == ("A",)


def test_no_cross_standard_or_cartesian_product(linked):
    product, index, consumer = maps(linked)
    profile = consumer.members["A"]
    q = profile.needs[0]
    criterion = q.criteria[0]
    response = criterion.responses[0]

    def alter(**kwargs):
        member = profile.model_copy(update={"needs": (q.model_copy(update=kwargs),)})
        demand = consumer.model_copy(update={"members": consumer.members | {"A": member}})
        return project_coverage(linked, product, index, demand)

    restricted = criterion.model_copy(update={"local_audiences": {"other": "另一个客群"}})
    no_proof = response.model_copy(update={"quotes": ()})
    unknown = criterion.model_copy(update={"node": "eligible", "responses": (no_proof,)})
    result = alter(criteria=(restricted, unknown))
    path, = result.groups[0].paths
    assert path.criterion == "eligible" and not path.proofs
    assert result.groups[0].sales[1].unanswered.skus == ("A",)
    other = q.audiences[0].model_copy(update={"local": "other", "tags": (
        q.audiences[0].tags[0].model_copy(update={"code": "other"}),)})
    second = q.scenes[0].model_copy(update={"node": "extra", "tags": (
        q.scenes[0].tags[0].model_copy(update={"code": "winter"}),)})
    general = criterion.model_copy(update={"local_audiences": {}})
    assert not alter(audiences=(*q.audiences, other), scenes=(*q.scenes, second), criteria=(general,)).groups
    assert not alter(criteria=(restricted,)).groups
    with pytest.raises(ValueError):
        project_coverage(linked, product.model_copy(update={"version": "stale"}), index, consumer)
    member, *rest = product.members
    bad = member.model_copy(update={"role": "competitor"})
    with pytest.raises(ValueError):
        project_coverage(linked, product.model_copy(update={"members": (bad, *rest)}), index, consumer)


def test_unbanded_multiperiod_and_zero_vs_unknown(paired_layout):
    snap = replace(paired_layout, market_bands=None)
    change(snap, "X", amount=None)
    report = query(snap, channel="电商")
    assert "未分档" in report.text()
    channel, = report.consumer_map.channels
    assert not channel.priority and not channel.assigned and channel.units_only == 2
    assert channel.associated.current.revenue == 300 and channel.associated.current.units == 7
    assert channel.associated.current.revenue_cells == 1 and channel.associated.current.units_cells == 2
    assert not any(g.sales[0].bands for g in report.consumer_map.groups)
    change(snap, "X", amount=Decimal(0), quantity=Decimal(0))
    two = query(paired_layout, weeks=2, channel="电商")
    assert "一个业务周" in two.gaps[0] and not two.consumer_map.channels[0].bands_available
    assert two.consumer_map.groups[0].sales[0].reference.current.revenue == 0
    assert two.consumer_map.channels[0].associated.current.revenue == 460
    assert two.consumer_map.channels[0].units_only == 0


def test_pages_do_not_recompute_or_change_scope(paired_layout, monkeypatch):
    from catforge_gtm import consumer_map_report as module
    original, calls = module.read_coverage, []

    def counted(*args):
        calls.append(args[2:])
        return original(*args)

    monkeypatch.setattr(module, "read_coverage", counted)
    fetch = consumer_map_handler({"REFRIGERATOR": paired_layout})
    q = ConsumerMapRequest(**(ARGS | {"limit": 1}))
    first = fetch(q)
    rows = collect_coverage_pages(first, q, fetch, limit=2)
    assert len(rows) == 3 and len(calls) == 1 and first.consumer_map.total == 3
    for fn in (lambda _: first, lambda x: fetch(x.model_copy(update={"offset": 2})),
               lambda x: fetch(x.model_copy(update={"channel": "电商"})),
               lambda x: fetch(x).model_copy(update={"analysis_id": "changed"})):
        with pytest.raises(ValueError):
            collect_coverage_pages(first, q, fn)
    for bad in ({"version": "old"}, {"channel": "未发布"}, {"offset": 1}, {"layout_insights": True},
                {"section": "members"}, {"group": "task:b"}, {"compare_week": "26W01"}, {"rank_dimension": "scene"}):
        with pytest.raises(ValueError):
            fetch(ConsumerMapRequest(**(ARGS | bad)))
