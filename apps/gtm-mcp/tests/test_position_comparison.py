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
from catforge_gtm.catalog import Selector, Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.market_report import MarketRequest, get_market_map
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.product_position import ProductPosition, position_from_study, read_product_position
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_transport import client


def ledger(sized, **sales):
    weeks = tuple(f"26W{i:02d}" for i in range(1, len(sales["X"]) + 1))
    for sku, values in sales.items():
        sized.catalog.retail[sku] = tuple(
            Weekly(sku=sku, channel="专业电商", week=week, quantity=pair[0], amount=pair[1],
                   evidence_id=f"test:{sku}:{week}", source="test")
            for week, pair in zip(weeks, values, strict=True) if pair is not None)
    return replace(sized, market_bands=None, weekly_edition=sized.weekly_edition.model_copy(update={"weeks": weeks}))


def position(snap, weeks=1, sku="X"):
    return read_product_position(snap, sku, SizingFilter(weeks=weeks), channel="专业电商", position_comparison=True)


@pytest.fixture
def divergent(sized):
    return ledger(sized, X=[(10, 100), (8, 110)], A=[(20, 110), (3, 90)], B=[(20, 110), (3, 300)])


def test_exact_ranks_and_conflicts(divergent):
    p = position(divergent)
    assert p == ProductPosition.model_validate_json(p.model_dump_json())
    first, a, b = p.places
    assert p.role == "competitor" and first.size.current.units == 14 and first.size.previous.units == 50
    assert p.retail[0].previous.units == 10 and p.retail[0].retail.units == 8
    c = first.comparison
    assert c.status == "comparable" and c.opposite_metrics
    assert c.units.product_change == -2 and c.units.fixed_pp > 0 and c.units.conflicts == ("sales_share",)
    assert (c.units.previous.fixed_rank, c.units.current.fixed_rank, c.units.rank_gain) == (3, 1, 2)
    assert c.revenue.rank_gain == 1 and c.revenue.fixed_pp == Decimal("-9.25")
    assert c.revenue.conflicts == ("sales_share", "rank_share")
    assert c.revenue.previous.fixed_sha256 == c.revenue.current.fixed_sha256
    assert position(divergent, sku="A").places[0].comparison.units.previous.fixed_rank == 1
    assert a.comparison.status == b.comparison.status == "no_peers"
    assert a.comparison.units.fixed_pp is None and b.comparison.revenue.rank_gain is None
    assert a.size.current.units == b.size.current.units == 8
    legacy = read_product_position(divergent, "X").model_dump()
    assert "previous" not in legacy["retail"][0] and "comparison" not in legacy["places"][0]


def test_rank_before_rounding_and_zero(sized):
    first = position(ledger(sized, X=[(0, 0), (1, 100)], A=[(1, 100), (1, Decimal("100.001"))],
                            B=[(2, 100), (1, 100)])).places[0]
    assert first.revenue_rank == 2 and first.units_rank == 1
    assert first.comparison.units.previous.fixed_share_pct == 0 and first.comparison.units.fixed_pp > 0
    c = position(ledger(sized, X=[(0, 0), (1, 100)], A=[(0, 0), (2, 200)], B=[None, None])).places[0].comparison
    assert c.revenue.previous.observed_share_pct is None and c.revenue.previous.fixed_share_pct is None
    assert c.revenue.rank_gain is None and c.revenue.fixed_pp is None


def test_roster_changes_even_with_same_count(sized):
    result = position(ledger(sized, X=[(1, 100), (2, 200)], A=[(2, 200), None], B=[None, (5, 500)]))
    m = result.places[0].comparison.units
    assert (m.entered, m.exited) == (1, 1) and m.current.ranked_skus == m.previous.ranked_skus == 2
    assert m.current.ranked_sha256 != m.previous.ranked_sha256
    assert m.observed_pp < 0 and m.fixed_pp is None


def test_coverage_reversal_partial_does_not_rank(sized):
    data = ledger(sized, X=[(3, 30)] * 4, A=[(7, 70)] * 2 + [(2, 20)] * 2, B=[None] * 3 + [(20, 200)])
    first = position(data, weeks=2).places[0]
    m = first.comparison.units
    assert m.observed_pp == -10 and m.fixed_pp == 30 and m.conflicts == ("coverage_share",)
    assert first.units_rank == 1 and first.ranked_units_skus == 2 and first.units_share_pct == 20
    assert first.size.growth.current_units == 10 and first.size.current.units == 30


@pytest.mark.parametrize("missing", ["units", "revenue"])
def test_incomplete_per_metric(sized, missing):
    gap = (None, 30) if missing == "units" else (3, None)
    p = position(ledger(sized, X=[(3, 30)] * 3 + [gap], A=[(2, 20)] * 4, B=[None] * 4), weeks=2)
    c = p.places[0].comparison
    assert c.status == "incomplete" and c.units.fixed_pp is c.revenue.fixed_pp is None
    assert getattr(c, missing).current.observed_rank is None
    assert getattr(c, "units" if missing == "revenue" else "revenue").current.observed_rank == 1


def test_no_previous_unassigned_and_stale_study(sized):
    p = read_product_position(sized, "B", SizingFilter(weeks=2), channel="电商", position_comparison=True)
    assert p.retail[0].previous is None and len(p.places) == 1
    assert p.places[0].comparison.status == "no_previous" and p.places[0].comparison.units.entered is None
    unassigned = read_product_position(sized, "Y", position_comparison=True)
    assert len(unassigned.retail) == 2 and not unassigned.places
    study = read_market_study(sized)
    incomplete = study.market_map.model_copy(update={"members": study.market_map.members[:-1]})
    with pytest.raises(ValueError, match="成员"):
        position_from_study(sized, study.model_copy(update={"market_map": incomplete}), "X", position_comparison=True)
    rows = tuple(row.model_copy(update={"evidence_id": "wrong"}) if row.sku == "X" else row
                 for row in study.observations)
    with pytest.raises(ValueError, match="证据"):
        position_from_study(sized, study.model_copy(update={"observations": rows}), "X", position_comparison=True)


def rename(sized, sku, model):
    catalog = sized.catalog
    catalog.products[sku] = catalog.products[sku].model_copy(update={"model": model, "brand": "样牌"})


def peer_fields(data):
    product = data.knowledge.profiles["X"]
    peer = data.knowledge.profiles["A"]
    peer.memberships.extend(m.model_copy(update={"sku": "A"}) for m in product.memberships if m.field)


def test_opposite_fields_and_priority(divergent):
    peer_fields(divergent)
    q = MarketRequest(category_code="REFRIGERATOR", view="position", sku="X", channel="专业电商",
                      position_comparison=True)
    result = get_market_map({"REFRIGERATOR": divergent}, q)
    base, first, second = result.places
    assert base.comparison.revenue.fixed_pp < 0 < first.comparison.revenue.fixed_pp
    assert first.comparison.revenue.fixed_pp == second.comparison.revenue.fixed_pp
    _, lead, chosen, alert, rest = result.report.findings
    assert "主问" in lead.label and "本款销量减少但份额上升" in lead.detail
    assert "核对" in chosen.label and "M1" in chosen.label and "M2" in rest.label
    assert "其他战场反例" in alert.label and "M2" in alert.detail and "基础市场反向" in alert.detail
    refs = {e.evidence_id: e.field_path for e in result.provenance.evidence}
    assert [refs[key] for key in alert.evidence_refs] == ["/places/0", "/retail/0", "/places/2"]


def test_small_change_is_not_a_tie(sized):
    data = ledger(sized, X=[(1, 100), (1, Decimal("100.001"))], A=[(1, 100)] * 2, B=[None] * 2)
    q = MarketRequest(category_code="REFRIGERATOR", view="position", sku="A", channel="专业电商",
                      position_comparison=True)
    result = get_market_map({"REFRIGERATOR": data}, q)
    assert result.places[0].comparison.revenue.rank_gain == -1
    assert "降不足0.01个百分点" in result.text() and "净退1名" in result.text()


def test_explicit_field_and_selection(divergent):
    rename(divergent, "X", "XY-505A")
    args = dict(category_code="REFRIGERATOR", sku="样牌505", channel="专业电商", lookup="model",
                view="position", position_comparison=True)
    read = lambda **updates: get_market_map({"REFRIGERATOR": divergent}, MarketRequest(**(args | updates)))
    data = read()
    assert data.product.sku == "X" and data.product.model == "XY-505A"
    assert read(sku="XY-505A").analysis_id == data.analysis_id
    assert "同款量额份额反向" in data.summary and "名次与份额反向" in data.text()
    named = read(position_field="M2", position_metric="units")
    assert "温控" in named.summary and named.places == data.places and named.analysis_id != data.analysis_id
    assert "M2" in named.report.findings[1].label and "观察量" in named.report.findings[1].detail
    assert read(sku="Y", lookup="sku").gaps and not read(sku="Y", lookup="sku").places
    for bad in (dict(position_field="OTHER"), dict(week="26W02", compare_week="26W02"), dict(view="space"),
                dict(position_comparison=False, position_metric="units"), dict(position_comparison="true")):
        with pytest.raises(ValueError):
            read(**bad)
    for bad in (dict(sku="X"), dict(sku="样牌505B"), dict(category_code="TV"), dict(channel="其他")):
        with pytest.raises(RoutingError):
            read(**bad)
    rename(divergent, "A", "XY-505A")
    with pytest.raises(RoutingError):
        read(sku="XY-505A")


def test_round_trip_selection_and_followup(divergent):
    rename(divergent, "X", "XY-505A")
    rename(divergent, "A", "XY-505B")

    async def run():
        async with client(cli.application(divergent, "fixture")) as session:
            args = dict(category_code="REFRIGERATOR", sku="样牌505", lookup="model", channel="专业电商",
                        view="position", position_comparison=True)
            tool = cli.MARKET
            validate(args, tool.inputSchema)
            result = await session.call_tool(tool.name, args)
            assert not result.isError, result.content
            pick = result.structuredContent
            validate(pick, tool.outputSchema)
            assert pick["status"] == "choose_model" and {x["sku"] for x in pick["options"]} == {"X", "A"}
            assert (await session.call_tool(tool.name, dict(args, version="stale"))).isError
            args.update(sku="XY-505A", version=pick["options"][0]["version"])
            response = await session.call_tool(tool.name, args)
            assert not response.isError, response.content
            data = response.structuredContent
            validate(data, tool.outputSchema)
            assert data["retail"][0]["previous"]["revenue"] == "100"
            assert data["places"][0]["comparison"]["units"]["rank_gain"] == 2
            refs = {e["evidence_id"]: e["field_path"] for e in data["provenance"]["evidence"]}
            assert [refs[k] for k in data["report"]["findings"][1]["evidence_refs"]] == ["/places/0", "/retail/0"]
            for entry in data["follow_ups"]:
                follow = dict(analysis_id=data["analysis_id"], question=entry["question"])
                reply = await session.call_tool(tool.name, dict(args, follow_up=follow))
                assert reply.structuredContent["reply"] == entry
            changed = dict(args, follow_up=follow, sku="XY-505B")
            assert (await session.call_tool(tool.name, changed)).isError

    asyncio.run(run())


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_position_receipts_and_cards(sized):
    rename(sized, "X", "XY-505A")
    rename(sized, "A", "XY-505B")
    rename(sized, "B", "XY-600C")
    rename(sized, "Y", "XY-900D")
    data = ledger(sized, X=[(10, 100)] * 4 + [(8, 110)] * 4,
                  A=[(20, 110)] * 4 + [(3, 90)] * 4, B=[(20, 110)] * 4 + [(3, 300)] * 4)
    peer_fields(data)
    more = tuple(r.model_copy(update={"channel": "平台电商", "amount": None,
                                      "evidence_id": "platform:" + r.evidence_id}) for r in data.catalog.retail["X"])
    data.catalog.retail["X"] += more

    own = read_business_performance(data, Selector(role="competitor", value="X"))
    report = read_product_position(data, "X", SizingFilter(weeks=4), position_comparison=True)
    assert report.weekly_edition == own.weekly_edition and report.version == own.version
    for channel in report.retail:
        recent = own.channel_trends[channel.channel].recent
        assert (channel.retail, channel.previous) == (recent.current, recent.previous)
    for place in report.places:
        request = SizingRequest(category_code="REFRIGERATOR", market="厨房", dimension="sku",
                                fields=[place.field] if place.field else [], channel=place.size.channel,
                                weeks=4, period_comparison=True)
        market = get_market_size({"REFRIGERATOR": data}, request)
        page, = market.channels
        assert report.windows == market.windows and report.version == market.version
        assert (page.previous, page.current, page.growth, page.evidence_sha256) == (
            place.size.previous, place.size.current, place.size.growth, place.size.evidence_sha256)

    async def receipts():
        cases, replies = [], []
        async with client(cli.application(data, "fixture")) as session:
            original = dict(category_code="REFRIGERATOR", view="position", lookup="model", sku="XY-505A",
                            channel="专业电商", weeks=4, position_comparison=True, position_metric="revenue")
            for update in [{}, {"channel": None}, {"channel": "平台电商"}, {"weeks": 5}, {"sku": "XY-900D"},
                           {"sku": "样牌600"}, {"position_field": "M2", "position_metric": "units"},
                           {"week": "26W08", "compare_week": "26W03", "weeks": 2}, {"sku": "样牌505"}]:
                args = original | update
                result = await session.call_tool(cli.MARKET.name, args)
                assert not result.isError, result.content
                cases.append([args, result.structuredContent])
            first = cases[0][1]
            for item in first["follow_ups"]:
                follow = dict(analysis_id=first["analysis_id"], question=item["question"])
                result = await session.call_tool(cli.MARKET.name, dict(original, version=first["version"], ai=False,
                                                                        follow_up=follow))
                assert not result.isError and result.structuredContent["reply"] == item
                replies.append(result.structuredContent)
        return cases, replies

    script = """
        import assert from "node:assert/strict";
        import { readFileSync } from "node:fs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { continueWith, dispatch } from "./dispatch.mjs";
        import study from "./studies/MR-05.mjs";
        const [cases, replies] = JSON.parse(readFileSync(0, "utf8"));
        const [alias, selection] = cases.pop();
        for (const [args, row] of cases) assert.equal(study.verify(row, { args }), true);
        const [args, data] = cases[0];
        for (const mutate of [
          d => d.places.pop(), d => d.places.reverse(), d => d.product.fields.reverse(), d => d.role = "own",
          d => d.retail[0].retail.units = "0", d => d.retail[0].previous.evidence_ids.pop(),
          d => d.windows.previous.reverse(), d => d.retail[0].channel = "平台电商",
          d => d.places[0].comparison.units.current.fixed_rank++,
          d => d.places[0].size.growth.current_revenue = "0",
          d => d.places[0].comparison.units.previous.fixed_sha256 = "a".repeat(64),
          d => d.report.findings[1].evidence_refs = d.report.findings[2].evidence_refs,
          d => d.follow_ups[0].answer = "换答", d => d.follow_ups[0].evidence_refs = d.follow_ups[1].evidence_refs,
          d => d.provenance.evidence[2].field_path = "/retail/1", d => d.version = "wrong",
          d => d.gaps.push("虚构限制"),
        ]) {
          const changed = structuredClone(data);
          mutate(changed);
          assert.throws(() => study.verify(changed, { args }));
        }
        for (const patch of [{ sku: "XY-505B" }, { view: "space" }, { weeks: 2 }, { channel: "平台电商" },
              { position_metric: "units" }, { version: "stale" }, { position_field: "M1" }])
          assert.throws(() => study.verify(data, { args: { ...args, ...patch } }));
        const signal = new AbortController().signal;
        const prompt = "冰箱 样牌505 在专业电商的市场位置变了吗？";
        const select = await dispatch(prompt, signal, {
          read(tool, query) {
            assert.equal(tool, "get_market_map");
            assert.deepEqual(query, alias);
            return captureReceipt(tool, query, selection);
          },
        });
        const resume = continueWith(select, "样牌 XY-505A");
        const selected = prompt.replace("样牌505", "样牌 XY-505A");
        const ops = {
          read(tool, query) {
            assert.deepEqual(query, { ...args, version: data.version });
            return captureReceipt(tool, query, structuredClone(data));
          },
          pick(skill, payload) {
            assert.equal(skill, "catforge-market-map");
            assert.equal(payload.study, "MR-05");
            return "PICK 0 1 1";
          },
        };
        const brief = await dispatch(selected, signal, ops, resume);
        assert.equal(brief.actionSource, "agent");
        const card = JSON.stringify(managerCard(brief));
        for (const s of ["专业电商", "26W05至26W08", "同款量额份额反向", "名次与份额反向", "观察量", "本款成交",
                       "其他战场反例", "基础市场反向"])
          assert.ok(card.includes(s), s);
        const proof = followEvidence(brief);
        assert.ok(proof && brief.followUps.length);
        for (const [i, item] of brief.followUps.entries()) {
          const chosen = { number: i+1, question: item.question };
          const original = replies.find(r => r.reply.question === chosen.question);
          const read = (tool, query) => {
            assert.deepEqual(query, { ...args, version:data.version, ai:false,
              follow_up: { analysis_id:data.analysis_id, question:item.question } });
            return captureReceipt(tool, query, structuredClone(original));
          };
          assert.deepEqual(await resolveFollow(proof, chosen, signal, () => assert.fail()), item);
          assert.deepEqual(await resolveFollow(structuredClone(proof), chosen, signal, read), item);
        }
        const swapped = structuredClone(resume);
        swapped.studyPicks[0].sku = "A";
        await assert.rejects(dispatch(selected, signal, ops, swapped));
        await assert.rejects(dispatch(selected.replace("样牌", "错牌"), signal, ops, resume));
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
