"""MR-06 deterministic receipts, independent denominators and counterexamples."""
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
from catforge_gtm.catalog import Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.market_report import MarketRequest, get_market_map
from catforge_gtm.market_size import SizingFilter
from catforge_gtm.product_position import read_product_position
from catforge_gtm.product_space import ProductSpace, SpaceSelection, read_product_space
from catforge_gtm.semantic import Membership, Profile
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def sales(data, sku, values, channel="专业电商"):
    rows = [r for r in data.catalog.retail.get(sku, ()) if r.channel != channel]
    for week, pair in zip(data.weekly_edition.weeks[-len(values):], values, strict=True):
        if pair:
            rows.append(Weekly(sku=sku, week=week, channel=channel, quantity=pair[0], amount=pair[1],
                               evidence_id=f"{channel}:{sku}:{week}", source="test"))
    data.catalog.retail[sku] = tuple(rows)


@pytest.fixture
def scenario(sized):
    sized.catalog.retail = {}
    bands = sized.market_bands.model_copy(update={"channels": ("专业电商", "平台电商"), "cuts": {"厨房": (3000,)}})
    weekly = sized.weekly_edition.model_copy(update={"weeks": tuple(f"26W{i:02d}" for i in range(1, 9))})
    data = replace(sized, weekly_edition=weekly, market_bands=bands)
    data.knowledge.profiles.setdefault("Y", Profile()).memberships.append(
        Membership(sku="Y", market="厨房", node="market:base", basis="reviewed"))
    for sku, qty, price in [("X", 10, 3000), ("A", 15, 3000), ("B", 25, 4000), ("Y", 30, 2999)]:
        sales(data, sku, [(qty, qty * price)] * 2)
        sales(data, sku, [(qty, qty * price)] * 2, "平台电商")
    for sku, model in [("X", "XY-505A"), ("A", "XY-505B"), ("B", "XY-606C"), ("Z", "XY-707D")]:
        p = data.catalog.products[sku]
        data.catalog.products[sku] = p.model_copy(update={"brand": "样牌", "model": model})
    return data


def trial(data, target=None, fields=(), channel="专业电商"):
    return read_product_space(data, "X", SizingFilter(weeks=2), channel=channel, space_assessment=True,
                              selection=SpaceSelection(reference_fields=fields, target_share_pct=target))


def test_median_same_band_and_denominators(scenario):
    report = trial(scenario)
    assert report == ProductSpace.model_validate_json(report.model_dump_json())
    assert report.position == read_product_position(scenario, "X", SizingFilter(weeks=2), channel="专业电商")
    row, = report.scenarios
    assert row.price_band == "高" and row.reference_basis == "peer_median"
    assert (row.observed_market_units, row.comparable_units, row.selected_members) == (160, 100, 4)
    assert report.position.places[0].units_share_pct == Decimal("12.5")
    assert [p.sku for p in row.comparable_peers] == ["A", "B"]
    assert row.assessment.excluded_peers.other_band == 1
    assert (row.current_share_pct, row.reference_share_pct, row.assessment.gap_pp) == (20, 40, 20)
    assert (row.assessment.target_units, row.added_units, row.added_revenue) == (40, 20, 60000)
    assert row.assessment.status == "gap" and not row.missing
    explicit, = trial(scenario, 40).scenarios
    assert explicit.reference_basis == "user_target" and explicit.added_units == row.added_units
    legacy = read_product_space(scenario, "X")
    assert all("assessment" not in r for r in legacy.model_dump()["scenarios"])


@pytest.mark.parametrize("p,change", [(0, -20), (15, -5), (20, 0), (100, 80), ("20.125", "0.125")])
def test_signed_target_and_fractional_volume(scenario, p, change):
    row, = trial(scenario, p).scenarios
    assert row.assessment.gap_pp == Decimal(change)
    assert row.assessment.status == ("gap" if Decimal(change) > 0 else "reached")
    assert row.added_units == max(Decimal(change), 0) and row.added_revenue == row.added_units * 3000


@pytest.mark.parametrize("second,reason", [(None, "missing_week"), ((None, 30000), "missing_value"),
    ((10, None), "missing_value"), ((0, 30000), "nonpositive"), ((10, 0), "nonpositive"),
    ((10, 29999), "crossed")])
def test_disqualify_by_week_not_average(scenario, second, reason):
    sales(scenario, "X", [(10, 40000), second])
    row, = trial(scenario, 50).scenarios
    assert row.assessment.missing_code == reason and row.assessment.excluded_peers.not_evaluated == 3
    assert row.added_units is row.added_revenue is row.assessment.gap_pp is None
    sales(scenario, "X", [(10, 30000)] * 2)
    sales(scenario, "A", [(10, 40000), second])
    row, = trial(scenario, 0).scenarios
    assert row.assessment.missing_code == "too_few" and len(row.comparable_peers) == 1
    assert getattr(row.assessment.excluded_peers, reason) == 1
    assert row.reference_basis == "unavailable" and row.comparable_units is row.added_units is None


def test_odd_median_and_partial_period_position(scenario):
    sales(scenario, "Y", [(30, 90000)] * 2)
    row, = trial(scenario).scenarios
    assert row.assessment.target_units == 50 and row.reference_share_pct == Decimal("31.25")
    assert row.added_units == 30 and row.added_revenue == 90000
    sales(scenario, "X", [(10, 30000), (None, 30000)])
    partial = assessment(scenario, channel="专业电商")
    assert "观察量份额未知" in partial.text() and "观察额份额未知" not in partial.text()
    assert partial.scenarios[0].added_units is None


def test_only_bound_basis_and_same_channel(scenario):
    for bands in [None, scenario.market_bands.model_copy(update={"period": "25W50"}),
                  scenario.market_bands.model_copy(update={"channels": ("平台电商",)})]:
        result = trial(replace(scenario, market_bands=bands), 45)
        row, = result.scenarios
        assert row.assessment.missing_code == "no_basis" and row.price_band is None and not row.comparable_peers
        assert row.added_units is row.reference_share_pct is row.assessment.target_units is None
        assert result.position.retail[0].retail.units == 20 and result.position.places[0].units_rank == 4
    assert not read_product_space(scenario, "Z", space_assessment=True).scenarios


def union_fields(data):
    fields = [m for m in data.knowledge.profiles["X"].memberships if m.field]
    for sku, memberships in [("A", fields), ("B", fields[:1])]:
        profile = data.knowledge.profiles[sku]
        profile.covered.add("battlefield")
        profile.memberships.extend(m.model_copy(update={"sku": sku}) for m in memberships)


def test_union_is_a_set_before_pricing(scenario):
    union_fields(scenario)
    first, = trial(scenario, 30, ["M1", "M2"]).scenarios
    reverse, = trial(scenario, 30, ["M2", "M1"]).scenarios
    assert first == reverse and first.selected_members == 3 and first.observed_market_units == 100
    assert first.added_units == 10 and first.added_revenue == 30000
    with pytest.raises(ValueError, match="直接战场"):
        trial(scenario, fields=["UNKNOWN"])
    with pytest.raises(ValueError):
        trial(scenario, fields=["M1", "M1"])


def assessment(data, **options):
    args = dict(category_code="REFRIGERATOR", view="space", sku="XY-505A", lookup="model",
                space_assessment=True, weeks=2)
    return get_market_map({"REFRIGERATOR": data}, MarketRequest(**(args | options)))


def test_missing_first_then_rank_by_requested_metric(scenario):
    # Platform requires fewer equivalent units, but a higher amount.
    sales(scenario, "X", [(15, 120000)] * 2, "平台电商")
    by_amount = assessment(scenario)
    by_units = assessment(scenario, space_metric="units")
    assert by_amount.summary.index("平台电商") < by_amount.summary.index("专业电商")
    assert by_units.summary.index("专业电商") < by_units.summary.index("平台电商")
    assert by_units.scenarios == by_amount.scenarios and by_units.analysis_id != by_amount.analysis_id
    sales(scenario, "X", [(30, 120000)] * 2, "平台电商")
    reached = assessment(scenario)
    assert reached.summary.index("专业电商") < reached.summary.index("平台电商")
    assert "已达目标" in reached.summary
    sales(scenario, "X", [(10, 30000), (10, 10000)], "平台电商")
    gap = assessment(scenario)
    assert gap.summary.index("平台电商") < gap.summary.index("专业电商") and "本款期内跨档" in gap.summary


def test_missing_position_and_target_constraints(scenario):
    missing = assessment(replace(scenario, market_bands=None), target_share_pct=0)
    assert "观察量份额12.50%" in missing.text() and "不估新增量额" in missing.text()
    assert "指定销量份额0%" in missing.text()
    unknown = assessment(scenario, sku="XY-707D")
    assert not unknown.scenarios and unknown.gaps and "市场归属待核" in unknown.summary
    for invalid in [dict(view="map"), dict(view="position"), dict(space_assessment=False, space_metric="units"),
                    dict(space_metric="money"), dict(target_share_pct=-1), dict(target_share_pct=101),
                    dict(reference_fields=["M3"]), dict(reference_fields=["M1", "M1"]), dict(space_assessment="yes")]:
        with pytest.raises(ValueError):
            assessment(scenario, **invalid)
    for invalid in [dict(version="old"), dict(channel="错渠道"), dict(sku="X"), dict(sku="样牌505B")]:
        with pytest.raises(RoutingError):
            assessment(scenario, **invalid)


def test_mcp_selection_condition_and_original_answers(scenario):
    async def run():
        async with client(cli.application(scenario, "fixture")) as session:
            q = dict(category_code="REFRIGERATOR", view="space", space_assessment=True,
                     sku="样牌505", lookup="model", channel="专业电商", weeks=2, target_share_pct="20.125")
            validate(q, cli.MARKET.inputSchema)
            request = await session.call_tool(cli.MARKET.name, q)
            assert not request.isError, request.content
            choices = request.structuredContent
            validate(choices, cli.MARKET.outputSchema)
            assert choices["status"] == "choose_model" and len(choices["options"]) == 2
            q.update(version=choices["options"][0]["version"], sku="XY-505A")
            answer = await session.call_tool(cli.MARKET.name, q)
            assert not answer.isError, answer.content
            data = answer.structuredContent
            validate(data, cli.MARKET.outputSchema)
            assert data["question_id"] == "MR-06" and data["position"]["question_id"] == "MR-05"
            assert data["scenarios"][0]["assessment"]["status"] == "gap" and "等效销量" in data["summary"]
            for item in data["follow_ups"]:
                follow = dict(analysis_id=data["analysis_id"], question=item["question"])
                reply = await session.call_tool(cli.MARKET.name, dict(q, follow_up=follow))
                assert reply.structuredContent["reply"] == item
            for patch in [dict(channel="平台电商"), dict(target_share_pct=45), dict(weeks=1), dict(sku="XY-505B")]:
                assert (await session.call_tool(cli.MARKET.name, dict(q | patch, follow_up=follow))).isError
    asyncio.run(run())


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_space_receipts_and_cards(scenario):
    async def receipts():
        cases, replies = [], []
        original = dict(category_code="REFRIGERATOR", view="space", lookup="model", sku="XY-505A",
                        channel="专业电商", weeks=2, space_assessment=True, space_metric="revenue")
        position = dict(category_code="REFRIGERATOR", view="position", lookup="model", sku="XY-505A",
                        channel="专业电商", weeks=2, position_comparison=True, position_metric="revenue")

        async def read(session, args):
            result = await session.call_tool(cli.MARKET.name, args)
            assert not result.isError, result.content
            return args, result.structuredContent

        async with client(cli.application(scenario, "fixture")) as session:
            for update in [{}, {"channel": None}, {"channel": "平台电商", "target_share_pct": "0"},
                           {"target_share_pct": "20.125", "space_metric": "units"}, {"sku": "XY-707D"},
                           {"sku": "样牌606"}, {"reference_fields": ["M2"]},
                           {"week": "26W08", "compare_week": "26W03", "weeks": 2}]:
                cases.append(await read(session, original | update))
            first = cases[0][1]
            for item in first["follow_ups"]:
                follow = dict(analysis_id=first["analysis_id"], question=item["question"])
                _, result = await read(session, dict(original, version=first["version"], ai=False, follow_up=follow))
                assert result["reply"] == item
                replies.append(result)
            selected = await read(session, dict(original, sku="样牌505"))
            actual = await read(session, position)
        async with client(cli.application(replace(scenario, market_bands=None), "fixture")) as session:
            cases.append(await read(session, dict(original, target_share_pct="15")))
        union_fields(scenario)
        async with client(cli.application(scenario, "fixture")) as session:
            cases.append(await read(session, dict(original, reference_fields=["M1", "M2"])))
        return cases, selected, actual, replies

    script = """
        import assert from "node:assert/strict";
        import { readFileSync } from "node:fs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { continueWith, dispatch } from "./dispatch.mjs";
        import study from "./studies/MR-06.mjs";
        const [cases, [alias, selection], [pos, actual], replies] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, row] of cases) assert.equal(study.verify(row, { args }), true);
        const [args, data] = cases[0];
        for (const mutate of [
          d => d.scenarios.pop(), d => d.scenarios.push(d.scenarios[0]), d => d.scenarios[0].channel = "平台电商",
          d => d.position.product.sku = "A", d => d.position.places.reverse(), d => d.position.windows.current.reverse(),
          d => d.position.retail[0].retail.revenue = "0", d => d.scenarios[0].assessment.status = "reached",
          d => d.scenarios[0].comparable_peers[0].sku = "X", d => d.scenarios[0].comparable_peers[1].evidence_ids.pop(),
          d => d.scenarios[0].added_revenue = "1", d => d.scenarios[0].comparable_units = "160",
          d => d.scenarios[0].reference_share_pct = "15", d => d.scenarios[0].assessment.gap_pp = "5",
          d => d.scenarios[0].assessment.excluded_peers.other_band++, d => d.price_period = "old",
          d => d.report.findings[1].evidence_refs = d.report.findings[0].evidence_refs,
          d => d.follow_ups[0].answer = "换答", d => d.follow_ups[0].evidence_refs = d.follow_ups[1].evidence_refs,
          d => d.provenance.evidence[2].field_path = "/position/retail/1", d => d.version = "wrong",
          d => d.gaps.push("虚构限制"),
        ]) {
          const changed = structuredClone(data);
          mutate(changed);
          assert.throws(() => study.verify(changed, { args }));
        }
        const [missingArgs, missing] = structuredClone(cases.at(-2));
        missing.scenarios[0].added_units = "0";
        assert.throws(() => study.verify(missing, { args: missingArgs }));
        for (const patch of [{ sku: "XY-505B" }, { view: "position" }, { weeks: 1 }, { channel: "平台电商" },
              { space_metric: "units" }, { version: "stale" }, { reference_fields: ["M1"] }, { target_share_pct: "40" }])
          assert.throws(() => study.verify(data, { args: { ...args, ...patch } }));
        const signal = new AbortController().signal;
        const trial = "如果拿到同档参考份额，还有多少可争取空间？";
        const position = "市场位置变了吗？";
        const stem = "冰箱 样牌505 在专业电商近两周";
        const select = await dispatch(stem + trial, signal, {
          read(tool, query) {
            assert.equal(tool, "get_market_map");
            assert.deepEqual(query, alias);
            return captureReceipt(tool, query, selection);
          },
        });
        const resume = continueWith(select, "样牌 XY-505A");
        const selected = stem.replace("样牌505", "样牌 XY-505A");
        const ops = {
          read(tool, query) {
            assert.deepEqual(query, { ...args, version: data.version });
            return captureReceipt(tool, query, structuredClone(data));
          },
          pick(skill, payload) {
            assert.equal(skill, "catforge-market-map");
            assert.equal(payload.study, "MR-06");
            return "PICK 0 1 1";
          },
        };
        const brief = await dispatch(selected + trial, signal, ops, resume);
        assert.equal(brief.actionSource, "agent");
        const card = JSON.stringify(managerCard(brief));
        for (const s of ["专业电商", "26W07至26W08", "市场现状", "12.50%", "100.00台", "40.00%", "20.00个百分点",
                        "60,000.00元", "同档总销量", "不预测"]) assert.ok(card.includes(s), s);
        const unknown = await dispatch(selected + "按目标份额15%估算新增销额", signal, {
          read(tool, query) {
            assert.deepEqual(query, missingArgs);
            return captureReceipt(tool, query, structuredClone(cases.at(-2)[1]));
          }, pick: () => "PICK 0 1 1",
        });
        const limits = JSON.stringify(managerCard(unknown));
        for (const s of ["市场现状", "12.50%", "基准不足", "未绑定同版价带", "不估新增量额", "指定销量份额15%"])
          assert.ok(limits.includes(s), s);
        assert.ok(!limits.includes("情景增量") && !limits.includes("已达目标"));
        const proof = followEvidence(brief);
        assert.ok(proof && brief.followUps.length);
        for (const [i, item] of brief.followUps.entries()) {
          const chosen = { number: i+1, question: item.question };
          const original = replies.find(r => r.reply.question === item.question);
          const read = (tool, query) => {
            assert.deepEqual(query, { ...args, version:data.version, ai:false,
              follow_up: { analysis_id:data.analysis_id, question:item.question } });
            return captureReceipt(tool, query, structuredClone(original));
          };
          assert.deepEqual(await resolveFollow(proof, chosen, signal, () => assert.fail()), item);
          assert.deepEqual(await resolveFollow(structuredClone(proof), chosen, signal, read), item);
        }
        await assert.rejects(dispatch(selected + trial, signal, ops, { ...resume, version: "wrong" }));
        await assert.rejects(dispatch(selected.replace("样牌", "错牌") + trial, signal, ops, resume));
        await assert.rejects(dispatch(selected + "目标份额30%还有多少可争取空间？", signal, ops, resume));
        for (const part of [trial + position, position + trial]) {
          const reads = [];
          const result = await dispatch(selected + part, signal, {
            pick: () => "PICK 0 1 1",
            read(tool, query) {
              const [expected, row] = query.view === "space" ? [args, data] : [pos, actual];
              assert.deepEqual(query, reads.length ? { ...expected, version:data.version } : expected);
              reads.push(row.question_id);
              return captureReceipt(tool, query, structuredClone(row));
            },
          });
          assert.deepEqual(reads, part.startsWith(trial) ? ["MR-06", "MR-05"] : ["MR-05", "MR-06"]);
          assert.deepEqual(result.binding.studies.map(s => s.question), reads);
          assert.ok(JSON.stringify(managerCard(result)).includes("同档容量"));
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
