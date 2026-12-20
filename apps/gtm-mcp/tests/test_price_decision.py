"""PS-01 arithmetic, sentinels and in-process MCP to real study adapters."""
import asyncio
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.price_adjustment import PriceDecision, price_decision, read_price_adjustment
from catforge_gtm.price_adjustment_report import price_report
from catforge_gtm.products import PerformanceRequest
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_position_comparison import ledger, rename
from test_price_adjustment import trials
from test_retail import period
from test_transport import client


def proposal(snapshot, rate=None, sibling=False):
    q = PerformanceRequest(own="A", view="price_adjustment", channel="专业",
                           price_step_pct=rate, sibling="B" if sibling else None)
    p = read_price_adjustment(snapshot, q.selector(q.own), channel=q.channel, step_pct=q.price_step_pct or Decimal(5),
                              sibling=q.selector("B") if sibling else None)
    return price_report(p, q)


def test_exact_neutrality_and_order():
    for rate, target in [(None, 106), ("5", 106), ("10", 112)]:
        report = proposal(trials(), rate, True)
        d = report.price_decision
        assert PriceDecision.model_validate_json(d.model_dump_json()) == d
        assert d.default_step == (rate is None) and d.competitor_status == "not_selected"
        assert d.competitor_gap_cny is None and d.sibling_status == "observed"
        up, down = d.thresholds
        assert up.sibling_order == "reversed" and down.sibling_order == "unchanged"
        assert down.units_delta == target - 100
        assert down.one_less_revenue_cny < 10000 <= down.threshold_revenue_cny
        if target == 106:
            assert (up.units_delta, down.constant_volume_delta_cny) == (-4, -500)
            assert (down.one_less_revenue_cny, down.threshold_revenue_cny) == (9975, 10070)
        assert "未指定竞品" in report.text() and "恢复" in report.text()
        assert "缺同一基础市场" not in report.text()
    s = trials()
    s.catalog.retail["B"] = tuple(period("B", f"26W{i:02}", 25, 2375) for i in range(1, 9))
    assert proposal(s, "5", True).price_decision.thresholds[1].sibling_order == "now_equal"
    s.catalog.retail["B"] = tuple(period("B", f"26W{i:02}", 25, 2500) for i in range(1, 9))
    assert proposal(s, "5", True).price_decision.thresholds[0].sibling_order == "was_equal"


@pytest.mark.parametrize(("qty", "amount", "message"), [(0, 100, "销量为零"), (1, 0, "销额为零"),
                                                       (None, 100, "销量仅报送 3/4"), (1, None, "销额仅报送 3/4")])
def test_unknown_and_zero_are_distinct(qty, amount, message):
    s = trials()
    if qty is None or amount is None:
        rows = s.catalog.retail["A"][:-1] + (period("A", "26W08", qty, amount),)
    else:
        rows = tuple(period("A", f"26W{i:02}", qty, amount) for i in range(1, 9))
    s.catalog.retail["A"] = rows
    report = proposal(s, "5", True)
    assert not report.price_adjustment.price_options and not report.price_decision.thresholds
    assert message in report.report.findings[0].detail
    assert "至少卖" not in report.text()


def test_fractional_units_and_rounding_not_a_forecast():
    s = trials()
    s.catalog.retail["A"] = tuple(period("A", f"26W{i:02}", 0, 0) for i in range(1, 5)) + tuple(
        period("A", f"26W{i:02}", Decimal("2.625"), Decimal("262.515")) for i in range(5, 9))
    report = proposal(s, "5")
    assert report.price_adjustment.baseline.units == Decimal("10.5")
    assert report.price_adjustment.observed_trend.units_growth_pct is None
    lower = report.price_decision.thresholds[1]
    assert lower.units_delta == Decimal("1.5") and "需多卖 1.5 台" in report.text()
    assert lower.one_less_revenue_cny < Decimal("1050.06") <= lower.threshold_revenue_cny
    s.catalog.retail["A"] = tuple(period("A", f"26W{i:02}", 1, Decimal("0.01")) for i in range(1, 9))
    tiny = proposal(s, "0.01")
    assert not tiny.price_decision.thresholds and "未改变" in tiny.text()
    assert [row.action for row in tiny.price_adjustment.price_options] == ["hold"]


def test_threshold_and_peer_evidence_are_independent():
    plan = proposal(trials(), "5", True).price_adjustment
    hold, up, down = plan.price_options
    invalid = down.model_copy(update={"revenue_neutral_units": Decimal(105)})
    with pytest.raises(ValueError, match="整台验算"):
        price_decision(plan.model_copy(update={"price_options": (hold, up, invalid)}), default_step=False)
    other = {"competitor": trials().catalog.view("X"), "competitor_baseline": plan.sibling_baseline}
    q = PerformanceRequest(own="A", view="price_adjustment", channel="专业", price_step_pct="5", competitor="X")
    for same, status, gap in [(False, "background", None), (True, "comparable", -4)]:
        report = price_report(plan.model_copy(update=other | {"competitor_same_market": same}), q)
        assert report.price_decision.competitor_status == status
        assert report.price_decision.competitor_gap_cny == gap
        assert "104.00" in report.text() and "执行价与活动权益仍须另核" in report.text()
    unknown = plan.sibling_baseline.model_copy(update={"revenue": None, "average_cny": None, "reported_revenue_weeks": 3})
    missing = plan.model_copy(update=other | {"competitor_same_market": True, "competitor_baseline": unknown})
    assert price_report(missing, q).price_decision.competitor_status == "no_average"


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_mcp_price_receipts_and_wave_two(sized):
    # Same authorized, synthetic ledger for all three real MCP queries.
    for sku, model in [("A", "XY-505B"), ("B", "XY-600C"), ("X", "XY-300A")]:
        rename(sized, sku, model)
    data = ledger(sized, A=[(25, 2500)] * 8, B=[(25, 2600)] * 8, X=[(10, 900)] * 8)
    common = dict(category_code="REFRIGERATOR", lookup="model")
    trial = dict(**common, view="price_adjustment", channel="专业电商", own="XY-505B", price_step_pct="5")
    where = dict(**common, view="position", sku="XY-505B", weeks=4, position_comparison=True, position_metric="revenue")
    why = dict(**common, profile_type="purchase_decision", sku="XY-505B")

    async def receipts():
        async with client(cli.application(data, "fixture")) as session:
            async def get(tool, args):
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content
                return result.structuredContent

            cases = []
            for args in (trial, dict(trial, sibling="XY-600C"), dict(trial, competitor="XY-300A"),
                         {k: v for k, v in trial.items() if k != "price_step_pct"}):
                row = await get(cli.PERFORMANCE, args)
                cases.append([args, row])
            first = cases[0][1]
            validate(first, cli.PERFORMANCE.outputSchema)
            for item in first["follow_ups"]:
                follow = dict(analysis_id=first["analysis_id"], question=item["question"])
                result = await get(cli.PERFORMANCE, dict(trial, version=first["version"], ai=False, follow_up=follow))
                assert result["reply"] == item
            position = await get(cli.MARKET, where)
            trade = await get(cli.MARKET, dict(where, channel=trial["channel"]))
            purchase = await get(cli.PROFILE, why)
            data.catalog.retail["A"] = data.catalog.retail["A"][:-1]
            cases.append([trial, await get(cli.PERFORMANCE, trial)])
            return cases, position, trade, purchase

    script = r"""
        import assert from "node:assert/strict";
        import { readFileSync } from "node:fs";
        import { dispatch } from "./dispatch.mjs";
        import { captureReceipt } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        const {default: study} = await import("./studies/PS-01.mjs");
        const [cases, position, trade, purchase] = JSON.parse(readFileSync(0, "utf8"));
        for (const [args, row] of cases) assert.equal(study.verify(row, {args}), true);
        const [args, data] = cases[0];
        const last = cases.at(-1)[1];
        assert.match(study.present(last, {prompt:"降5%保额"}).headline, /仅报送 3\/4/);
        for (const mutate of [
          d => d.price_adjustment.product.sku = "B", d => d.price_adjustment.channel = "平台电商",
          d => d.price_adjustment.step_pct = "10", d => d.price_adjustment.baseline.first_week = "26W04",
          d => d.price_adjustment.baseline.evidence_ids.pop(), d => d.price_adjustment.weekly_edition.version = "bad",
          d => d.price_adjustment.price_options[2].action = "raise", d => d.price_decision.thresholds.pop(),
          d => d.price_decision.thresholds[1].units_delta = "999", d => d.price_decision.competitor_status = "background",
          d => d.provenance.evidence[1].field_path = "/price_adjustment/price_options/1",
          d => d.report.findings[1].evidence_refs.pop(), d => d.follow_ups[0].answer = "另一个答案",
          d => d.follow_ups[1].evidence_refs = d.follow_ups[0].evidence_refs,
        ]) {
          const changed = structuredClone(data);
          mutate(changed);
          assert.throws(() => study.verify(changed, {args}), /调价试算/);
        }
        const signal = new AbortController().signal;
        const who = "冰箱 样牌 XY-505B ";
        const ask = "专业电商降 5% 需要多卖多少才保住销额？";
        const answered = await dispatch(who + ask, signal, {
          read(tool, query) {
            assert.equal(tool, "analyze_key_product_performance");
            assert.deepEqual(query, args);
            return captureReceipt(tool, query, structuredClone(data));
          },
          pick: () => "PICK 0 1 1",
        });
        assert.match(answered.headline, /下调.*106 台.*多卖 6 台/);
        assert.match(study.present(cases[1][1], {prompt:"上调5%"}).headline, /96 台.*价序反转/);
        const view = JSON.stringify(managerCard(answered));
        for (const fragment of ["少一台", "恢复", "10,000", "暂停", "专业电商"]) assert.ok(view.includes(fragment), fragment);
        for (const channel of [true, false]) {
          const trace = [];
          const result = await dispatch(who + "的市场位置变了吗？消费者可能因为什么把它列入备选？" +
            (channel ? ask : ask.replace("专业电商", "")), signal, {
              read(tool, query) {
                trace.push(tool);
                const row = {get_market_map:channel ? trade : position, get_sku_profile:purchase,
                  analyze_key_product_performance:data}[tool];
                return captureReceipt(tool, query, structuredClone(row));
              },
              pick: () => "PICK 0 1 1",
            });
          const studies = channel ? ["MR-05", "CI-05", "PS-01"] : ["MR-05", "CI-05"];
          assert.deepEqual(result.binding.studies.map(x => x.question), studies, result.report);
          assert.equal(trace.length, studies.length);
          assert.ok(JSON.stringify(managerCard(result)).includes(channel ? "多卖 6 台" : "请指定一个试价渠道"));
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(receipts())), text=True)
