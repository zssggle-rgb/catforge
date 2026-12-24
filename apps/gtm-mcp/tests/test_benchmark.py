"""PR-06 respects one channel, one price band, membership and the same stated use condition."""

import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm.benchmark import NoBandTable, PeerCheck, ProductBenchmark, _capability, read_product_benchmarks
from catforge_gtm.benchmark_report import coverage_note
from catforge_gtm.catalog import Material, Selector, Weekly, canonical_hash
from catforge_gtm.categories import RoutingError
from catforge_gtm.cli import PROFILE, application
from catforge_gtm.conditions import Check, Dimension
from catforge_gtm.market import MarketFilter, read_market_map
from catforge_gtm.profile import DemandData, ProfileData, ProfileRequest, PurchaseDecisionData, get_sku_profile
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


WIDTH = dict(metric="body_width", maximum="590", unit="mm")
DEPTH = dict(metric="body_depth", maximum="60", unit="cm")
DRAWER = dict(metric="drawer_removal_90")


def _report(snapshot, *conditions, sku="A", channel="平台"):
    query = ProfileRequest(sku=sku, profile_type="product_benchmark", channel=channel, conditions=conditions)
    return get_sku_profile({"REFRIGERATOR": snapshot}, query)


@pytest.mark.parametrize("votes, expected, gap, sensitive, phrase", [
    ("", "insufficient", 3, None, "没有其他参考款"),
    ("ff", "insufficient", 1, None, "仍少 1 款"),
    ("pfuuu", "insufficient", 1, None, "还需核实 1 款"),
    ("pffuu", "leading", 0, True, "反转"),
    ("pffu", "leading", 0, True, "打平"),
    ("ppffu", "not_comparable", 0, None, "4/5"),
    ("pppfu", "comparable", 0, False, "仍不变"),
    ("ff" + "u" * 55, "insufficient", 27, None, "覆盖门槛 29 款"),
])
def test_known_majority_and_unresolved_cases(votes, expected, gap, sensitive, phrase):
    def outcome(key):
        status, reason = {"p": ("pass", "explicit_yes"), "f": ("fail", "explicit_no"),
                          "u": ("unknown", "missing")}[key]
        return Check(condition=DRAWER, status=status, reason=reason, observations=())

    group = tuple(PeerCheck(sku=str(i), check=outcome(s)) for i, s in enumerate(votes))
    row = _capability(outcome("p"), group, "示例档")
    stats, note = coverage_note(row)
    assert (row.status, stats.missing, stats.sensitive) == (expected, gap, sensitive)
    assert stats.known == votes.count("p") + votes.count("f") and phrase in note
    assert "0/0" not in note
    assert _capability(outcome("u"), group, "示例档").status == "insufficient"


def test_limit_and_unpriced_members_are_independent(cohort):
    selected = _report(cohort, WIDTH)
    row, = selected.benchmark.capabilities
    assert row.target.status == "pass" and row.target.excess == 0
    assert row.status == "not_comparable" and "没有多数" in selected.text()
    same = _report(cohort, WIDTH | dict(maximum="59", unit="cm"))
    assert same.benchmark.capabilities[0].target.excess == 0 and same.analysis_id != selected.analysis_id
    smaller = _report(cohort, WIDTH | dict(maximum="589"))
    assert "超出上限 1 mm" in smaller.summary
    assert smaller.benchmark.capabilities[0].failed > row.failed
    assert "相当" in smaller.text() and smaller.analysis_id != selected.analysis_id
    cohort.catalog.retail.pop("A")
    unpriced = _report(cohort, WIDTH | dict(maximum="589"))
    assert "超出上限" in unpriced.summary and "含本款" in unpriced.text()
    assert "另有" not in unpriced.text() and not unpriced.coverage
    assert unpriced.benchmark.status == "unavailable" and unpriced.reference_scope
    assert unpriced.benchmark.same_market_without_band == 1


def test_no_release_has_no_reference_votes_or_default_condition(cohort):
    missing = replace(cohort, market_bands=None)
    result = _report(missing)
    assert isinstance(result.benchmark, NoBandTable)
    assert "未绑定价格带表" in result.summary and not result.coverage and not result.reference_scope
    assert result.benchmark.definition is None and not result.benchmark.checks
    assert not {"peers", "capabilities", "weekly_version", "price_period"} & result.benchmark.model_dump().keys()
    limited = _report(missing, DEPTH, WIDTH | dict(maximum="589"), DRAWER)
    assert [x.status for x in limited.benchmark.checks] == ["unknown", "fail", "unknown"]
    assert "超出上限 1 mm" in limited.summary and "同档强弱不可比" in limited.text()
    assert limited.benchmark.definition.product.sku == "A"
    assert len(limited.follow_ups) == 3 and limited.analysis_id != result.analysis_id
    with pytest.raises(RoutingError):
        _read(missing)
    with pytest.raises(RoutingError):
        _report(cohort, WIDTH, channel="未发布")
    with pytest.raises(RoutingError):
        _report(replace(cohort, weekly_edition=None), WIDTH)


def test_full_membership_and_channel_switch(cohort, monkeypatch):
    bands = cohort.market_bands.model_copy(update={"channels": ("平台", "专业")})
    snap = replace(cohort, market_bands=bands)
    result = _report(snap, WIDTH)
    m = result.benchmark.market
    full = read_market_map(snap, MarketFilter(channel="平台"))
    assert [x.sku for x in result.reference_scope.members] == [x.sku for x in full.members if x.market == m.market]
    assert {p.sku for p in result.benchmark.peers} == {
        x.sku for x in full.members if x.market == m.market and x.band == m.band and x.sku != m.sku}
    changed = _report(snap, WIDTH, channel="专业")
    assert not changed.benchmark.peers and not changed.coverage
    assert changed.benchmark.capabilities[0].target == result.benchmark.capabilities[0].target
    assert changed.analysis_id != result.analysis_id
    monkeypatch.setattr("catforge_gtm.benchmark.read_market_map", lambda *a, **kw: full.model_copy(
        update={"members": (*full.members[1:], full.members[1])}))
    with pytest.raises(ValueError, match="完整"):
        _report(snap, WIDTH)


def test_rejects_wrong_week_or_repeated_price_evidence(cohort, monkeypatch):
    full = read_market_map(cohort, MarketFilter(channel="平台"))
    stale = full.members[-1].model_copy(update={"price_evidence": "other-channel"})
    with monkeypatch.context() as patch:
        patch.setattr("catforge_gtm.benchmark.read_market_map", lambda *a, **kw: full.model_copy(
            update={"members": (*full.members[:-1], stale)}))
        with pytest.raises(ValueError, match="成交依据"):
            _report(cohort, WIDTH)
    actual, = cohort.catalog.retail["A"]
    other = actual.model_copy(update={"week": "26W46", "amount": actual.amount - 1})
    cohort.catalog.retail["A"] = (actual, other)
    assert _report(cohort, WIDTH).benchmark.market.band == "1000及以上"
    cohort.catalog.retail["A"] = (actual, actual)
    with pytest.raises(ValueError, match="重复"):
        _report(cohort, WIDTH)


def test_no_numeric_comparison_without_units_and_test_standard(cohort):
    cohort.knowledge.parameters["energy_level"] = dict(status="已确认")
    for field in ("power_consumption", "refrigerating_capacity"):
        cohort.knowledge.parameters[field] = dict(status="已确认", unit="-")
        for sku in ("A", "B"):
            material = Material(kind="parameter", source="sample", evidence_id=f"{field}-{sku}",
                                label=field, value=0.0)
            cohort.catalog.materials[sku] = (*cohort.catalog.materials.get(sku, ()), material)
    report = _report(cohort, WIDTH)
    assert all(row.status == "not_comparable" and not row.peer_counts for row in report.benchmark.configurations[-3:])
    assert "本款登记为0.0" in report.text() and report.number_literals["power_consumption-A"] == "0.0"
    cohort.knowledge.parameters["refrigerating_capacity"]["unit"] = "L"
    report = _report(cohort, WIDTH)
    assert report.benchmark.configurations[-1].peer_counts == {"0.0": 1}
    assert "登记单位为L" in report.text()


def test_conflicting_registration_does_not_count_as_a_valid_category(cohort):
    # The original fixture already has an energy_level of "1".
    cohort.knowledge.parameters["energy_level"] = dict(status="已确认")
    extra = Material(kind="parameter", source="sample", evidence_id="second-energy",
                     label="energy_level", value=0.0)
    cohort.catalog.materials["A"] += (extra,)
    report = _report(cohort, WIDTH)
    energy = next(c for c in report.benchmark.configurations if c.field == "energy_level")
    assert {m.value for m in energy.target} == {"1", 0.0}
    assert energy.status == "insufficient" and not energy.peer_counts
    assert "冲突记录" in report.text()


def test_tighter_condition_changes_all_checks_even_if_everyone_fails(cohort):
    for sku in cohort.catalog.retail:
        profile = cohort.knowledge.profiles[sku]
        q = profile.questions[0]
        title = "60cm宽度" if sku == "A" else "600mm宽度"
        profile.questions[0] = q.model_copy(update={"paths": (q.paths[0].model_copy(
            update={"response": title, "quote": title}),)})
    exact = _report(cohort, WIDTH | dict(maximum="600"))
    tighter = _report(cohort, WIDTH | dict(maximum="599"))
    assert exact.benchmark.capabilities[0].passed == 4 and exact.benchmark.capabilities[0].target.excess == 0
    assert tighter.benchmark.capabilities[0].failed == 4 and tighter.benchmark.capabilities[0].status == "comparable"
    assert "超出上限 1 mm" in tighter.summary and "相当" in tighter.summary
    assert tighter.analysis_id != exact.analysis_id


def test_exact_axis_object_and_explicit_drawer(cohort):
    profile = cohort.knowledge.profiles["A"]
    original = profile.questions[0]

    def read(*titles):
        paths = [original.paths[0].model_copy(update={"response": s, "quote": q}) for s, q in titles]
        profile.questions[0] = original.model_copy(update={"paths": tuple(paths)})
        return _report(cohort, WIDTH, DEPTH, DRAWER)

    data = read(("590mm面板宽", "590mm面板宽"), ("60cm机身深度", "60cm宽度"), ("开门90°", "开门90°"))
    assert all(x.target.status == "unknown" for x in data.benchmark.capabilities)
    no = "开门90°不可完整取出抽屉"
    data = read(("590mm宽度", "590mm宽度"), ("59cm宽度", "59cm宽度"),
                ("601mm机身深度", "601mm机身深度"), (no, no))
    assert [c.target.status for c in data.benchmark.capabilities] == ["pass", "fail", "fail"]
    assert "超出上限 0.1 cm" in data.summary and "开门 90°" in data.text()
    conflict = read(("59cm宽度", "59cm宽度"), ("60cm宽度", "60cm宽度"))
    assert conflict.benchmark.capabilities[0].target.reason == "conflicting" and "有冲突" in conflict.text()
    default = _report(cohort)
    assert "默认" in default.summary and default.benchmark.capabilities[0].target.condition.metric == DRAWER["metric"]


@pytest.mark.skipif(not shutil.which("node"), reason="Node is provided by the GTM CI job")
def test_sdk_profile_and_node_share_the_same_receipts(cohort):
    cohort.catalog.materials["A"] += (Material(kind="parameter", source="sample", evidence_id="power-A",
                                               label="power_consumption", value=0.0),)

    async def run(snapshot):
        cases = []
        async with client(application(snapshot, "fixture")) as session:
            for sku, conditions in (("A", []), ("A", [WIDTH, DEPTH, DRAWER]), ("X", [WIDTH]), ("B", [DRAWER])):
                args = dict(sku=snapshot.catalog.view(sku).model, lookup="model", profile_type="product_benchmark",
                            channel="平台", conditions=conditions)
                result = await session.call_tool(PROFILE.name, args)
                assert not result.isError, result.content
                data = result.structuredContent
                for answer in data["follow_ups"]:
                    follow = dict(analysis_id=data["analysis_id"], question=answer["question"])
                    reply = await session.call_tool(PROFILE.name, args | dict(follow_up=follow, version=data["version"]))
                    assert reply.structuredContent["reply"] == answer
                cases.append([args, data])
            return cases

    cases = asyncio.run(run(cohort)) + asyncio.run(run(replace(cohort, market_bands=None)))
    cohort.catalog.retail.pop("A")
    cases.extend(asyncio.run(run(cohort)))
    script = """
      import { readFileSync } from "node:fs";
      import assert from "node:assert/strict";
      import study from "./studies/PR-06.mjs";
      import { acceptStudy } from "./study-receipt.mjs";
      for (const [args, data] of JSON.parse(readFileSync(0, "utf8"))) {
        const ctx = {args, prompt: "同档比较", question: "PR-06"};
        const task = {...ctx, models:[args.sku], tool:"get_sku_profile", skill:"catforge-product-definition",
          study:{adapter:study, ctx}};
        assert.equal(study.verify(data, ctx), true);
        const bound = acceptStudy(task, data);
        assert.deepEqual(bound.subjects, [args.sku]);
        assert.equal(bound.followUps.length, 3);
        for (const change of [
          x => { x.benchmark.channel = "其他" },
          x => { x.follow_ups[0].answer = "错误" },
          x => { x.report.findings[0].evidence_refs.reverse() },
          x => { x.benchmark.market.node = "其他" },
          x => { x.provenance.evidence[0].field_path = "/benchmark/market_edition" },
        ]) {
          const copy = structuredClone(data);
          change(copy);
          assert.throws(() => study.verify(copy, ctx));
        }
        if (data.benchmark.peers?.length) {
          for (const change of [
            b => { b.peers.pop() },
            b => { b.capabilities[0].peer_checks.reverse() },
            b => { b.capabilities[0].target.condition.unit = "cm" },
            b => { b.capabilities[0].passed++ },
          ]) {
            const copy = structuredClone(data);
            change(copy.benchmark);
            assert.throws(() => study.verify(copy, ctx));
          }
        }
      }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True, input=json.dumps(cases), text=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer")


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
