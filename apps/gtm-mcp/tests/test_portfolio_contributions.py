"""BA-04 uses only synthetic catalog and weekly fixtures."""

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
from catforge_gtm.business_performance import read_business_performance
from catforge_gtm.catalog import Grant, Material, Selector, Weekly
from catforge_gtm.market_size import channel_sizes, market_members, read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.portfolio import read_portfolio
from catforge_gtm.portfolio_contributions import contribution_ledgers
from catforge_gtm.retail import MarketBands
from test_knowledge import bundle
from test_market import snap
from test_market_period import four_weeks
from test_market_size import sized
from test_transport import client


BASE = dict(category_code="REFRIGERATOR", view="portfolio", portfolio_focus="units_down")


def report(snapshot, **options):
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**(BASE | options)))


def brand(snapshot, skus):
    for sku in skus:
        product = snapshot.catalog.products[sku]
        snapshot.catalog.products[sku] = product.model_copy(update={"brand": "容声"})


def pairs(snapshot, **values):
    for sku, pair in values.items():
        snapshot.catalog.retail[sku] = tuple(
            Weekly(sku=sku, week=f"26W0{i}", channel="电商", quantity=q, amount=a, source="test", evidence_id=f"{sku}{i}")
            for i, (q, a) in enumerate(pair, 2))


def test_own_brand_intersection_retains_mr04_denominator(sized):
    brand(sized, "AX")
    result = report(sized, brand="容声", channel="电商", portfolio_focus=None)
    assert result.method_version == "1.1" and result.portfolio_focus == "overview"
    assert result.question_id == "BA-04" and result.brand == "容声"
    assert [m.sku for m in result.roster] == ["A"]
    assert [result.category_coverage.members, result.market_coverage.members, result.portfolio_coverage.members] == [5, 5, 1]
    page, = result.channels
    study = read_market_study(sized)
    assert page.market == channel_sizes(study, market_members(study))[1]
    assert (page.own.current.units, page.market.current.units, page.current_units_share_pct) == (3, 8, Decimal("37.5"))
    assert page.current_revenue_share_pct == Decimal(30000) / Decimal("399.999")
    assert report(sized, brand="容声", market="厨房").market_coverage.members == 3
    assert report(sized, portfolio_focus=None).method_version == "1.0"
    with pytest.raises(ValueError, match="授权本品"):
        report(sized, brand="Y")
    with pytest.raises(ValueError, match="组合重点"):
        report(sized, view="size")
    with pytest.raises(ValueError):
        report(sized, brand="容声", market="厨房", fields=("M1",))
    forged = read_portfolio(sized, study, brand="容声", brand_universe=True)
    with pytest.raises(ValueError):
        contribution_ledgers(sized, study, forged, None)


def test_directions_survive_paging_swapped_models_and_conflicting_revenue(sized):
    pairs(sized, A=((50, 50000), (52, 52000)), B=((50, 50000), (40, 48100)))
    first = report(sized, channel="电商", limit=1)
    second = report(sized, channel="电商", offset=1, limit=1, version=first.version)
    page, = first.channels
    assert page.products[0].sku == "A" and second.channels[0].products[0].sku == "B"
    assert page.drivers == second.channels[0].drivers and page.next_offset == 1
    loss, gain, sales_loss, sales_gain = page.drivers
    assert (loss.gross, gain.gross, loss.net, sales_loss.gross, sales_gain.gross, sales_gain.net) == (10, 2, -8, 1900, 2000, 100)
    assert loss.leaders[0].sku == "B" and loss.leaders[0].evidence_ids == ("B2", "B3")
    assert "B型-1 -10台" in first.report.findings[1].detail and "量额方向相反" in first.report.findings[1].detail
    assert "不能证明替代" in first.gaps[-1]
    for sku, other in (("A", "B"), ("B", "A")):
        product = sized.catalog.products[sku]
        sized.catalog.products[sku] = product.model_copy(update={"model": other + "型-1"})
    lead = report(sized, channel="电商").channels[0].drivers[0].leaders[0]
    assert (lead.sku, lead.model, lead.delta) == ("B", "A型-1", -10)
    with pytest.raises(ValueError):
        report(sized, channel="电商", offset=2, version=first.version)
    with pytest.raises(ValueError):
        report(sized, offset=1, version=first.version)
    with pytest.raises(ValueError, match="固定原渠道"):
        report(sized, brand="A", offset=1, version=first.version)
    with pytest.raises(ValueError):
        report(sized, channel="电商", offset=1, version="changed")


def test_net_zero_and_third_place_ties(sized):
    pairs(sized, A=((10, 100), (0, 0)), B=((0, 0), (10, 100)))
    page, = report(sized, channel="电商").channels
    assert all(d.gross and d.net == 0 and d.leaders[0].direction_share_pct == 100 for d in page.drivers)
    assert [p.observed_turn for p in page.products] == ["observed_zero_now", "first_positive_in_window"]
    assert all(r.status == "unclassified" for r in page.band_changes)
    sized.catalog.grant = Grant(own=set("ABXYZ"), evidence=True)
    pairs(sized, **{s: ((10, 100), (n, 100)) for s, n in zip("ABXYZ", [1, 5, 6, 6, 6], strict=True)})
    page, = report(sized, channel="电商", limit=1).channels
    loss, gain, _, _ = page.drivers
    assert [(r.sku, r.rank, r.tie_count) for r in loss.leaders] == [
        ("A", 1, 1), ("B", 2, 1), ("X", 3, 3), ("Y", 3, 3), ("Z", 3, 3)]
    assert loss.gross == 26 and loss.leaders[2].direction_share_pct == Decimal(400) / 26
    assert gain.gross == 0 and not gain.leaders


@pytest.mark.parametrize("units,net", [(2, -2), (6, 2), (11, 7)])
def test_first_positive_can_coincide_with_loss_offset_or_joint_growth(sized, units, net):
    pairs(sized, A=((10, 1000), (units, 100 * units)), B=((0, 0), (6, 600)))
    sized.catalog.materials["B"] = (
        Material(kind="parameter", label="online_week", value="2026年01周", evidence_id="launch", source="test"),)
    result = report(sized, channel="电商", portfolio_focus="turn")
    page, = result.channels
    assert page.matched_change.units_delta == net
    assert next(r for r in page.order if r.sku == "B").first_positive_week == "26W03"
    assert next(r for r in result.members if r.sku == "B").online_cohort == "registered_before"
    changes = {r.label: r.matched_change.units_delta for r in page.groups if r.dimension == "observed_turn"}
    assert changes == {"first_positive_in_window": 6, "positive_in_both": units - 10}
    assert "不能认定替代" in result.follow_ups[2].answer


def test_against_ba05_same_channel_and_missing_weeks(four_weeks):
    args = dict(weeks=4, channel="平台电商")
    result = report(four_weeks, **args)
    page, = result.channels
    first = page.drivers[0].leaders[0]
    trend = read_business_performance(four_weeks, Selector(role="own", value="A"),
                                      channel="平台电商").total_trend.recent
    assert (first.previous, first.current) == (trend.previous.units, trend.current.units) == (40, 20)
    assert first.evidence_ids == trend.previous.evidence_ids + trend.current.evidence_ids
    assert page.opposite_metrics == ("units", "revenue") and page.band_changes is None
    assert "观察与可比方向相反" in result.report.findings[1].detail
    assert page.reporting_groups[1].skus == ("B",) and page.reporting_groups[1].previous.units is None
    assert page.products[1].first_positive.week == "26W05" and not page.products[1].matched_change
    rows = four_weeks.catalog.retail["A"]
    rows[-1] = rows[-1].model_copy(update={"amount": None})
    partial = report(four_weeks, **args).channels[0]
    assert partial.reporting_groups[3].skus == ("A",) and partial.reporting_groups[3].current.units == 20
    assert all(d.gross is None and d.net is None for d in partial.drivers)
    rows.pop()
    assert report(four_weeks, **args).channels[0].reporting_groups[3].current.observed_cells == 3
    del rows[4:]
    del four_weeks.catalog.retail["B"]
    prior = report(four_weeks, **args).channels[0]
    assert prior.reporting_groups[2].skus == ("A",) and prior.reporting_groups[4].skus == ("B",)
    assert prior.current_units_share_pct is None


def test_price_migration_and_zero_base_distinct_from_missing(sized):
    sized.catalog.materials["A"] = tuple(Material(kind="parameter", label="product_series", value=v,
                                                evidence_id=v, source="test") for v in ("-", "系列一", "系列二"))
    result = report(sized, channel="电商", portfolio_focus="band")
    assert not next(m.series for m in result.members if m.sku == "A")
    move, = result.channels[0].band_changes
    assert (move.sku, move.status, move.previous, move.current) == ("A", "moved", ("低",), ("高",))
    assert "换档不能证明调价效果" in result.report.findings[-1].detail
    outside = replace(sized, market_bands=sized.market_bands.model_copy(update={"period": "26W04"}))
    no_basis = report(outside, channel="电商").channels[0]
    assert no_basis.band_changes is None
    assert [g.label for g in no_basis.groups if g.dimension == "price_band"] == ["未分档"]
    missing = report(sized, channel="电商", weeks=2)
    assert not missing.windows.previous and all(d.gross is None for d in missing.channels[0].drivers)
    pairs(sized, A=((0, 0), (3, 300)))
    zero = report(sized, channel="电商", brand="A")
    assert "零基期" in zero.report.findings[1].detail
    assert zero.channels[0].drivers[1].gross == 3 and zero.channels[0].previous_units_share_pct is None


def test_mixed_band_accounts_each_week_only_once(four_weeks):
    bands = MarketBands(facts=four_weeks.scope.fact_manifest_hash,
                        battle=four_weeks.knowledge.versions["battlefield"].manifest_sha256,
                        summary_sha256="a" * 64, config_sha256="b" * 64, period="26W02", channels=["平台电商"],
                        cuts={"厨房": [100]}, labels={"厨房": ["低", "高"]})
    four_weeks.catalog.retail["A"][0] = four_weeks.catalog.retail["A"][0].model_copy(update={"amount": Decimal(999)})
    mixed = report(replace(four_weeks, market_bands=bands), weeks=4).channels[0]
    assert mixed.band_changes[0].status == "mixed"
    assert sum(g.matched_change.units_delta for g in mixed.groups
               if g.dimension == "price_band" and g.matched_change) == -20


def test_reject_swapped_sources_even_when_totals_unchanged(sized):
    study = read_market_study(sized)
    p = read_portfolio(sized, study, channel="电商")
    page, = p.channels
    a, b = page.products
    wrong = a.model_copy(update={"evidence_ids": b.evidence_ids})
    bad = page.model_copy(update={"products": (wrong, b)})
    with pytest.raises(ValueError, match="机型"):
        contribution_ledgers(sized, study, p.model_copy(update={"channels": (bad,)}), "电商")
    rows = list(study.observations)
    rows[-1] = rows[-1].model_copy(update={"evidence_id": "wrong"})
    stale = study.model_copy(update={"observations": tuple(rows)})
    with pytest.raises(ValueError, match="周事实"):
        contribution_ledgers(sized, stale, read_portfolio(sized, stale), None)


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_portfolio_mcp_to_manager_and_original_followups(four_weeks):
    brand(four_weeks, "ABX")
    rows = four_weeks.catalog.retail["A"]
    rows.extend(r.model_copy(update={"channel": "专业电商", "evidence_id": "other" + r.week,
                                     "quantity": Decimal(0 if i < 4 else 4), "amount": Decimal(0 if i < 4 else 400)})
                for i, r in enumerate(tuple(rows)))

    async def receipts():
        cases, replies = [], []
        async with client(cli.application(four_weeks, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == "get_market_size")
            original = dict(BASE, weeks=4, brand="容声")
            for options in [{}, {"brand": None}, {"weeks": 5}, {"portfolio_focus": "turn"},
                            {"channel": "平台电商", "limit": 1}, {"market": "厨房", "portfolio_focus": "band"},
                            {"channel": "平台电商", "limit": 1, "offset": 1, "version": four_weeks.version}]:
                args = {k: v for k, v in (original | options).items() if v is not None}
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content
                cases.append((args, result.structuredContent))
            data = cases[0][1]
            validate(data, tool.outputSchema)
            denied = await session.call_tool(tool.name, dict(original, brand="Y"))
            assert denied.isError
            for item in data["follow_ups"]:
                follow = dict(analysis_id=data["analysis_id"], question=item["question"])
                result = await session.call_tool(tool.name, dict(original, version=data["version"],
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
        import { createHandler } from "../feishu-expert/index.mjs";
        import { skillInstructions } from "./runtime.mjs";
        const { default: study } = await import("./studies/BA-04.mjs");
        const [cases, replies] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, data] of cases) {
            assert.equal(study.verify(data, { args }), true);
            const primary = study.present(data).primary;
            assert.ok(primary.includes(data.report.findings[1]));
            if (args.portfolio_focus === "band") assert.ok(primary.includes(data.report.findings[8]));
        }
        const [args, data] = cases[0];
        for (const change of [
            d => d.channels[1].drivers[0].leaders[0].model = "B型-1",
            d => d.channels[1].drivers[0].leaders[0].tie_count++,
            d => d.channels[1].drivers[0].leaders[0].evidence_ids.reverse(),
            d => d.channels[0].products.reverse(),
            d => d.channels[0].order.reverse(),
            d => d.channels[1].reporting_groups[1].previous.units = "0",
            d => d.channels[1].market.current.units = "68",
            d => d.channels[0].groups[0].evidence_ids.push("wrong"),
            d => d.channels[1].own.channel = "专业电商",
            d => d.channels[0].next_offset = 1,
            d => d.roster[0].brand = "海尔",
            d => d.members[0].sku = "X",
            d => d.windows.previous.reverse(),
            d => d.summary += "已替代",
            d => d.gaps.pop(),
            d => d.report.findings[2].evidence_refs = d.report.findings[3].evidence_refs,
            d => d.provenance.evidence[2].field_path = "/channels/0/drivers/1",
            d => d.follow_ups[0].answer = "换答",
            d => d.follow_ups[0].evidence_refs = d.follow_ups[1].evidence_refs,
            d => d.version = "other",
        ]) {
            const bad = structuredClone(data);
            change(bad);
            assert.throws(() => study.verify(bad, { args }), String(change));
        }
        for (const patch of [{channel:"专业电商"}, {weeks:3}, {brand:"甲"}, {brand:null}, {view:"size"},
                             {portfolio_focus:"units_up"}, {limit:1}, {market:"厨房"}, {version:"stale"}])
            assert.throws(() => study.verify(data, { args: { ...args, ...patch } }));
        const signal = new AbortController().signal;
        const ask = draft => dispatch("容声冰箱组合减量主要出在哪几款？", signal, {
            read(tool, query) {
                assert.equal(tool, "get_market_size");
                assert.deepEqual(query, args);
                return captureReceipt(tool, query, structuredClone(data));
            },
            pick(skill, payload) {
                assert.equal(skill, "catforge-business-performance");
                assert.equal(payload.study, "BA-04");
                assert.match(skillInstructions(skill, payload.study), /BA-04 产品组合/);
                assert.doesNotMatch(JSON.stringify(payload), /evidence_ids|analysis_id|member_sha256/);
                return draft;
            },
        });
        const brief = await ask("PICK 1 1 3");
        assert.equal(brief.question, "BA-04");
        assert.equal(brief.actionSource, "agent");
        assert.equal((await ask("PICK 9 9 9")).actionSource, "default");
        const card = JSON.stringify(managerCard(brief));
        for (const word of ["容声授权本品", "专业电商增减与覆盖", "平台电商增减与覆盖", "观察与可比方向相反",
                            "A型-1 -20台", "A型-1 +16台", "仅本期1款", "不能证明替代",
                            "观察到48台、3,600元，不能计作增减"]) assert.ok(card.includes(word), word);
        const proof = followEvidence(brief);
        assert.ok(proof && brief.followUps[0].question === data.follow_ups[2].question);
        const cards = [], prompts = [];
        const handler = createHandler({agentId:"expert"}, {
            async ask(_, prompt) { prompts.push(prompt); return brief; },
            async bind() { return {bound:true}; },
            async follow(_, scope, card, choice, signal) {
                assert.equal(card, "om_1_card");
                return resolveFollow(proof, choice, signal, () => assert.fail());
            },
            async send(_, id, card) { cards.push(card); return id + "_card"; },
        });
        const sendMock = text => handler({sendPolicy:"allow", ctx:{
            Provider:"feishu", ChatType:"direct", SenderId:"reader", To:"test",
            SessionKey:"agent:expert:feishu:mock", CommandBody:text, MessageSid:"om_" + (cards.length + 1),
        }}, {cfg:{channels:{feishu:{}}}, recordProcessed(){}, markIdle(){},
            dispatcher:{sendFinalReply:() => assert.fail()}});
        const prompt = "容声冰箱组合减量主要出在哪几款？";
        await sendMock(prompt);
        await sendMock("1");
        assert.deepEqual(prompts, [prompt]);
        assert.equal(JSON.stringify(cards[0]), card);
        assert.ok(JSON.stringify(cards[1]).includes(brief.followUps[0].answer));
        for (const [i, item] of brief.followUps.entries()) {
            const selection = {number:i + 1, question:item.question};
            const source = replies.find(r => r.reply.question === item.question);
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
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
