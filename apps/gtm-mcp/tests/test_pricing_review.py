"""Real service and deterministic ledgers, never a production price sheet."""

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
from catforge_gtm.market_size_report import PricingInput
from catforge_gtm.pricing_ladder import _ordered_pairs, _price_groups, _ranges, read_pricing_ladder
from catforge_gtm.pricing_ladder_report import pricing_ladder_report
from catforge_gtm.pricing_review import pricing_review, review_ranges
from catforge_gtm.pricing_trial import PricingTrial
from catforge_gtm.product_layout import LayoutCombination
from test_position_comparison import rename
from test_pricing_trial import item
from test_product_layout import _maps, bundle, sized, snap, valued
from test_transport import client


@pytest.fixture
def shop(valued):
    for sku, model, amount in (("A", "XY-505A", 120), ("B", "XY-600B", 160)):
        rename(valued, sku, model)
        valued.catalog.retail[sku] += (Weekly(sku=sku, week="26W03", channel="另渠道", quantity=1, amount=amount,
                                              source="fixture", evidence_id=f"compare:{sku}"),)
    return valued


def ladder(shop):
    study, _, _ = _maps(shop)
    return read_pricing_ladder(shop, study, channel="电商", compare_channel="另渠道", brand="样牌")


def prices(data, rows):
    members = {}
    for sku, (base, alt, series) in rows.items():
        a = data.members["A"]
        txn = a.transaction.model_copy(update=dict(amount=Decimal(base), quantity=Decimal(1), sku=sku))
        other = a.compare_transaction.model_copy(update=dict(amount=Decimal(alt), sku=sku)) if alt else None
        members[sku] = a.model_copy(update=dict(sku=sku, model="XY-" + sku, series=series, transaction=txn,
                                                compare_transaction=other, price_cny=txn.amount))
    series, groups = _price_groups(members)
    adjacent = (*_ordered_pairs(series, "confirmed_series"), *_ordered_pairs(groups, "brand_market_reference"))
    return data.model_copy(update=dict(members=members, series_ranges=_ranges(series), adjacent=adjacent,
                                       brand_market_ranges=_ranges(groups)))


def test_review_scans_past_first_two_pairs_and_counts_each_sale_once(shop):
    base = ladder(shop)
    row, = pricing_review(base).comparisons
    assert row.before_gap_cny == Decimal("0.001") and row.status == "reversed"
    data = prices(base, dict(A=(100, 60, None), B=(200, 150, None), C=(300, 150, None),
                             D=(400, 130, None), E=(400, 160, None), F=(500, None, None)))
    report = pricing_ladder_report(data, PricingInput(category_code="REFRIGERATOR", view="pricing_ladder",
                                                     channel="电商", compare_channel="另渠道"))
    result = report.pricing_review
    assert [r.status for r in result.comparisons] == ["reversed", "tied", "narrowed", "base_tie", "unknown"]
    assert result.comparisons[0].adjacent_index == 2
    assert "XY-D 对 XY-C" in report.follow_ups[0].answer and "价序反转" in report.follow_ups[0].answer
    assert result.risk_skus == ("A", "B", "C", "D") and result.risk_revenue_cny == 1000
    assert "/pricing_ladder/adjacent/2" in {e.field_path for e in report.provenance.evidence}


def test_intersecting_ranges_touch_and_separation(shop):
    data = prices(ladder(shop), dict(A=(100, 101, "甲"), B=(300, 300, "甲"), C=(200, 201, "乙"),
                                     D=(400, 401, "乙"), E=(400, 401, "丙"), F=(500, 400, None)))
    a, b, c = review_ranges(data)
    assert (a.relation, a.width_cny, a.inside) == ("overlap", 100, ("B", "C"))
    assert (b.relation, b.width_cny, b.inside) == ("separate", 100, ())
    assert (c.relation, c.width_cny, c.inside) == ("touch", 0, ("D", "E"))
    assert len(data.brand_market_ranges[0].priced_skus) == 6


def test_joint_substitution_crosses_nonadjacent_prices(shop):
    data = prices(ladder(shop), dict(A=(3199, None, None), B=(2999, None, None), C=(2899, None, None)))
    high = item(candidate=None, can_stack=True, discounts=[dict(kind="amount", value="150", condition="直减"),
                                                          dict(kind="amount", value="80", condition="券")])
    low = item("B", "2999", "2899", role="lower")
    single = pricing_review(data, PricingTrial(items=[high]))
    assert single.comparisons[0].after_gap_cny == -30
    assert single.withdrawals[1].comparisons[0].after_gap_cny == 50
    both = pricing_review(data, PricingTrial(items=[low, high]))
    assert len(both.withdrawals) == 3 and both.withdrawals[0].comparisons[0].after_gap_cny == -30
    both_rows = {(r.lower_sku, r.upper_sku): r.after_gap_cny for r in both.comparisons if r.basis == "trial"}
    assert both_rows == {("C", "B"): 0, ("B", "A"): 70, ("C", "A"): 70}
    down = pricing_review(data, PricingTrial(items=[item(candidate="2799")]))
    assert [r.status for r in down.comparisons[:2]] == ["reversed", "reversed"]
    with pytest.raises(ValueError, match="高低角色"):
        pricing_review(data, PricingTrial(items=[item(role="lower")]))


def test_missing_is_never_a_vacancy_or_policy_finding(shop):
    data = ladder(shop)
    assert pricing_review(data).missing_price["X"] == "missing"
    for sku, quantity, amount, status in [("A", 0, 0, "zero_units"), ("B", 1, 0, "zero_revenue")]:
        shop.catalog.retail[sku] = tuple(r.model_copy(update=dict(quantity=Decimal(quantity), amount=Decimal(amount)))
                                         if r.week == "26W03" and r.channel == "电商" else r
                                         for r in shop.catalog.retail[sku])
        result = pricing_review(ladder(shop))
        assert result.missing_price[sku] == status
        assert result.vacancies and all(v.status == "no_reference" for v in result.vacancies)
    no_bands = ladder(replace(shop, market_bands=None))
    assert not no_bands.tiers and not no_bands.adjacent and not pricing_review(no_bands).comparisons


def test_named_pair_survives_an_unrelated_higher_priority_reversal(shop):
    data = prices(ladder(shop), dict(A=(3199, 3250, None), B=(2999, 3050, None), C=(3100, 3200, None)))
    query = PricingInput(category_code="REFRIGERATOR", view="pricing_ladder", channel="电商",
                         pricing_trial=dict(items=[item(), item("B", "2999", "2899", role="lower")]))
    report = pricing_ladder_report(data, query)
    assert "XY-A 对 XY-C" in report.follow_ups[0].answer
    withdrawal = report.follow_ups[2].answer
    assert "XY-A 对 XY-B" in withdrawal and "单撤 XY-B" in withdrawal and "-30.00" in withdrawal
    other = prices(data, dict(A=(3199, 2890, None), B=(2999, 2990, None)))
    report = pricing_ladder_report(other, query)
    assert report.pricing_review.comparisons[0].basis == "channel"
    assert "价序反转" in report.follow_ups[0].answer and "价差收窄" in report.follow_ups[2].answer


def test_provisional_gaps_and_common_links_do_not_prove_an_upgrade(shop):
    data = ladder(shop)
    a, b = data.members["A"], data.members["B"]
    shop.catalog.retail.pop("B")
    shop.catalog.retail["X"] = tuple(t.model_copy(update={"amount": Decimal(200)})
                                     if (t.week, t.channel) == ("26W03", "电商") else t
                                     for t in shop.catalog.retail["X"])
    result = pricing_review(ladder(shop))
    assert result.vacancies[0].status == "check_unknown" and result.vacancies[0].unresolved == ("B",)
    shop.catalog.products["B"] = shop.catalog.products["B"].model_copy(update={"brand": "另一牌"})
    result = pricing_review(ladder(shop))
    assert result.vacancies[0].status == "observed_gap"
    one = LayoutCombination(value="v1", need="n", question_nodes=("q",))
    two = LayoutCombination(value="v2", need="n", question_nodes=("q",))
    query = PricingInput(category_code="REFRIGERATOR", view="pricing_ladder", channel="电商")
    for links in ((one,), (two,)):
        example = data.model_copy(update=dict(values={"v1": "节能", "v2": "保鲜"}, needs={"n": "保鲜要求"},
            members={**data.members, "B": b.model_copy(update={"pairs": links}),
                     "A": a.model_copy(update={"pairs": (one,)})}))
        value = pricing_ladder_report(example, query).follow_ups[1].answer
        assert "节能" in value and "不能据此认定溢价合理" in value
        assert ("未核实共同" in value) == (links == (two,))


def scenario(shop):
    top = item(model="XY-505A", candidate=None, can_stack=True,
               discounts=[dict(kind="amount", value="150", condition="直减"),
                          dict(kind="amount", value="80", condition="平台券")])
    bottom = item("B", "2999", "2899", model="XY-600B", role="lower")
    return dict(category_code="REFRIGERATOR", view="pricing_ladder", channel="电商", weeks=1, version=shop.version,
                brand="样牌", pricing_trial=dict(items=[top, bottom]))


async def read(session, args):
    result = await session.call_tool(cli.MARKET_SIZE.name, args)
    assert not result.isError, result.content
    return result.structuredContent


def test_trial_is_a_scoped_mcp_request_and_follows_original_evidence(shop):
    args = scenario(shop)

    async def run():
        async with client(cli.application(shop, "fixture")) as session:
            validate(args, cli.MARKET_SIZE.inputSchema)
            result = await read(session, args)
            validate(result, cli.MARKET_SIZE.outputSchema)
            review = result["pricing_review"]
            assert review["comparisons"][0]["after_gap_cny"] == "70"
            assert "单撤 XY-600B" in result["follow_ups"][2]["answer"]
            for q in result["follow_ups"]:
                follow = dict(analysis_id=result["analysis_id"], question=q["question"])
                assert (await read(session, dict(args, follow_up=follow, ai=False)))["reply"] == q
            top, bottom = args["pricing_trial"]["items"]
            for change in (dict(sku="X"), dict(model=bottom["model"]), dict(channel="另渠道"),
                           dict(brand="外牌"), dict(basis_cny="2900"), dict(can_stack=False)):
                r = await session.call_tool(cli.MARKET_SIZE.name,
                                            dict(args, pricing_trial=dict(items=[top | change, bottom])))
                assert r.isError and not r.structuredContent
        async with client(cli.application(replace(shop, market_bands=None), "fixture")) as session:
            result = await read(session, args)
            assert not result["pricing_review"]["comparisons"] and "无法核对价序" in result["summary"]

    asyncio.run(run())


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_sdk_receipts_authorized_from_an_independent_portfolio_and_checked_in_node(shop):
    channels = {"电商": "专业电商", "另渠道": "平台电商"}
    for sku, rows in shop.catalog.retail.items():
        shop.catalog.retail[sku] = tuple(t.model_copy(update={"channel": channels[t.channel]}) for t in rows)
    data = replace(shop, market_bands=shop.market_bands.model_copy(update={"channels": ("专业电商",)}))
    trial = dict(scenario(data), channel="专业电商")
    for term in trial["pricing_trial"]["items"]:
        term["channel"] = trial["channel"]
    plain = dict(category_code="REFRIGERATOR", view="pricing_ladder", weeks=1, channel="专业电商",
                 compare_channel="平台电商")

    async def run():
        async with client(cli.application(data, "fixture")) as session:
            proof = dict(category_code="REFRIGERATOR", view="portfolio", weeks=1, portfolio_focus="overview",
                         channel="专业电商", version=data.version)
            auth = await read(session, proof)
            # Bind the original confirmed request and the BA-04 grant before any PS-03 result exists.
            members = [dict(sku=m["sku"], model=m["model"], brand=m["brand"], requested=m["model"], role="own")
                       for m in auth["roster"]]
            grant = dict(question="PS-03", version=auth["version"], weekly_version=auth["weekly_edition"]["version"],
                         scope=auth["scope"], members=members, request=trial)
            observed = await read(session, plain)
            simulated = await read(session, trial)
            assert observed["pricing_ladder"]["market_observed"] == simulated["pricing_ladder"]["market_observed"]
        async with client(cli.application(replace(data, market_bands=None), "fixture")) as session:
            return grant, simulated, plain, observed, await read(session, plain), await read(session, trial), proof, auth

    script = r"""
        import assert from "node:assert/strict";
        import { readFileSync } from "node:fs";
        import { dispatch } from "./dispatch.mjs";
        import { acceptStudy } from "./study-receipt.mjs";
        import { captureReceipt } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        const {default: adapter} = await import("./studies/PS-03.mjs");
        const [auth, data, plain, observed, missing, gap, proof, portfolio] = JSON.parse(readFileSync(0, "utf8"));
        const prompt = "样牌冰箱在专业电商，按已确认方案试算同门 XY-505A 和 XY-600B 的价格梯度会不会倒挂？";
        const ctx = {prompt, models:["XY-505A","XY-600B"], channel:"专业电商", channels:["专业电商"],
          category:"REFRIGERATOR", question:"PS-03", participants:auth};
        const args = {...adapter.args(ctx), version:auth.version};
        assert.deepEqual(args, auth.request);
        const task = {args, question:ctx.question, tool:"get_market_size", skill:"catforge-market-map", prompt,
          models:ctx.models, study:{adapter,ctx:{...ctx,args}}};
        for (const row of [data, gap]) {
          const report = acceptStudy(task, captureReceipt(task.tool, args, row));
          assert.ok(report.report.includes("XY-505A") && report.report.includes("XY-600B"));
          assert.ok(report.report.includes(row===gap ? "无法核对价序" : "单撤"));
          assert.equal(report.followUps.length,3);
        }
        assert.throws(() => adapter.verify(data, {args}));
        // The independent authorization entry is installed by the common scheduler PR.
        const {dispatchConfirmedPricing} = await import("./dispatch.mjs");
        if (dispatchConfirmedPricing) {
          const {question,scope,weekly_version,request} = auth;
          const calls = [];
          const report = await dispatchConfirmedPricing(prompt, new AbortController().signal, {
            read(tool, query) {
              calls.push(query);
              return captureReceipt(tool, query, structuredClone(query.view === "portfolio" ? portfolio : data));
            }, pick: () => "PICK 0 1 1",
          }, {question,prompt,scope,weekly_version,request});
          assert.deepEqual(calls,[proof,args]);
          assert.ok(JSON.stringify(managerCard(report)).includes("单撤"));
        }
        for (const change of [
          d => delete d.pricing_ladder.members.X,
          d => d.pricing_ladder.members.A.transaction.week = "26W02",
          d => d.pricing_ladder.tiers[0].market_members.pop(),
          d => d.pricing_ladder.unknown_band.pop(),
          d => d.pricing_ladder.scope.snapshot = "changed",
          d => d.pricing_review.weekly_version = "changed",
          d => d.pricing_review.items[0].after_cny = "2999",
          d => d.pricing_review.items[0].discounts[0].condition = "改券",
          d => d.pricing_review.items[0].role = "lower",
          d => d.pricing_review.withdrawals[0].prices_cny.A = "3199",
          d => d.pricing_review.comparisons[0].status = "tied",
          d => d.pricing_review.risk_skus.pop(),
          d => d.provenance.evidence[0].field_path = "/pricing_ladder/tiers",
          d => d.report.findings[0].evidence_refs.reverse(),
          d => d.follow_ups[2].answer = "可直接执行",
        ]) {
          const copy = structuredClone(data);
          change(copy);
          assert.throws(() => adapter.verify(copy, task.study.ctx));
        }
        for (const row of [observed, missing]) {
          const answer = await dispatch("冰箱以专业电商为基准，对照平台电商，价序反转了吗？",
            new AbortController().signal, {
              read(tool, query) {
                assert.deepEqual(query, plain);
                return captureReceipt(tool, query, row);
              }, pick: () => "invalid"
            });
          const card = JSON.stringify(managerCard(answer));
          assert.ok(card.includes(row===observed ? "高不足一分" : "无法核对价序"), card);
          assert.ok(card.includes("价格权限"));
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(run())), text=True)
