from types import SimpleNamespace

import pytest

from catforge_gtm.catalog import Catalog, Grant, Product
from catforge_gtm.categories import query_access
from catforge_gtm.category_pack import _query_catalog
from catforge_gtm.category_reports import _published_order
from catforge_gtm.release import Snapshot


def test_competitor_board_keeps_own_filter_and_authorisation():
    grant = Grant(own={"A"}, competitors={"B", "C", "D"}, evidence=True)
    request = SimpleNamespace(own=None, own_skus=None, view="rankings", top_n=3)
    pack = SimpleNamespace(board_digest="signed", cards={}, market_tracking={
        "B": {k: dict(rank=i) for i, k in enumerate("CADX", 1)}})
    assert _published_order(pack, grant, request, "B", ["A"]) == list("CAD")
    request.top_n = 5
    assert _published_order(pack, grant, request, "B", ["A"]) == list("CAD")
    request.own_skus = ["A"]
    assert _published_order(pack, grant, request, "B", ["A"]) == ["A"]


def test_pinned_members_separate_from_profile_grant():
    catalog = Catalog(Grant(own={"A"}, evidence=True), {"A": Product(sku="A", model="a", node="a")})
    member = dict(model="b", brand="乙", own=False, in_pool=True, evidence="a"*64, weekly=[])
    update = dict(query_members={"B": member}, approval="c"*64, tracking=dict(main={"B": []}))
    assert _query_catalog(catalog, {}, []) is catalog
    extra = _query_catalog(catalog, update, [])
    snap = Snapshot(None, "version", catalog, None, None, category_pack=SimpleNamespace(query_catalog=extra))
    selected = query_access({"TV": snap})["TV"]
    assert selected.catalog.grant.competitors == {"B"} and selected.catalog.retail["B"] == ()
    assert not snap.catalog.grant.competitors and "B" not in catalog.products
    for modified in (dict(query_members={"A": member}), dict(approval=None),
                     dict(query_members={"B": dict(member, in_pool=False)})):
        with pytest.raises(ValueError):
            _query_catalog(catalog, update | modified, [])
    weekly = dict(sku="B", week="26W49", channel="test", quantity="22", amount="55",
                  source="source", evidence_id="id")
    member["weekly"].append(weekly)
    assert _query_catalog(catalog, update, ["26W49"]).retail["B"][0].quantity == 22
    for row in (weekly, dict(weekly, week="26W48"), dict(weekly, sku="X")):
        member["weekly"] = [weekly, row]
        with pytest.raises(ValueError):
            _query_catalog(catalog, update, ["26W49"])
