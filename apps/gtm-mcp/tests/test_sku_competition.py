import asyncio

import pytest

from catforge_gtm.category_pack import configured
from catforge_gtm.public_api import public_application
from catforge_gtm.public_contract import Competition
from catforge_gtm.public_legacy import IMPACT
from catforge_gtm.sku_competition import select, study
from test_categories import samples
from test_category_pack import CODE, _pack
from test_product_diagnosis import with_history
from test_public_api import ask, session


@pytest.fixture
def bound(tmp_path, monkeypatch):
    group = samples()
    group[CODE] = with_history(group[CODE])
    _pack(tmp_path, group[CODE], monkeypatch, anchored=True, scoped=True)
    return configured(group)[CODE]


def test_ledger_and_asymmetric_eligibility(bound):
    x = study(bound, "A", ["X"], "电商")
    assert x == study(bound, "A", ["X"], "电商")
    assert select(bound, "A", (), 5) == ("X",)
    role, = x.competitor_roles
    assert role.forward[0].state == "具备"
    assert not role.reverse
    assert role.primary == "价格压力对手"
    own, peer = x.price_volume_analysis.trades
    assert own.current == 32 and peer.current == 38
    assert str(peer.price) == "103.68"
    assert str(peer.gap) == "6.32"
    assert peer.pressure == "watch"
    assert x.price_volume_analysis.scenarios[0].minimum_units == 34
    assert x.price_volume_analysis.samples[0].count == 3
    assert x.selling_point_analysis.common == ("与橱柜齐平",)
    assert all(p.sku in {"A", "X"} for p in x.evidence_index.values())


@pytest.mark.parametrize("peers", [("A",), ("B",), ("X", "X"), ("peer-0",), ("wrong",)])
def test_no_grant_expansion(bound, peers):
    with pytest.raises(ValueError):
        study(bound, "A", peers, "电商")


def test_missing_is_neither_zero_nor_negative_signal(bound):
    bound.catalog.retail["X"] = bound.catalog.retail["X"][:-1]
    x = study(bound, "A", (), "电商")
    t = x.price_volume_analysis.trades[1]
    assert t.missing == ("26W08",)
    assert t.pressure == "unavailable"
    assert t.current is None and t.gap is None and t.peak_excluded is None
    assert x.price_volume_analysis.peer_units is None
    assert x.selling_point_analysis.values[0].covered_pct is None
    assert x.price_volume_analysis.samples[0].count == 2


def test_http_brief_full_locked_replay_and_rejection(bound):
    async def run():
        app = public_application({CODE: bound}, "fixture")
        async with app.router.lifespan_context(app):
            async with session(app, "1.3") as (client, _, _):
                params = dict(own="A", view="sku_report", channel="电商", category_code=CODE)
                brief = await ask(client, IMPACT, **params)
                assert "价格" in brief["summary"] and "覆盖" not in brief["summary"]
                assert "sku_report" not in brief["data"]
                locked = dict(analysis_id=brief["analysis_id"], version=brief["version"])
                full = await ask(client, IMPACT, **params, **locked, detail="full")
                assert full["analysis_id"] == brief["analysis_id"]
                assert len(full["report"]["sections"]) == 8
                report = full["data"]["sku_report"]
                assert report["business"]["method"] == "sku-business-v2"
                assert report["business"]["review"] is None and full["status"] == "partial"
                assert report["selection"] == "自动" and report["alerts"]
                assert report["competitor_roles"][0]["direct"] == 1
                assert (await ask(client, IMPACT, **params, **locked, peer_skus=["X"]))["status"] == "stale_analysis"
                assert (await ask(client, IMPACT, **params, peer_skus=["peer-0"]))["status"] == "unavailable"
    asyncio.run(run())


def test_contract_requires_single_channel_and_distinct_peers():
    for args in (dict(view="sku_report"), dict(peer_skus=["X"]),
                 dict(view="sku_report", channel="电商", peer_skus=["X", "X"])):
        with pytest.raises(ValueError):
            Competition(own="A", **args)


def test_offline_recount_including_missing_history(bound):
    from ops.verify_sku_reports import replay
    bound.catalog.retail.pop("A")
    results = {row["sku"]: row for row in replay(bound)}
    assert results["A"]["status"] == "partial"
    assert results["A"]["own_weeks"] == 0
    assert results["A"]["missing"]
    assert results["A"]["claims"] > 0


def test_http_scoped_profile_and_business_reuse(bound, tmp_path, monkeypatch):
    from catforge_gtm.public_legacy import SINGLE
    from test_competition_graph import pin, release_fixture

    pin(release_fixture(tmp_path, monkeypatch, bound), tmp_path, monkeypatch)

    async def run():
        app = public_application({CODE: bound}, "fixture")
        async with app.router.lifespan_context(app):
            async with session(app, "1.3") as (client, _, _):
                args = dict(own="A", channel="电商", category_code=CODE)
                params = dict(**args, view="competition_profile")
                brief = await ask(client, IMPACT, **params)
                assert brief["status"] == "ok" and "competition_profile" not in brief["data"]
                lock = dict(analysis_id=brief["analysis_id"], version=brief["version"])
                full = await ask(client, IMPACT, **params, **lock, detail="full")
                assert len(full["report"]["sections"]) == 6
                assert full["data"]["competition_profile"]["context"]["primary"] == "X"
                stale = await ask(client, IMPACT, **params, **lock, question_id="CS-01")
                assert stale["status"] == "stale_analysis"
                single = await ask(client, SINGLE, **args, view="overview", detail="full")
                assert single["data"]["competition_profile"]["question"] == "PR-05"
                monkeypatch.delenv("CATFORGE_COMPETITION_INDEX")
                monkeypatch.delenv("CATFORGE_COMPETITION_INDEX_SHA256")
                assert (await ask(client, IMPACT, **params, **lock))["status"] == "stale_analysis"
                assert (await ask(client, IMPACT, **params))["status"] == "unavailable"
    asyncio.run(run())
