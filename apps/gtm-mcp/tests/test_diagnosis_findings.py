"""BA-06 synthetic weeks, deterministic MCP transport and manager selection."""

import asyncio
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.catalog import Weekly
from catforge_gtm.diagnosis_findings import diagnostic_findings
from catforge_gtm.product_diagnosis import diagnosis_report, read_diagnosis
from catforge_gtm.products import PerformanceRequest, performance
from catforge_gtm.sample import sample
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_product_diagnosis import OWN, SIBLING, with_history
from test_transport import client


def channel(snapshot, name, own, total, price=100, own_price=None):
    for sku, values in (("A", own), ("X", [t - a for t, a in zip(total, own, strict=True)])):
        points = []
        for i, (week, qty) in enumerate(zip(snapshot.weekly_edition.weeks, values, strict=True)):
            amount = qty * (own_price[i] if sku == "A" and own_price else price)
            points.append(Weekly(sku=sku, week=week, channel=name, quantity=qty, amount=amount,
                                 source="synthetic", evidence_id=f"{sku}:{name}:{week}"))
        snapshot.catalog.retail[sku] = snapshot.catalog.retail.get(sku, ()) + tuple(points)


@pytest.fixture
def two(sized):
    snapshot = with_history(sized)
    snapshot.catalog.retail = {}
    for key, model in (("A", "BCD-505A"), ("B", "BCD-506B")):
        products = snapshot.catalog.products
        products[key] = products[key].model_copy(update={"brand": "容声", "model": model})
    channel(snapshot, "专业电商", [25] * 4 + [16, 16, 16, 22], [250] * 4 + [230, 230, 240, 200])
    channel(snapshot, "平台电商", [25] * 4 + [24, 24, 24, 22], [250] * 8, price=1000)
    return snapshot


def report(snapshot, **options):
    return performance(snapshot, PerformanceRequest(own="A", view="diagnosis", **options))


def test_opposite_goals_and_recovery(two):
    r = report(two)
    pro, platform = r.assessment.channels
    assert (pro.units.actual, pro.units.benchmark, pro.units.market_delta, pro.units.relative_delta,
            pro.units.others_delta, pro.units.check_first) == (-30, 90, -10, -20, -70, "own")
    assert platform.units.relative_delta == -6 and platform.revenue.relative_delta == -6000
    assert r.assessment.units_order == (("专业电商",), ("平台电商",))
    assert r.assessment.revenue_order == (("平台电商",), ("专业电商",))
    assert r.investigate_channels == ("平台电商",) and pro.signal == "rebound"
    assert r.channels[0].market.units.latest_share_pct == 11
    assert "专业电商先查本款" in r.report.findings[0].detail and "平台电商先查本款" in r.report.findings[1].detail
    assert "专业电商四周有份额回落" in r.report.findings[2].detail
    for row in r.assessment.channels:
        for split in (row.units, row.revenue):
            assert split.market_delta + split.relative_delta == split.actual
            assert len(split.evidence_ids) == 8 and split.cohort_sha256 and split.market_evidence_sha256
        trial = performance(two, PerformanceRequest(view="price_adjustment", own="A", channel=row.channel))
        single, = report(two, channel=row.channel).channels
        assert single.own.current == trial.price_adjustment.baseline == r.own.channel_trends[row.channel].recent.current


@pytest.mark.parametrize("last,market,first", [
    (20, 200, "both"), (20, 180, "market"), (21, 175, "market"), (20, 275, "own"), (25, 225, "neither"),
])
def test_decline_direction_and_equal_components(sized, last, market, first):
    snapshot = with_history(sized)
    snapshot.catalog.retail = {}
    for name in ("专业电商", "平台电商"):
        # X0=100, X1=80 and M1=900 tie both components.
        channel(snapshot, name, [25] * 4 + [last] * 4, [250] * 4 + [market + 25] * 4)
    r = report(snapshot)
    a, b = r.assessment.channels
    assert a.units.check_first == b.units.check_first == first
    if a.units.relative_delta < 0:
        assert r.largest_unit_gaps == ("专业电商", "平台电商")
        assert "并列" in r.report.findings[0].detail
    if a.units.actual >= 0:
        assert "未下降" in r.report.findings[0].detail
    if a.units.market_delta * a.units.relative_delta < 0:
        assert "抵消" in r.report.findings[3].detail


@pytest.mark.parametrize("prior,total,last,signal", [
    (0, 250, 250, "resilient"), (0, 0, 250, "unknown"), (25, 250, 0, "unknown"),
    (25, 250, 250, "investigate"),
])
def test_zero_denominator_and_only_one_metric_below(sized, prior, total, last, signal):
    snapshot = with_history(sized)
    snapshot.catalog.retail = {}
    channel(snapshot, "电商", [prior] * 4 + [15] * 3 + [20 if last else 0],
            [total] * 4 + [250] * 3 + [last], own_price=[100] * 7 + [150])
    r = report(snapshot)
    row, = r.assessment.channels
    assert row.signal == signal
    if prior == 0:
        assert row.units.actual == 65 and r.channels[0].own.units_growth_pct is None
        assert "零基期" in r.report.findings[3].detail
    if total == 0:
        assert row.units.status == "no_denominator" and row.units.relative_delta is None
    if signal == "investigate":
        assert row.below_baseline == ("units",)
        assert "末周销量份额低于" in r.report.findings[2].detail
    if signal == "unknown":
        assert "恢复待核" in r.report.findings[2].detail and not r.investigate_channels


def test_latest_only_and_missing_amount(sized):
    snapshot = with_history(sized)
    snapshot.catalog.retail = {}
    channel(snapshot, "电商", [25] * 4 + [30, 30, 30, 15], [250] * 8)
    assert report(snapshot).assessment.channels[0].signal == "mixed"
    rows = snapshot.catalog.retail["A"]
    snapshot.catalog.retail["A"] = rows[:-1] + (rows[-1].model_copy(update={"amount": None}),)
    r = report(snapshot)
    assert r.assessment.channels[0].units.status == "incomplete"
    assert "销额有记录4/4→3/4周" in r.report.findings[3].detail
    assert not r.largest_unit_gaps and "暂停判断" in r.report.findings[4].detail
    assert "补" in r.report.focus and "零" in r.follow_ups[1].answer


def test_reject_mixed_market_and_sources(sized):
    raw = read_diagnosis(with_history(sized), OWN, SIBLING)
    c, = raw.channels
    altered = c.market.model_copy(update={"cohort_sha256": "0" * 64})
    for override in (dict(version="other"), dict(position=None), dict(sibling=raw.own.identity),
                     dict(channels=[c.model_copy(update={"market": altered})]),
                     dict(channels=[c.model_copy(update={"own": c.sibling})])):
        with pytest.raises(ValueError):
            diagnostic_findings(raw.model_copy(update=override))


def test_ranked_pressure_and_contrary_signal_survive_together():
    data = read_diagnosis(with_history(sample()), OWN)
    p, = data.peers
    d = p.dynamics["电商"].model_copy(update={"share_drift": "away_from_competitor"})
    peer = p.model_copy(update={"dynamics": {"电商": d}})
    r = diagnosis_report(data.model_copy(update={"peers": (peer,)}), PerformanceRequest(own="A", view="diagnosis"))
    text = r.report.findings[5].detail
    assert all(s in text for s in ("原榜对照", "反向变化", "最近三周", "向我方扩大"))


def test_peer_also_declines_over_four_weeks_despite_recent_pressure():
    snapshot = with_history(sample())
    rows = snapshot.catalog.retail["X"]
    snapshot.catalog.retail["X"] = tuple(r.model_copy(update={"quantity": Decimal(20), "amount": Decimal(2400)})
                                         for r in rows[:4]) + rows[4:]
    r = report(snapshot)
    assert r.channels[0].peer_alignment["X"].status == "supports"
    assert r.peers[0].dynamics["电商"].pressure == "watch"
    body = r.report.findings[5].detail
    assert "与本款销量、销额均同向" in body and "最近三周" in body


def test_no_peers_is_not_zero_market_and_price_counterexample(sized):
    snapshot = with_history(sized)
    own = snapshot.catalog.retail["A"]
    snapshot.catalog.retail = {"A": own[:4] + tuple(r.model_copy(update={"amount": Decimal(720)}) for r in own[4:])}
    r = report(snapshot)
    item = r.assessment.channels[0].units
    assert item.status == "no_market" and item.actual == -8 and item.market_delta is item.relative_delta is None
    assert "单以涨价解释缺依据" in r.report.findings[5].detail


def test_no_observations_produces_only_coverage():
    snapshot = with_history(sample())
    snapshot.catalog.retail = {}
    r = report(snapshot)
    assert not r.assessment.channels and not r.assessment.units_order and "补" in r.report.focus
    assert "未取得渠道周成交" in r.report.findings[2].detail


@pytest.mark.skipif(not shutil.which("node"), reason="manager verification requires Node")
def test_diagnosis_receipt_selection_and_original_answers(two):
    async def receipts():
        original = dict(own="容声505", lookup="model", view="diagnosis")
        cases, replies = [], []
        async with client(cli.application(two, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.PERFORMANCE.name)

            async def read(**changes):
                request = original | changes
                result = await session.call_tool(tool.name, request)
                assert not result.isError, result.content
                return request, result.structuredContent

            for variant in [{}, dict(channel="平台电商"), dict(own="BCD-505A", sibling="BCD-506B",
                                                            category_code="REFRIGERATOR")]:
                cases.append(await read(**variant))
            data = cases[0][1]
            validate(data, tool.outputSchema)
            assert data["assessment"]["method_version"] == "1.0"
            assert data["own"]["identity"]["sku"] == "A"
            for key in (dict(version="old"), dict(sibling="BCD-505A"), dict(channel="京东"), dict(price_step_pct=5)):
                assert (await session.call_tool(tool.name, original | key)).isError
            _, compact = await read(compact=True)
            assert compact["analysis_id"] == data["analysis_id"] and compact["report"] == data["report"]
            for i, item in enumerate(compact["provenance"]["evidence"]):
                assert item["field_path"] == f"/report/findings/{i}/detail"
                assert item["excerpt"] == data["report"]["findings"][i]["detail"]
            for q in data["follow_ups"]:
                follow = dict(analysis_id=data["analysis_id"], question=q["question"])
                _, result = await read(version=data["version"], ai=False, follow_up=follow)
                assert result["reply"] == q
                replies.append(result)
            products = two.catalog.products
            products["B"] = products["B"].model_copy(update={"model": "BCD-505B"})
            _, selection = await read()
            assert selection["status"] == "choose_model" and selection["field"] == "own"
            assert {p["sku"] for p in selection["options"]} == {"A", "B"}
            selected = await read(own="BCD-505A", version=data["version"])
            cases.append(selected)
            two.catalog.retail["A"] = tuple(r for r in two.catalog.retail["A"] if r.week != "26W06")
            cases.append(await read(own="BCD-505A"))
        return cases, replies, selection, compact

    script = """
        import { readFileSync } from "node:fs";
        import assert from "node:assert/strict";
        import { dispatch, continueWith } from "./dispatch.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import { skillInstructions } from "./runtime.mjs";
        const { default: study } = await import("./studies/BA-06.mjs");
        const [cases, replies, selection, compact] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, data] of cases) assert.equal(study.verify(data, { args }), true);
        const [args, data] = cases[0];
        for (const change of [
          d => d.own.identity.sku = "X", d => d.own.role = "competitor", d => d.version = "old",
          d => d.position.weekly_edition.version = "old", d => d.channels[0].channel = "店铺",
          d => d.channels[0].own.current.first_week = "26W04", d => d.assessment.channels.reverse(),
          d => d.assessment.channels[0].units.market_delta = "5", d => d.own.retail.observations.pop(),
          d => d.assessment.channels[0].units.cohort_sha256 = "x", d => d.follow_ups[0].answer = "换答",
          d => d.provenance.evidence[3].field_path = d.provenance.evidence[6].field_path,
          d => {d.report.findings[3].detail = d.provenance.evidence[3].excerpt = d.report.findings[6].detail;},
          d => d.report.findings[3].evidence_refs = d.report.findings[6].evidence_refs,
          d => d.assessment.units_order.reverse(), d => d.gaps.pop(),
        ]) {
          const bad = structuredClone(data);
          change(bad);
          assert.throws(() => study.verify(bad, { args }));
        }
        for (const patch of [{channel:"平台电商"}, {version:"old"}, {sibling:"BCD-506B"}, {view:"overview"},
            {category_code:"TV"}, {compact:true}, {price_step_pct:5}, {weeks:4}, {plan:"review"}])
          assert.throws(() => study.verify(data, {args:{...args,...patch}}));
        assert.throws(() => study.verify(compact, {args}));
        const signal = new AbortController().signal;
        const prompt = "容声505销量下降，应该先查市场还是先查自己？";
        const ask = (draft, text = prompt, pair = cases[0], resume) => dispatch(text, signal, {
          read(tool, query) {
            assert.equal(tool, "analyze_key_product_performance");
            assert.deepEqual(query, pair[0]);
            return captureReceipt(tool, query, structuredClone(pair[1]));
          },
          pick(skill, input) {
            assert.equal(skill, "catforge-business-performance");
            assert.equal(input.study, "BA-06");
            assert.match(skillInstructions(skill, input.study), /BA-06 单品经营诊断/);
            assert.doesNotMatch(JSON.stringify(input), /cohort_sha256|evidence_ids|weekly_edition|analysis_id/);
            return draft;
          },
        }, resume);
        const brief = await ask("PICK 1 1 3");
        assert.equal(brief.question, "BA-06");
        assert.equal(brief.actionSource, "agent");
        assert.equal((await ask("PICK 9 9 9")).actionSource, "default");
        const card = JSON.stringify(managerCard(brief));
        for (const word of ["BCD-505A", "保销量", "专业电商先查本款", "平台电商四周量额份额双降",
          "专业电商四周有份额回落", "市场项-10.00台", "相对项-20.00台", "各渠道不能相加", "转单记录"])
          assert.ok(card.includes(word), word);
        const amount = await ask("PICK 1 1 2", "容声505销额下降，应该先查市场还是先查自己？");
        assert.ok(amount.report.startsWith(data.report.findings[1].detail));
        assert.ok(brief.report.startsWith(data.report.findings[0].detail));
        const pair = await ask("PICK 1 1 1", "冰箱 BCD-505A 掉量，同门是 BCD-506B，同步吗？", cases[2]);
        assert.deepEqual(pair.subjects, ["BCD-505A", "BCD-506B"]);
        assert.match(pair.report, /所选同门机型缺少/);
        const partial = await ask("PICK 1 1 1", "BCD-505A 为什么掉量？", cases[4]);
        assert.match(partial.report, /暂停判断/);
        const options = await ask("", prompt, [args, selection]);
        const chosen = options.models.find(s => s.includes("BCD-505A"));
        const next = await ask("PICK 1 1 3", prompt.replace("容声505", chosen), cases[3], continueWith(options, chosen));
        assert.deepEqual(next.subjects, ["BCD-505A"]);
        const proof = followEvidence(brief);
        assert.ok(proof && brief.followUps[0].question === data.follow_ups[2].question);
        for (const [i, item] of brief.followUps.entries()) {
          const choice = {number:i + 1, question:item.question};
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
