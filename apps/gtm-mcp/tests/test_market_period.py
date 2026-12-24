"""MR-04 two-window contracts on deterministic repository graph fixtures."""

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
from catforge_gtm.market_size import (MarketSlice, SizingFilter, channel_sizes, compare_components, market_members,
                                     read_market_study, split_observation_change)
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.semantic import Membership, Profile
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


@pytest.fixture
def four_weeks(sized):
    weeks = tuple(f"26W{n:02}" for n in range(1, 9))
    for sku in ("Y", "Z"):
        p = sized.knowledge.profiles.setdefault(sku, Profile())
        p.memberships.append(Membership(sku=sku, node="lounge", market="客厅"))
    rows = {}
    for sku, before, after in [
        ("A", (10, 1000), (5, 600)), ("Y", (2, 100), (1, 200)), ("B", None, (12, 900)),
        ("X", (2, 180), (3, 200)), ("Z", (3, 50), None),
    ]:
        rows[sku] = []
        for i, week in enumerate(weeks):
            fact = before if i < 4 else after
            if fact:
                rows[sku].append(Weekly(sku=sku, week=week, channel="平台电商", quantity=fact[0],
                                        amount=None if sku == "X" and i == 7 else fact[1],
                                        source="test", evidence_id=sku + week))
    sized.catalog.retail = rows
    return replace(sized, weekly_edition=sized.weekly_edition.model_copy(update={"weeks": weeks}),
                   market_bands=None)


def report(snapshot, **options):
    args = {"period_comparison": True, "category_code": "REFRIGERATOR"} | options
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**args))


def test_reconcile_both_metrics_and_reverse_direction(four_weeks):
    result = report(four_weeks, weeks=4, channel="平台电商")
    page, = result.channels
    assert (page.growth.matched_skus, page.previous.units, page.current.units) == (2, 68, 84)
    assert (page.current.expected_cells, page.current.units_cells, page.current.revenue_cells) == (20, 16, 15)
    units, revenue = page.comparison.units, page.comparison.revenue
    assert (units.observed_delta, units.fixed_delta, units.coverage_delta) == (16, -24, 40)
    assert (units.current_only.contribution, units.previous_only.contribution, units.incomplete.contribution) == (48, -12, 4)
    assert (units.incomplete.previous_cells, units.incomplete.current_cells) == (4, 4)
    assert (revenue.observed_delta, revenue.fixed_delta, revenue.coverage_delta) == (2080, -1200, 3280)
    assert (revenue.incomplete.previous_cells, revenue.incomplete.current_cells) == (4, 3)
    assert revenue.incomplete.contribution == -120 and revenue.opposite and units.opposite
    assert "观察与同款方向相反" in result.text() and "平台电商" in result.summary
    assert "26W05至26W08" in result.summary and "26W01至26W04" in result.summary
    assert sum(r.current.fixed.revenue for r in page.comparison.rows) == page.growth.current_revenue
    four_weeks.catalog.retail["B"] = []
    comparison = report(four_weeks, weeks=4).channels[0].comparison
    assert not comparison.units.opposite and not comparison.revenue.opposite
    assert comparison.revenue.current_only.current is None and comparison.revenue.current_only.contribution == 0
    assert comparison.revenue.unseen.members == 1


def test_sales_missing_amount_known_and_zero_base(sized):
    x = sized.catalog.retail["X"]
    sized.catalog.retail["X"] = tuple(r.model_copy(update={"quantity": None, "amount": Decimal(40)})
                                      if r.week == "26W03" and r.channel == "电商" else r for r in x)
    c = report(sized, channel="电商").channels[0].comparison
    assert c.units.previous_only.members == 1 and c.units.previous_only.previous == 0
    assert c.revenue.incomplete.members == 1 and c.revenue.incomplete.contribution == 40
    zero = report(sized, channel="另渠道")
    assert zero.channels[0].comparison.units.fixed_delta == 1
    assert zero.channels[0].growth.units_pct is None and "基期为零" in zero.text()
    assert all(r.fixed_units_pp is None for r in zero.channels[0].comparison.rows)
    assert not zero.channels[0].comparison.leaders


def test_absent_window_and_no_price_basis(four_weeks):
    result = report(four_weeks, weeks=5, dimension="price_band")
    assert not result.windows.previous and "无同版价格带分界" in result.text()
    comp = result.channels[0].comparison
    assert not comp.leaders and comp.units.observed_delta is None and comp.revenue.coverage_delta is None
    assert comp.units.current_only.contribution is None
    row, = comp.rows
    assert row.previous is None and row.label == "未分档" and row.fixed_revenue_pp is None
    assert row.current.observed.units == result.channels[0].current.units
    assert "只有本期观察" in result.text() and "0/0" not in result.text()
    with pytest.raises(ValueError, match="未覆盖"):
        report(four_weeks, weeks=4, compare_week="25W52")


def test_price_band_rebuilt_each_week_not_backfilled(sized):
    # A is below the cut at 80, then exactly on it at 100. Other rows lack a paid price.
    page = report(sized, dimension="price_band", channel="电商").channels[0]
    groups = {x.label: x for x in page.comparison.rows}
    assert groups["厨房 · 高"].previous is None and groups["厨房 · 高"].current.fixed.units == 3
    assert groups["厨房 · 低"].previous.fixed.units == 2 and groups["厨房 · 低"].current.fixed.units is None
    assert groups["厨房 · 低"].fixed_units_pp is None and groups["厨房 · 高"].units_pp is None
    assert groups["未分档"].current.observed.units == 4
    a = sized.catalog.retail["A"]
    sized.catalog.retail["A"] = (a[0].model_copy(update={"week": "26W01"}), *a)
    page = report(sized, weeks=2, dimension="price_band", channel="电商").channels[0]
    assert sum(c.units for c in page.components if c.units is not None) == page.current.units
    assert sum(c.members for c in page.components) > 5


def test_price_basis_requires_same_channel_and_covered_period(sized):
    for snapshot, channel in [(sized, "另渠道"), (replace(sized, market_bands=sized.market_bands.model_copy(
            update={"period": "25W51"})), "电商")]:
        result = report(snapshot, dimension="price_band", channel=channel)
        page, = result.channels
        assert not page.comparison.price_basis_available
        unpriced, = page.comparison.rows
        assert unpriced.key is None and unpriced.current.observed.units == page.current.units
        assert not page.comparison.leaders and "不能判断各档份额变化" in result.text()


def test_overlap_dedup_and_difference_keep_the_chosen_denominator(four_weeks):
    profiles = four_weeks.knowledge.profiles
    for sku, field in (("A", "M1"), ("B", "M2")):
        original = next(m for m in profiles["X"].memberships if m.field == field)
        profiles[sku].covered.add("battlefield")
        profiles[sku].memberships.append(original.model_copy(update={"sku": sku}))
    for op, count, amount in [("intersection", 1, 600), ("union", 3, 6600),
                              ("left_only", 1, 2400), ("right_only", 1, 3600)]:
        result = report(four_weeks, weeks=4, market="厨房", fields=["M1", "M2"], operation=op, dimension="sku")
        page, = result.channels
        assert page.current.revenue == amount and page.current.expected_cells == 4 * count
        assert result.coverage.members == count and len(page.comparison.rows) == count
        by_key = {r.key: r for r in page.comparison.rows}
        if "X" in by_key:
            assert by_key["X"].current.observed.revenue_share_pct == Decimal(60000) / amount
        assert page.growth.matched_skus == int("A" in by_key)


def test_all_groups_before_paging_and_membership_scope(four_weeks):
    first = report(four_weeks, weeks=4, channel="平台电商", limit=1)
    c = first.channels[0].comparison
    assert c.rows[0].label == "厨房" and c.component_count == 2 and c.next_offset == 1
    winner, = [r for r in c.leaders if r.fixed_revenue_pp > 0]
    assert winner.label == "客厅" and winner not in c.rows
    assert winner.current.fixed.revenue_share_pct == 25
    assert "同款销额份额升幅最大 · 客厅" in first.text()
    second = report(four_weeks, weeks=4, channel="平台电商", limit=1, version=first.version, offset=1)
    after = second.channels[0].comparison
    assert after.leaders == c.leaders and after.rows == (winner,) and after.evidence_sha256 == c.evidence_sha256
    assert after.next_offset is None and second.analysis_id != first.analysis_id
    assert not report(four_weeks, weeks=4, comparison_metric="units").channels[0].comparison.leaders
    with pytest.raises(RoutingError):
        report(four_weeks, weeks=4, channel="平台电商", version=first.version, offset=2)
    with pytest.raises(RoutingError):
        report(four_weeks, weeks=4, channel="平台电商", version="wrong", offset=1)
    for op in ("intersection", "union"):
        result = report(four_weeks, weeks=4, market="厨房", fields=["M1", "M2"], operation=op, dimension="brand")
        assert result.coverage.members == 1 and result.coverage.memberships == 2
        assert result.channels[0].current.units == 12 and result.channels[0].growth.matched_skus == 0
        assert result.channels[0].comparison.units.incomplete.contribution == 4
        assert result.channels[0].comparison.members_sha256 != c.members_sha256


def test_duplicate_keys_mixed_evidence_and_component_dimensions(four_weeks):
    study = read_market_study(four_weeks, SizingFilter(weeks=4))
    members = market_members(study, MarketSlice())
    channel, = channel_sizes(study, members)
    for dimension in ("market", "price_band", "brand", "sku"):
        rows = compare_components(study, members, channel, dimension)
        assert sum(row.current.observed.revenue or 0 for row in rows) == channel.current.revenue
        assert sum(row.previous.fixed.units or 0 for row in rows) == channel.growth.previous_units
    with pytest.raises(ValueError, match="重复"):
        compare_components(study, members + members[:1], channel, "brand")
    with pytest.raises(ValueError, match="证据"):
        split_observation_change(study, members, channel.model_copy(update={"evidence_sha256": "other"}), "units")
    with pytest.raises(ValueError, match="冻结"):
        compare_components(study, (members[0].model_copy(update={"brand": "异版"}), *members[1:]), channel, "brand")
    with pytest.raises(ValueError, match="冻结"):
        wrong = study.weekly_edition.model_copy(update={"version": "f" * 64})
        split_observation_change(study.model_copy(update={"weekly_edition": wrong}), members, channel, "units")
    with pytest.raises(ValueError, match="分母"):
        compare_components(study, members, channel.model_copy(update={"current": channel.previous}), "market")
    four_weeks.catalog.retail["A"].append(four_weeks.catalog.retail["A"][0])
    with pytest.raises(ValueError, match="周成交重复"):
        read_market_study(four_weeks, SizingFilter(weeks=4))


def test_quantity_and_revenue_rankings_disagree(four_weeks):
    for i in range(4, 8):
        a = four_weeks.catalog.retail["A"][i]
        four_weeks.catalog.retail["A"][i] = a.model_copy(update={"quantity": Decimal(20)})
    result = report(four_weeks, weeks=4, comparison_metric="units")
    movers = {r.key: r for r in result.channels[0].comparison.leaders}
    assert movers["厨房"].fixed_units_pp > 0 > movers["厨房"].fixed_revenue_pp
    assert "同款销量份额升幅最大 · 厨房" in result.text()
    assert "量额份额方向相反" in result.text()


@pytest.mark.parametrize("bad", [dict(brand="甲"), dict(view="portfolio"), dict(view="competition"),
                                 dict(period_comparison=1), dict(period_comparison=False, comparison_metric="units")])
def test_reject_wrong_report_types(bad):
    with pytest.raises(ValueError):
        SizingRequest(**({"category_code": "REFRIGERATOR", "period_comparison": True} | bad))


def test_protocol_explicit_identity_and_followups(four_weeks):
    async def run():
        async with client(cli.application(four_weeks, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_market_size")
            original = dict(category_code="REFRIGERATOR", channel="平台电商", weeks=4)
            args = dict(original, period_comparison=True, view="size")
            validate(args, tool.inputSchema)
            response = await session.call_tool(tool.name, args)
            assert not response.isError, response.content
            data = response.structuredContent
            validate(data, tool.outputSchema)
            old = (await session.call_tool(tool.name, original)).structuredContent
            assert "comparison" not in old["channels"][0] and old["analysis_id"] != data["analysis_id"]
            assert data["channels"][0]["comparison"]["units"]["opposite"]
            for item in data["follow_ups"]:
                follow = dict(version=data["version"], follow_up=dict(analysis_id=data["analysis_id"], question=item["question"]))
                same = await session.call_tool(tool.name, args | follow)
                assert not same.isError and same.structuredContent["reply"] == item
                assert (await session.call_tool(tool.name, original | follow)).isError
    asyncio.run(run())


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_market_period_receipts_and_cards(four_weeks):
    async def receipts():
        cases, replies = [], []
        async with client(cli.application(four_weeks, "fixture")) as session:
            original = dict(category_code="REFRIGERATOR", view="size", dimension="market", channel="平台电商",
                            weeks=4, period_comparison=True, comparison_metric="revenue")
            for opts in [{}, {"dimension": "price_band"}, {"weeks": 5}, {"dimension": "sku", "limit": 1},
                         {"limit": 1, "offset": 1, "version": four_weeks.version}, {"comparison_metric": "units"},
                         {"market": "厨房", "fields": ["M2", "M1"], "operation": "union", "dimension": "brand"}]:
                args = original | opts
                result = await session.call_tool("get_market_size", args)
                assert not result.isError, result.content
                cases.append([args, result.structuredContent])
            data = cases[0][1]
            for item in data["follow_ups"]:
                follow = dict(analysis_id=data["analysis_id"], question=item["question"])
                result = await session.call_tool("get_market_size", dict(original, version=data["version"],
                                                                        ai=False, follow_up=follow))
                assert not result.isError and result.structuredContent["reply"] == item
                replies.append(result.structuredContent)
        return cases, replies

    script = """
        import { readFileSync } from "node:fs";
        import assert from "node:assert/strict";
        import { dispatch } from "./dispatch.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import study from "./studies/MR-04.mjs";
        const [cases, replies] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, data] of cases) {
            assert.equal(study.verify(data, { args }), true);
            assert.ok(study.present(data, { args }).primary.length >= 2);
            if (data.gaps.length) assert.throws(() => study.verify({...data, gaps: []}, { args }));
        }
        const [args, data] = cases[0];
        for (const change of [
            d => d.channels[0].comparison.rows.reverse(),
            d => d.channels[0].comparison.leaders.pop(),
            d => d.channels[0].comparison.revenue.current_only.previous = "0",
            d => d.channels[0].comparison.units.coverage_delta = "39",
            d => d.channels[0].comparison.members_sha256 = "f".repeat(64),
            d => d.channels[0].current.revenue_cells++,
            d => d.windows.previous.reverse(),
            d => d.report.findings[2].evidence_refs = d.report.findings[3].evidence_refs,
            d => d.follow_ups[0].answer = "换答",
            d => d.follow_ups[0].evidence_refs = d.follow_ups[1].evidence_refs,
            d => d.version = "other",
        ]) {
            const bad = structuredClone(data);
            change(bad);
            assert.throws(() => study.verify(bad, { args }));
        }
        for (const patch of [{channel:"专业电商"}, {weeks:3}, {brand:"甲"}, {dimension:"brand"},
                             {view:"portfolio"}, {comparison_metric:"units"}, {market:"厨房"}])
            assert.throws(() => study.verify(data, { args: { ...args, ...patch } }));
        const signal = new AbortController().signal;
        for (const prompt of ["最近四周冰箱平台电商的规模和份额怎样变了？", "平台电商冰箱近四周哪块占比掉了"]) {
            const brief = await dispatch(prompt, signal, {
                read(tool, query) {
                    assert.equal(tool, "get_market_size");
                    assert.deepEqual(query, args);
                    return captureReceipt(tool, query, structuredClone(data));
                },
                pick(skill, payload) {
                    assert.equal(skill, "catforge-market-map");
                    assert.equal(payload.study, "MR-04");
                    return "PICK 1 1 1";
                },
            });
            assert.equal(brief.question, "MR-04");
            const card = JSON.stringify(managerCard(brief));
            for (const word of ["规模与覆盖", "观察与同款方向相反", "升幅最大 · 客厅", "降幅最大 · 厨房"])
                assert.ok(card.includes(word), word);
            const proof = followEvidence(brief);
            assert.ok(proof && brief.followUps.length);
            for (const [i, item] of brief.followUps.entries()) {
                const selection = {number: i + 1, question: item.question};
                const source = replies.find(r => r.reply.question === selection.question);
                const read = (tool, query) => {
                    assert.deepEqual(query, {...args, version:data.version, ai:false,
                        follow_up:{analysis_id:data.analysis_id, question:item.question}});
                    return captureReceipt(tool, query, structuredClone(source));
                };
                assert.deepEqual(await resolveFollow(proof, selection, signal, () => assert.fail()), item);
                assert.deepEqual(await resolveFollow(structuredClone(proof), selection, signal, read), item);
                const altered = await resolveFollow(structuredClone(proof), selection, signal, (tool, query) => {
                    const bad = structuredClone(source);
                    bad.reply.answer = "换答";
                    return captureReceipt(tool, query, bad);
                });
                assert.ok(altered.clarification);
            }
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
