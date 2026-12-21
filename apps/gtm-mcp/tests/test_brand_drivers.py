"""Synthetic BA-01 ledgers. Prices, models and attributed outcomes are test inputs."""

import asyncio
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.brand_performance import read_brand_performance
from catforge_gtm.market_size import read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.product_diagnosis import read_diagnosis
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_portfolio_contributions import brand, pairs
from test_product_diagnosis import OWN, with_history
from test_transport import client


QUERY = dict(category_code="REFRIGERATOR", brand="容声", view="brand_performance")


def _report(snapshot, **kwargs):
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**(QUERY | {"channel": "电商"} | kwargs)))


def _shrinking(snapshot, competitor=360000):
    brand(snapshot, "AB")
    pairs(snapshot, A=[(50, 50000), (35, 35000)], B=[(50, 50000), (55, 55000)],
          X=[(400, Decimal("455555.56")), (400, competitor)])
    return snapshot


def test_same_brand_decline_opposite_market_instructions_and_pages(sized):
    data = _report(_shrinking(sized), limit=1)
    c, = data.channels
    _, revenue = c.drivers
    assert c.matched.market_skus == 3 and c.matched.brand_skus == 2
    assert revenue.net == -10000 and revenue.reconciled and revenue.larger == "market"
    assert round(revenue.market_effect, 2) == -19000 and round(revenue.share_effect, 2) == 9000
    assert revenue.offsetting and round(revenue.expected_at_old_share, 2) == 81000
    assert "缩额但份额回升" in data.summary
    assert c.next_offset == 1 and c.products[0].sku == "A"
    assert [d.gross for d in c.contributions] == [15, 5, 15000, 5000]
    assert "系列未知" in data.report.findings[3].detail
    assert "5,000.00元" in data.follow_ups[1].answer
    assert [p.sku for p in c.mix.products] == ["A", "B"]
    assert any(e.field_path == "/channels/0/contributions" for e in data.provenance.evidence)
    second = _report(sized, limit=1, offset=1, version=data.version)
    assert second.channels[0].products[0].sku == "B" and second.channels[0].next_offset is None
    assert second.summary == data.summary and second.report.findings == data.report.findings
    assert second.analysis_id != data.analysis_id and second.follow_ups == data.follow_ups
    assert c.contributions == second.channels[0].contributions
    with pytest.raises(ValueError, match="超出"):
        _report(sized, limit=1, offset=2, version=data.version)
    changed = _report(_shrinking(sized, 510000))
    rev = changed.channels[0].drivers[1]
    assert rev.net == revenue.net and rev.larger == "share" and rev.offsetting
    assert round(rev.market_effect, 2) == 8000 and round(rev.share_effect, 2) == -18000
    assert "先核主要降额款" in changed.summary


def test_constant_prices_real_mix_and_offset(sized):
    brand(sized, "AB")
    pairs(sized, A=[(2, 2000), (1, 1000)], B=[(2, 4000), (3, 6000)])
    c, = _report(sized).channels
    assert c.mix.average_delta == c.mix.mix_effect == 250 and c.mix.price_effect == 0
    assert c.mix.volume_revenue == 0 and c.mix.mix_revenue == 1000
    pairs(sized, B=[(2, 4000), (3, 5000)], X=[(1, 1500), (1, 3000)])
    result = _report(sized)
    c, = result.channels
    assert c.mix.average_delta == 0 and c.mix.mix_effect == 250
    assert round(c.mix.price_effect, 2) == -250 and "抵消" in result.report.findings[2].detail
    assert c.drivers[1].larger == "tie" and c.drivers[1].offsetting and c.drivers[1].net == 0
    assert "销额持平" in result.summary
    assert c.contributions[2].gross == c.contributions[3].gross == 1000
    pairs(sized, A=[(2, 2000), (0, 0)])
    c, = _report(sized).channels
    assert c.mix.status == "missing_price" and c.mix.unavailable_skus == ("A",)
    a = next(p for p in c.mix.products if p.sku == "A")
    assert a.current_weight == 0 and a.current_price is None
    assert c.mix.price_effect is None and c.mix.mix_effect is None


def test_retain_full_fact_brand_and_ties_under_mixed_ownership(sized):
    brand(sized, "ABX")
    pairs(sized, A=[(5, 100), (3, 80)], B=[(5, 100), (3, 80)], X=[(1, 10), (3, 80)])
    data = _report(sized)
    c, = data.channels
    assert data.brand_members == 3 and data.brand_own_members == 2
    assert c.drivers[1].net == 30 and c.drivers[0].net == -2 and "量额反向" in data.summary
    assert [(p.sku, p.rank, p.tie_count, p.direction_share_pct) for p in c.contributions[2].leaders] == [
        ("A", 1, 2, 50), ("B", 1, 2, 50)]
    assert "并列首位" in data.report.findings[3].detail
    assert c.mix.products[0].sku == "X" and not c.mix.products[0].own
    own = _report(sized, view="portfolio", portfolio_focus="revenue_down")
    assert own.portfolio_coverage.members == 2 and own.channels[0].matched_change.revenue_delta == -40
    assert c.market == own.channels[0].market


def test_distinguish_zero_missing_and_first_period(sized):
    brand(sized, "X")
    c, = _report(sized, channel="另渠道").channels
    assert c.drivers[1].net == 140 and c.drivers[1].market_before == 0
    assert not c.drivers[1].reconciled and c.drivers[1].market_effect is None
    assert c.matched.units_growth_pct is None and c.mix.status == "missing_price"
    first = _report(sized, week="26W01", channel="另渠道")
    assert not first.windows.previous and first.channels[0].previous_position is None
    assert first.channels[0].mix.status == "no_matched" and "缺齐报" in first.summary
    detail = _report(sized)
    assert detail.brand_own_members == 0 and detail.channels[0].drivers[1].net is None
    pairs(sized, X=[(0, 0), (4, 80)])
    c, = _report(sized).channels
    assert c.drivers[1].reconciled and c.drivers[1].market_effect == 0 and c.drivers[1].share_effect == 80
    assert c.matched.revenue_growth_pct is None
    no_member = _report(sized, brand="Y", market="厨房")
    assert not no_member.brand_members and "无授权成员" in "".join(no_member.gaps)


def test_ba06_decline_rank_and_share_match_entire_roster(sized):
    snapshot = with_history(sized)
    brand(snapshot, "AB")
    snapshot.catalog.retail["B"] = tuple(
        r.model_copy(update={"amount": Decimal(200)}) if r.week > "26W04" else r
        for r in snapshot.catalog.retail["B"])
    diagnosis = read_diagnosis(snapshot, OWN, channel="电商").channels[0].brand
    c, = _report(snapshot, weeks=4, limit=1).channels
    assert c.products[0].sku == "B"
    a = next(p for p in c.mix.products if p.sku == "A")
    assert a.revenue_rank == diagnosis.product_decline_rank == 2
    assert round(a.revenue_direction_pct, 8) == round(diagnosis.decline_contribution_pct, 8)


def test_observed_change_contradicts_matched_and_invalid_evidence(sized):
    brand(sized, "AB")
    pairs(sized, A=[(5, 500), (3, 300)], X=[(1, 100), (1, 100)])
    sized.catalog.retail["B"] = (sized.catalog.retail["B"][0].model_copy(update={"amount": Decimal(1500)}),)
    data = _report(sized)
    c, = data.channels
    assert c.drivers[1].opposite_share and c.drivers[1].opposite_amount and "先核报送名单" in data.summary
    assert c.reporting[1].skus == ("B",)
    study = read_market_study(sized)
    with pytest.raises(ValueError, match="周行"):
        read_brand_performance(sized, study.model_copy(update={"observations": study.observations[:-1]}), "容声")
    changed = study.market_map.model_copy(update={"members": study.market_map.members[:-1]})
    with pytest.raises(ValueError, match="授权成员"):
        read_brand_performance(sized, study.model_copy(update={"market_map": changed}), "容声")
    with pytest.raises(ValueError):
        _report(sized, fields=["M1"], market="厨房")


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required for host receipt checks")
def test_brand_drivers_via_mcp_and_manager_card(sized):
    async def receipts():
        snapshot = with_history(sized)
        brand(snapshot, "AB")
        for sku, rows in snapshot.catalog.retail.items():
            snapshot.catalog.retail[sku] = rows + tuple(
                r.model_copy(update={"channel": "另渠道", "evidence_id": "other:" + r.evidence_id})
                for r in rows if r.week >= "26W05" or sku == "X")
        cases, replies = [], []
        async with client(cli.application(snapshot, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)

            async def read(**options):
                args = QUERY | {"weeks": 4} | options
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content[0].text[:160]
                return args, result.structuredContent

            cases.append(await read())
            data = cases[0][1]
            validate(data, tool.outputSchema)
            for q in data["follow_ups"]:
                _, again = await read(version=data["version"], ai=False, follow_up=dict(
                    analysis_id=data["analysis_id"], question=q["question"]))
                assert again["reply"] == q
                replies.append(again)
            cases.append(await read(market="厨房", channel="电商", limit=1))
            cases.append(await read(market="厨房", channel="电商", limit=1, version=data["version"], offset=1))
            cases.append(await read(weeks=1, week="26W01"))
            cases.append(await read(weeks=2, week="26W08", compare_week="26W03", brand="X"))
            cases.append(await read(market="厨房", brand="Y"))
            for invalid in [dict(channel="门店"), dict(brand="未登记的品牌"), dict(market="厨房", fields=["M1"]),
                            dict(version="wrong"), dict(offset=1), dict(compare_week="26W07"), dict(weeks=14)]:
                assert (await session.call_tool(tool.name, QUERY | {"weeks": 4} | invalid)).isError
        return cases, replies

    script = """
        import { readFileSync } from "node:fs";
        import assert from "node:assert/strict";
        import { dispatch } from "./dispatch.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import { skillInstructions } from "./runtime.mjs";
        const { default: study } = await import("./studies/BA-01.mjs");
        const [cases, replies] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, data] of cases) assert.equal(study.verify(data, {args}), true);
        const [args, data] = cases[0];
        for (const change of [
          d => d.version = "wrong", d => d.brand_name = "另牌", d => d.brand_own_members = 0,
          d => d.windows.previous.reverse(), d => d.weekly_edition.version = "wrong",
          d => d.channels[1].market.growth.current_units = "1", d => d.channels[1].drivers.reverse(),
          d => d.channels[1].drivers[1].market_effect = "0", d => d.channels[1].mix.price_effect = "0",
          d => d.channels[1].mix.products.reverse(), d => d.channels[1].contributions.reverse(),
          d => d.channels[1].products[0].evidence_ids.pop(), d => d.channels[1].next_offset = 1,
          d => d.channels[1].matched.revenue_share_delta_pp = "99", d => d.members[0].model = "换款",
          d => d.provenance.evidence[0].field_path = "/channels/1/matched",
          d => d.report.findings[0].evidence_refs = d.report.findings[5].evidence_refs,
          d => d.follow_ups[2].answer = "换答", d => d.gaps.pop(),
        ]) {
          const bad = structuredClone(data);
          change(bad);
          assert.throws(() => study.verify(bad, {args}));
        }
        for (const patch of [{brand:"其他"}, {channel:"平台电商"}, {version:"old"}, {fields:["M1"]}, {market:"厨房"},
          {category_code:"TV"}, {week:"26W07"}, {weeks:2}, {view:"size"}, {offset:1}])
          assert.throws(() => study.verify(data, {args:{...args, ...patch}}));
        const signal = new AbortController().signal;
        const ask = draft => dispatch("容声冰箱增长靠大盘、份额还是产品结构？", signal, {
          read(tool, query) {
            assert.equal(tool, "get_market_size");
            assert.deepEqual(query, args);
            return captureReceipt(tool, query, structuredClone(data));
          },
          pick(skill, input) {
            assert.equal(skill, "catforge-business-performance");
            assert.equal(input.study, "BA-01");
            assert.match(skillInstructions(skill, input.study), /BA-01 品牌经营表现与增长来源/);
            assert.doesNotMatch(JSON.stringify(input), /product_sha256|weekly_edition|evidence_ids|analysis_id/);
            return draft;
          },
        });
        const brief = await ask("PICK 1 1 3");
        assert.equal(brief.question, "BA-01");
        assert.equal(brief.actionSource, "agent");
        assert.equal((await ask("PICK 9 9 9")).actionSource, "default");
        const card = JSON.stringify(managerCard(brief));
        for (const term of ["容声", "缺齐报", "大盘项", "份额项", "来源", "结构项", "成交价项",
          "增额合计", "减额合计", "缺跨品类", "不能相加"]) assert.ok(card.includes(term), term);
        assert.doesNotMatch(card, /product_sha256|weekly_edition|analysis_id/);
        const proof = followEvidence(brief);
        assert.ok(proof && brief.followUps[0].question === data.follow_ups[2].question);
        assert.equal(brief.followUps.length, 3);
        for (const [i, item] of brief.followUps.entries()) {
          const choice = {number:i+1, question:item.question};
          const source = replies.find(r => r.reply.question === item.question);
          const read = (tool, query) => {
            assert.deepEqual(query, {...args, version:data.version, ai:false,
              follow_up:{analysis_id:data.analysis_id, question:item.question}});
            return captureReceipt(tool, query, structuredClone(source));
          };
          assert.deepEqual(await resolveFollow(proof, choice, signal, () => assert.fail()), item);
          assert.deepEqual(await resolveFollow(structuredClone(proof), choice, signal, read), item);
          const changed = await resolveFollow(structuredClone(proof), choice, signal, (tool, query) => {
            const bad = structuredClone(source);
            bad.reply.answer = "换答";
            return captureReceipt(tool, query, bad);
          });
          assert.ok(changed.clarification);
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
