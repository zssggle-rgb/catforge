"""PR-06 respects one channel, one price band, membership and the same stated use condition."""

import asyncio
from dataclasses import replace

import pytest
from jsonschema import validate

from catforge_gtm.benchmark import ProductBenchmark, read_product_benchmarks
from catforge_gtm.catalog import Material, Selector, Weekly, canonical_hash
from catforge_gtm.categories import RoutingError
from catforge_gtm.cli import PROFILE, application
from catforge_gtm.conditions import Dimension
from catforge_gtm.profile import DemandData, ProfileData, PurchaseDecisionData
from catforge_gtm.retail import MarketBands, WeeklyEdition
from catforge_gtm.semantic import Membership, Profile
from test_market import bundle, snap
from test_transport import client

TARGET = Selector(role="own", value="A")


@pytest.fixture
def cohort(snap):
    basis = MarketBands(facts=snap.scope.fact_manifest_hash, battle=snap.knowledge.versions["battlefield"].manifest_sha256,
                        summary_sha256="a"*64, config_sha256="b"*64, period="26W47", channels=["平台"],
                        cuts={"厨房": [1000]}, labels={"厨房": ["低于1000", "1000及以上"]})
    weekly = WeeklyEdition(version="1"*64, weeks=["26W47"], release_sha256="2"*64,
                           weekly_sha256="3"*64, input_sha256="4"*64)
    allowed = snap.catalog.grant.own | snap.catalog.grant.competitors
    snap.catalog.retail = {
        sku: (Weekly(sku=sku, quantity=1, amount=1000, week="26W47", channel="平台",
                     source="reviewed", evidence_id="price-" + sku),) for sku in allowed}

    # T2's scenario reader takes a verified question path and checks the measurement
    # against its cited manufacturer excerpt. Non-graph peers may lack any such path.
    template = snap.knowledge.profiles["A"].questions[0]
    for sku, size in zip(sorted(allowed), (59, 62, 62, 59, 58)):
        p = snap.knowledge.profiles.setdefault(sku, Profile())
        if not p.memberships:
            p.memberships.append(Membership(sku=sku, market="厨房", node="market:base", basis="reviewed"))
        title = f"{size}cm宽度"
        path = template.paths[0].model_copy(update={"response": title, "quote": title})
        base = p.questions[0] if p.questions else template
        p.questions[:] = [base.model_copy(update={"paths": (path,)})]
        snap.catalog.materials[sku] = (*snap.catalog.materials.get(sku, ()),
            Material(kind="parameter", evidence_id=f"cooling-{sku}", source="sample",
                     label="refrigeration", value={"A": "风冷", "B": "直冷", "X": "-"}.get(sku)))
    snap.knowledge.parameters["refrigeration"] = dict(label="制冷方式", status="已确认")
    return replace(snap, market_bands=basis, weekly_edition=weekly)


def _read(snapshot, maximum=600):
    condition = Dimension(metric="body_width", maximum=maximum, unit="mm")
    return read_product_benchmarks(snapshot, [TARGET], channel="平台", conditions=(condition,))["A"]


def test_reference_set_uses_one_band_and_registered_configuration_never_ranks(cohort):
    same = _read(cohort)
    assert same.model_dump_json() == ProductBenchmark.model_validate_json(same.model_dump_json()).model_dump_json()
    assert same.definition.product.sku == "A"
    assert len(same.peers) == 4 and "C" not in [p.sku for p in same.peers]
    assert same.market.band == "1000及以上"
    cap, = same.capabilities
    assert (cap.passed, cap.failed, cap.unknown, cap.status, cap.benchmark) == (2, 2, 0, "not_comparable", None)
    assert cap.target.excess == -10
    config = next(r for r in same.configurations if r.field == "refrigeration")
    assert config.status == "descriptive" and config.peer_counts == {"直冷": 1}
    assert config.unknown_peers == 3

    for sku in ("X", "B"):
        p = cohort.knowledge.profiles[sku]
        q = p.questions[0]
        p.questions[0] = q.model_copy(update={"paths": (q.paths[0].model_copy(
            update={"response": "64cm宽度", "quote": "64cm宽度"}),)})
    out_of_band = cohort.catalog.retail["Y"][0]
    cohort.catalog.retail["Y"] = (out_of_band.model_copy(update={"amount": out_of_band.amount - 1}),)
    result = _read(cohort)
    assert len(result.peers) == 3 and "Y" not in [p.sku for p in result.peers]
    assert result.capabilities[0].status == "leading"
    assert all(peer.check.observations[0].evidence_ids for peer in result.capabilities[0].peer_checks)
    assert _read(cohort, maximum=650).capabilities[0].status == "comparable"
    assert _read(cohort, maximum=500).capabilities[0].status == "comparable"

    p = cohort.knowledge.profiles["A"]
    q = p.questions[0]
    p.questions[0] = q.model_copy(update={"paths": (q.paths[0].model_copy(
        update={"response": "70cm宽度", "quote": "70cm宽度"}),)})
    assert _read(cohort, maximum=650).capabilities[0].status == "lagging"


def test_missing_and_invalid_selection(cohort):
    p = cohort.knowledge.profiles["X"]
    p.questions[0] = p.questions[0].model_copy(update={"paths": ()})
    cohort.catalog.retail.pop("B")
    result = _read(cohort)
    row, = result.capabilities
    assert result.same_market_without_band == 1 and (row.unknown, row.status) == (1, "insufficient")
    cohort.catalog.retail.pop("A")
    result = _read(cohort)
    assert result.status == "unavailable" and not result.peers and result.market.price_cny is None
    assert result.capabilities[0].status == "not_comparable"
    for args in (dict(channel="其他"), dict(channel="平台", version="stale")):
        with pytest.raises(RoutingError):
            read_product_benchmarks(cohort, [TARGET], **args)


def test_sdk_variant_reuses_profile_tool(cohort):
    async def run():
        async with client(application(cohort, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == PROFILE.name)
            args = dict(sku="A", profile_type="product_benchmark", channel="平台", conditions=[
                dict(metric="body_width", maximum=600, unit="mm")])
            validate(args, tool.inputSchema)
            result = await session.call_tool(tool.name, args)
            assert not result.isError, result.content
            data = result.structuredContent
            validate(data, tool.outputSchema)
            assert data["benchmark"]["market"]["sku"] == "A"
            assert "同档参考 4 款" in result.content[0].text
            follow = dict(analysis_id=data["analysis_id"], question=data["follow_ups"][0]["question"])
            changed = await session.call_tool(tool.name, {**args, "version": data["version"], "follow_up": follow,
                "conditions": [dict(metric="body_width", maximum=650, unit="mm")]})
            assert changed.isError and not changed.structuredContent
            for changes in (dict(channel=None), dict(conditions=args["conditions"] * 2), dict(category_code="TV")):
                rejected = await session.call_tool(tool.name, args | changes)
                assert rejected.isError and not rejected.structuredContent
            old = await session.call_tool(tool.name, {"sku": "A"})
            assert old.structuredContent["definition"]["question_id"] == "PR-05"
    asyncio.run(run())


def test_existing_profile_receipts_retain_their_analysis_signature(snap):
    async def run():
        async with client(application(snap, "fixture")) as session:
            for kind, model in (("product_definition", ProfileData), ("consumer_demand", DemandData),
                                ("purchase_decision", PurchaseDecisionData)):
                args = {"sku": "A", "profile_type": kind}
                result = await session.call_tool(PROFILE.name, args)
                assert not result.isError, result.content
                report = result.structuredContent
                # Existing clients signed these request keys before the benchmark profile
                # added any installation limits or channel selection.
                legacy_id = canonical_hash([
                    "suggestions-v1", model.__name__, {key: report[key] for key in model.model_fields},
                    args | {"category_code": "REFRIGERATOR", "displayed_summary": None},
                    report["report"], report["follow_ups"], report["provenance"]["evidence"],
                ])
                assert report["analysis_id"] == legacy_id
                follow_up = {"analysis_id": legacy_id, "question": report["follow_ups"][0]["question"]}
                reply = await session.call_tool(PROFILE.name, args | {"version": report["version"], "follow_up": follow_up})
                assert not reply.isError, reply.content
                assert reply.structuredContent["reply"] == report["follow_ups"][0]
    asyncio.run(run())
