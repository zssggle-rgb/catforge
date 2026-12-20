"""Test-only authorized weekly ledgers for PS-02. No live offers."""

import asyncio
import json
import shutil
import subprocess
from copy import deepcopy
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.market_size_report import SizingRequest
from catforge_gtm.promotion_plan import PromotionInput, build_promotion_plan, read_promotion_plan
from catforge_gtm.promotion_review import promotion_review
from catforge_gtm.promotion_selection import SelectionInput, select_candidates
from catforge_gtm.portfolio import read_portfolio
from test_position_comparison import rename
from test_promotion_plan import BRIEF, bundle, promotional, sized, snap
from test_retail import period
from test_transport import client


@pytest.fixture
def store(promotional):
    for sku, model in (("A", "XY-505A"), ("B", "XY-600B")):
        rename(promotional, sku, model)
    return promotional


def study(store):
    return read_market_study(store, SizingFilter(weeks=4))


def select(store, objective="volume", brand="样牌"):
    return select_candidates(store, study(store), "电商", SelectionInput(brand=brand, objective=objective))


def test_candidates_use_real_four_week_changes_while_inventory_and_traffic_are_pending(store):
    weeks = store.weekly_edition.weeks
    store.catalog.retail["A"] = tuple(period("A", w, 40, 4000, "电商") if i < 4 else period("A", w, 30, 3000, "电商")
                                      for i, w in enumerate(weeks))
    store.catalog.retail["B"] = tuple(period("B", w, 40, 4000, "电商") if i < 4 else period("B", w, 10, 500, "电商")
                                      for i, w in enumerate(weeks))
    result = select(store)
    assert result.candidate_skus == ("A",) and result.excluded_skus == ("B",)
    first, other = result.members
    assert first.contribution.matched_change.units_delta == -40 and first.current_price_cny == 100
    assert other.reason == "price_already_lower" and other.current_price_cny == 50
    for objective in ("traffic", "inventory"):
        row = select(store, objective)
        assert not row.candidate_skus and len(row.excluded_skus) == 2
        assert all(m.reason == objective + "_check" for m in row.members)
    store.catalog.products["B"] = store.catalog.products["B"].model_copy(update={"brand": "另一牌"})
    assert [r.sku for r in select(store, brand="另一牌").members] == ["B"]
    assert [r.sku for r in select(store).members] == ["A"]
    with pytest.raises(ValueError):
        select(store, brand="不存在")


@pytest.mark.parametrize("prior,now,reason", [
    ((10, 500), (0, 0), "zero_units"), ((10, 500), (20, 0), "zero_revenue"),
    ((10, 500), (10, None), "current_incomplete"), ((None, None), (10, 500), "previous_incomplete"),
    ((0, 0), (10, 500), "zero_base"), ((10, 500), (20, 800), "gain"),
    ((10, 500), (10, 500), "flat"),
])
def test_incomplete_and_non_candidates_are_retained(store, prior, now, reason):
    store.catalog.retail["A"] = tuple(period("A", w, *(prior if i < 4 else now), "电商")
                                      for i, w in enumerate(store.weekly_edition.weeks))
    result = select(store)
    assert not result.candidate_skus
    assert next(m.reason for m in result.members if m.sku == "A") == reason


def calculate(store, brief):
    plan = read_promotion_plan(store, study(store), "电商", PromotionInput.model_validate(brief))
    return plan, promotion_review(plan)


def test_funding_and_exact_stop_for_every_additional_redemption(store):
    brief = deepcopy(BRIEF)
    terms = brief["items"][0]["discounts"]
    terms[0]["brand_cny"] = "2"
    terms[1]["platform_cny"] = "5"
    for amount, status in [("568", "within"), ("567.99", "over"), ("0", "over"), (None, "not_declared")]:
        plan, review = calculate(store, dict(brief, seller_budget_cny=amount))
        item, = review.items
        variant, = item.variants
        assert (item.regular_neutral_units, variant.neutral_units, variant.units_delta) == (60, 71, 11)
        assert variant.seller_at_neutral_cny == 568 and variant.sibling_order == "reversed"
        assert review.budget.status == status
        if amount == "568":
            assert variant.redemption_limit == 71 and review.budget.balance_cny == 0
    terms[1]["seller_cny"] = "5"
    with pytest.raises(ValueError, match="面额"):
        PromotionInput.model_validate(brief)
    terms[1].pop("platform_cny")
    assert calculate(store, brief)[1].budget.required_cny == 923
    terms[1].pop("seller_cny")
    plan, review = calculate(store, dict(brief, seller_budget_cny="500"))
    assert plan.within_declared_budget is None and review.budget.status == "known_over"
    assert review.budget.required_cny is None and review.budget.known_seller_cny == 568
    split = review.items[0].variants[0].splits[1]
    assert split.seller_cny is None and split.unassigned_cny == 5 and split.platform_cny is None


def test_exclusive_and_unconfirmed_terms_never_sum_costs(store):
    for flag, mode in [(False, "exclusive"), (None, "unconfirmed")]:
        offer = dict(BRIEF["items"][0], can_stack=flag)
        plan, review = calculate(store, dict(BRIEF, items=[offer]))
        assert not plan.items[0].promotional_hand_price_cny and review.budget.status == "choose_offer"
        first, second = review.items[0].variants
        assert (first.mode, first.hand_cny, first.neutral_units) == (mode, 90, 67)
        assert (second.mode, second.hand_cny, second.neutral_units, second.seller_at_neutral_cny) == (mode, 95, 64, 0)
        assert second.redemption_limit is None and review.budget.required_cny is None
    for change in ({"sibling": "A"}, {"can_stack": 1}, {"regular_hand_price_cny": "0"}):
        with pytest.raises(ValueError):
            PromotionInput.model_validate(dict(BRIEF, items=[offer | change]))


def test_participating_sibling_does_not_fall_back_to_historical_price(store):
    first = BRIEF["items"][0]
    second = dict(sku="B", regular_hand_price_cny="90", sibling="A",
                  discounts=[dict(mechanism="shop_coupon", amount_cny="15", seller_cny="1")])
    plan, review = calculate(store, dict(BRIEF, items=[first, second]))
    assert [item.sibling_price_order_changes for item in plan.items] == [False, False]
    assert review.items[0].sibling_hand_cny == 75 and review.items[0].variants[0].sibling_order == "unchanged"
    assert review.budget.required_cny == 568 + 48 and all(r.variants[0].redemption_limit is None for r in review.items)
    second.pop("regular_hand_price_cny")
    plan, review = calculate(store, dict(BRIEF, items=[first, second]))
    assert review.items[0].variants[0].sibling_order == "unknown" and review.items[0].sibling_hand_cny is None
    assert plan.items[0].sibling_price_order_changes is None and review.budget.required_cny is None
    portfolio = read_portfolio(store, study(store), channel="电商")
    prices = {i.offer.sku: i.baseline for i in plan.items}
    for update in (dict(sibling=prices["A"].product), dict(sibling_baseline=prices["A"].baseline)):
        bad = prices | {"A": prices["A"].model_copy(update=update)}
        with pytest.raises(ValueError):
            build_promotion_plan(portfolio, bad, "电商", plan.brief)


def test_equal_totals_with_substituted_week_evidence_are_rejected(store):
    ledger = study(store)
    rows = list(ledger.observations)
    i = next(i for i, r in enumerate(rows) if r.sku == "B" and r.week in ledger.windows.current)
    rows[i] = rows[i].model_copy(update={"evidence_id": "prior-only"})
    with pytest.raises(ValueError, match="逐款成交证据"):
        read_promotion_plan(store, ledger.model_copy(update={"observations": tuple(rows)}),
                            "电商", PromotionInput.model_validate(BRIEF))


@pytest.mark.parametrize("price", [None, 0, Decimal("0.0001")])
def test_zero_or_missing_sales_never_imply_zero_cost(store, price):
    store.catalog.retail["A"] = tuple(period("A", w, 2, price, "电商") for w in store.weekly_edition.weeks)
    plan, review = calculate(store, BRIEF)
    assert plan.items[0].promotional_hand_price_cny == 85
    assert plan.items[0].revenue_neutral_units is None and review.budget.required_cny is None
    assert review.budget.status == "incomplete"


async def receipt(session, args):
    result = await session.call_tool(cli.MARKET_SIZE.name, args)
    assert not result.isError, result.content
    return result.structuredContent


def test_mcp_scope_schema_and_follow_ups(store):
    args = dict(category_code="REFRIGERATOR", version=store.version, view="promotion_plan", channel="电商", weeks=4)
    selection = dict(args, promotion_selection=dict(brand="样牌", objective="volume"))
    trial = dict(args, promotion_brief=BRIEF)
    for change in [dict(weeks=1), dict(view="size"), dict(brand="样牌"), dict(version=None),
                   dict(promotion_brief=BRIEF), dict(week="26W07"), dict(market="厨房")]:
        with pytest.raises(ValueError):
            SizingRequest.model_validate(selection | change)

    async def run():
        async with client(cli.application(store, "fixture")) as session:
            for query in (selection, trial):
                validate(query, cli.MARKET_SIZE.inputSchema)
                row = await receipt(session, query)
                validate(row, cli.MARKET_SIZE.outputSchema)
                assert ("promotion_selection" in row) == (query == selection)
                assert ("promotion_plan" in row) == ("promotion_review" in row) == (query == trial)
                for suggestion in row["follow_ups"]:
                    follow = dict(analysis_id=row["analysis_id"], question=suggestion["question"])
                    assert (await receipt(session, dict(query, follow_up=follow)))["reply"] == suggestion

    asyncio.run(run())


@pytest.mark.skipif(not shutil.which("node"), reason="cross-language verification requires Node")
def test_authorized_full_roster_and_mcp_promotions_in_node(store):
    channels = {"电商": "专业电商", "另渠道": "平台电商"}
    for sku, rows in store.catalog.retail.items():
        store.catalog.retail[sku] = tuple(t.model_copy(update={"channel": channels[t.channel]}) for t in rows)
    store.catalog.retail["A"] = tuple(period("A", w, 40, 4000, "专业电商") if i < 4 else row
                                      for i, (w, row) in enumerate(zip(store.weekly_edition.weeks,
                                                                       store.catalog.retail["A"], strict=True)))
    data = replace(store, market_bands=store.market_bands.model_copy(update={"channels": ("专业电商",)}))
    common = dict(category_code="REFRIGERATOR", weeks=4, channel="专业电商", version=data.version)
    proof = dict(common, view="portfolio", portfolio_focus="overview")
    selection = dict(common, view="promotion_plan", promotion_selection=dict(brand="样牌", objective="volume"))
    confirmed = deepcopy(BRIEF)
    confirmed["seller_budget_cny"] = "0"
    confirmed["items"][0]["discounts"][0]["brand_cny"] = "2"
    confirmed["items"][0]["discounts"][1]["platform_cny"] = "5"
    trial = dict(common, view="promotion_plan", promotion_brief=confirmed)
    exclusive = deepcopy(trial)
    exclusive["promotion_brief"]["items"][0]["can_stack"] = False
    both = deepcopy(trial)
    both["promotion_brief"]["items"].append(dict(sku="B", sibling="A", regular_hand_price_cny="90",
                                                 discounts=[dict(mechanism="direct_rebate", amount_cny="15")]))

    async def run():
        async with client(cli.application(data, "fixture")) as session:
            portfolio = await receipt(session, proof)
            requests = [selection, trial, exclusive, both]
            return proof, portfolio, [(q, await receipt(session, q)) for q in requests]

    script = r"""
        import assert from "node:assert/strict";
        import { readFileSync } from "node:fs";
        import * as route from "./dispatch.mjs";
        import { acceptStudy } from "./study-receipt.mjs";
        import { captureReceipt } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        const {default:adapter} = await import("./studies/PS-02.mjs");
        const [proof, portfolio, cases] = JSON.parse(readFileSync(0,"utf8"));
        const {scope, version, windows, weekly_edition} = portfolio;
        const roster = portfolio.roster.map(({sku,model,brand})=>({sku,model,brand}));
        const question="PS-02", weekly_version=weekly_edition.version;
        const prompts = ["样牌冰箱专业电商做促销，目标冲量，选哪几款？",
          "样牌冰箱专业电商 XY-505A 参加，XY-600B 作对照，按已确认简报试算两周促销",
          "样牌冰箱专业电商 XY-505A 参加，XY-600B 作对照，互斥，试算两周促销",
          "样牌冰箱专业电商 XY-505A、XY-600B 参加，互为对照，试算两周促销"];
        for (const [i,[request,data]] of cases.entries()) {
          const prompt=prompts[i];
          const members=i ? roster.map(m=>({...m,role:"own",requested:m.model})) : [];
          const approval={question,prompt,scope,weekly_version,request};
          const ctx={question,prompt,models:members.map(m=>m.model),category:"REFRIGERATOR",
            channel:proof.channel,channels:[proof.channel],participants:{...approval,members,roster,weeks:windows.current,version}};
          const args={...adapter.args(ctx),version};
          assert.deepEqual(args,request);
          const task={args,question,tool:"get_market_size",skill:"catforge-business-performance",prompt,
            models:ctx.models,study:{adapter,ctx:{...ctx,args}}};
          const result=acceptStudy(task,captureReceipt(task.tool,args,data));
          assert.equal(result.followUps.length,3);
          assert.ok(result.report.includes("XY-505A"));
          const key=["试价候选","超过预算","互斥","同场参促"][i];
          assert.ok(result.report.includes(key) || result.headline.includes(key), result.report);
          if (route.dispatchConfirmedPromotion) {
            const calls=[];
            const answer=await route.dispatchConfirmedPromotion(prompt,new AbortController().signal,{
              read(tool,query) {
                calls.push(query);
                return captureReceipt(tool,query,structuredClone(query.view==="portfolio" ? portfolio : data));
              },pick:()=>"PICK 0 1 1"
            },approval);
            assert.deepEqual(calls,[proof,args]);
            assert.ok(JSON.stringify(managerCard(answer)).includes(key));
          }
          const changes=i ? [
            d=>d.promotion_plan.items[0].baseline.sibling.model="XY-505A",
            d=>d.promotion_plan.items[0].baseline.baseline.reported_volume_weeks=3,
            d=>d.promotion_plan.items[0].offer.discounts[0].brand_cny="1",
            d=>d.promotion_review.items[0].variants[0].splits[0].seller_cny="0",
            d=>d.promotion_review.items[0].variants[0].neutral_units="60",
            d=>d.promotion_review.items[0].variants[0].sibling_order="was_equal",
            d=>d.promotion_review.budget.budget_cny=null,
            d=>d.promotion_review.items[0].sibling="A",
            d=>d.promotion_plan.portfolio_windows.current.reverse(),
          ] : [
            d=>d.promotion_selection.members[0].observations[0].amount="10000",
            d=>d.promotion_selection.members[0].reason="gain",
            d=>d.promotion_selection.members[0].model="XY-999A",
            d=>{d.promotion_selection.members.pop();d.promotion_selection.excluded_skus=[];},
          ];
          changes.push(d=>d.provenance.evidence[0].field_path="/summary",
            d=>d.follow_ups[0].answer="可批准参加", d=>d.gaps.pop());
          for (const edit of changes) {
            const copy=structuredClone(data);
            edit(copy);
            assert.throws(()=>adapter.verify(copy,task.study.ctx));
          }
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(run())), text=True)
