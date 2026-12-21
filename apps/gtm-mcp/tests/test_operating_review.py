"""Business review uses independently issued receipts from a synthetic authorized ledger."""

import asyncio
import json
import shutil
import subprocess
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.catalog import Weekly
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from test_brand_exposure import _sales
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_portfolio_contributions import brand
from test_product_diagnosis import with_history
from test_product_value import valued
from test_transport import client


def _review(snapshot, **args):
    base = dict(category_code="REFRIGERATOR", brand="容声", channel="电商", view="brand_risk", operating_goal="revenue")
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**(base | args)))


def test_same_revenue_loss_with_opposite_market_effect(sized):
    _sales(sized, [55000, 50000, 35000], [50000, 50000, 55000], [395000, 400000, 310000])
    first = _review(sized)
    a, = first.operating_review.checks
    assert a.reason == "product" and "市场收缩但品牌份额回升" in a.detail
    assert [(r.sku, r.change.revenue_delta) for r in a.losses] == [("A", -15000)]
    assert [(r.sku, r.change.revenue_delta) for r in a.offsets] == [("B", 5000)]
    _sales(sized, [55000, 50000, 35000], [50000, 50000, 55000], [395000, 400000, 510000])
    second = _review(sized, limit=1)
    b, = second.operating_review.checks
    assert a.brand_sha256 != b.brand_sha256 and b.reason == "persistent"
    assert "品牌与份额同降" in b.detail and "不与品牌份额项相加" in b.detail
    assert second.decisions[b.risk_index].exposure_cny == 30000
    assert b.group_skus == ("A", "B") and b.group_losses == b.losses
    page = _review(sized, limit=1, offset=1, version=second.version)
    assert page.operating_review == second.operating_review and page.analysis_id != second.analysis_id
    assert page.report.findings[-1].detail == b.detail and page.provenance.evidence[-1].field_path == "/operating_review/checks/0"
    by_units = _review(sized, operating_goal="units")
    c, = by_units.operating_review.checks
    assert not c.losses and not c.group_losses and len(c.offsets) == 2
    assert c.reason == "observe" and "保量" in c.detail
    with pytest.raises(ValueError):
        _review(sized, view="brand_performance")
    with pytest.raises(ValueError):
        _review(sized, operating_goal="profit")


def test_ties_coverage_conflict_zero_and_missing_brand(sized):
    _sales(sized, [5000, 4500, 4000], [5000, 4500, 4000], [40000, 41000, 42000])
    result = _review(sized)
    row, = result.operating_review.checks
    assert row.reason == "persistent" and [r.sku for r in row.group_losses] == ["A", "B"]
    assert "并列" in row.detail
    _sales(sized, [100, 80, 60], ["-", 0, 300], [100, 120, 140])
    row, = _review(sized).operating_review.checks
    assert row.reason == "conflict" and "暂缓" in row.detail
    _sales(sized, [100, 80, 60], ["-", "-", "-"], [100, 120, 140])
    row, = _review(sized).operating_review.checks
    assert row.reason == "sensitive" and "首款" in row.detail
    for old in [None, 0]:
        _sales(sized, [100, old, 10], ["-", "-", "-"], [100, 0, 10])
        row, = _review(sized).operating_review.checks
        assert row.reason == "coverage" and "先核覆盖" in row.detail
    standalone = _review(sized, operating_goal=None)
    assert "operating_review" not in standalone.model_dump(mode="json")



def _store(valued):
    brand(valued, "AB")
    data = with_history(valued)
    for sku, model in (("A", "XY-505A"), ("B", "XY-600B")):
        data.catalog.products[sku] = data.catalog.products[sku].model_copy(update={"model": model})
    for sku, rows in data.catalog.retail.items():
        data.catalog.retail[sku] = tuple(r.model_copy(update={"channel": "专业电商"}) for r in rows)
    return replace(data, market_bands=data.market_bands.model_copy(update={"channels": ("专业电商",), "period": "26W08"}))


def test_channels_are_isolated_and_never_offset_each_other(valued):
    data = _store(valued)
    for sku, rows in data.catalog.retail.items():
        data.catalog.retail[sku] += tuple(Weekly(channel="平台电商", sku=sku, week=r.week, quantity=r.quantity,
                                                 amount=rows[7-i].amount, source="fixture", evidence_id="other:"+r.evidence_id)
                                          for i, r in enumerate(rows))
    result = _review(data, channel=None, weeks=4)
    checks = {x.channel: x for x in result.operating_review.checks}
    assert checks["专业电商"].losses[0].sku == "A" and checks["平台电商"].losses[0].sku == "B"
    assert checks["专业电商"].brand_sha256 != checks["平台电商"].brand_sha256
    result = _review(data, channel=None, weeks=4, week="26W04")
    assert all(x.reason == "coverage" for x in result.operating_review.checks)


def _approvals(data):
    common = dict(category_code="REFRIGERATOR", weeks=4, channel="专业电商", version=data.version)
    proof = dict(common, view="portfolio", portfolio_focus="overview")
    item = dict(sku="A", sibling="B", regular_hand_price_cny="110", can_stack=True, discounts=[
        dict(mechanism="shop_coupon", amount_cny="10", seller_cny="10"),
        dict(mechanism="platform_coupon", amount_cny="5", platform_cny="5", seller_cny="0")])
    brief = dict(objective="volume", duration_weeks=2, seller_budget_cny="1500", items=[item])
    top = dict(sku="A", model="XY-505A", brand="容声", role="upper", channel="专业电商", basis_cny="110",
               valid_from="2026-12-07", valid_until="2026-12-20", can_stack=True, source=dict(kind="hypothesis"),
               discounts=[dict(kind="amount", value="10", condition="店铺券"), dict(kind="amount", value="5", condition="平台券")])
    return [proof, dict(common, view="promotion_plan", promotion_brief=brief), dict(proof, weeks=1),
            dict(common, weeks=1, view="pricing_ladder", brand="容声", pricing_trial=dict(items=[top]))]


def test_distinct_funding_neutral_units_and_withdrawal(valued):
    data = _store(valued)
    _, offer, _, price = _approvals(data)
    case = _review(data, **offer, brand=None, operating_goal=None)
    assert case.promotion_review.budget.required_cny == 190
    assert case.promotion_plan.items[0].revenue_neutral_units == 19
    trial = _review(data, **price, operating_goal=None)
    assert trial.pricing_review.comparisons[0].after_gap_cny == -5
    assert [r.prices_cny["A"] for r in trial.pricing_review.withdrawals] == [105, 100]
    changed = deepcopy(offer)
    changed["promotion_brief"]["items"][0]["discounts"][1].update(platform_cny="0", seller_cny="5")
    changed["promotion_brief"]["seller_budget_cny"] = "200"
    other = _review(data, **changed, brand=None, operating_goal=None)
    assert other.promotion_review.budget.status == "over" and other.promotion_review.budget.required_cny == 285
    assert other.promotion_plan.items[0].promotional_hand_price_cny == 95
    changed["promotion_brief"]["items"][0]["can_stack"] = None
    assert _review(data, **changed, brand=None, operating_goal=None).promotion_plan.items[0].promotional_hand_price_cny is None

def _two_offers(rows):
    offers = rows[1]["promotion_brief"]["items"]
    offers.append(dict(sku="B", sibling="A", regular_hand_price_cny="100", can_stack=True,
                       discounts=[dict(mechanism="direct_rebate", amount_cny="10", seller_cny="10")]))
    prices = rows[3]["pricing_trial"]["items"]
    prices.append(dict(prices[0], sku="B", model="XY-600B", role="lower", basis_cny="100",
                       discounts=[dict(kind="amount", value="10", condition="直减")]))
    return rows


def _queries(data):
    common = dict(category_code="REFRIGERATOR", channel="专业电商", weeks=4)
    return [dict(common, view="brand_performance", brand="容声"),
            dict(common, view="environment", version=data.version),
            dict(common, view="brand_risk", brand="容声", version=data.version, operating_goal="revenue"),
            dict(common, view="pricing_ladder", brand="容声", weeks=1, version=data.version)]


def test_sdk_independent_receipts_and_authenticated_cards(valued):
    data = _store(valued)

    async def read_cases():
        async with client(cli.application(data, "fixture")) as session:
            async def fetch(query):
                result = await session.call_tool(cli.MARKET_SIZE.name, query)
                assert not result.isError, result.content
                return result.structuredContent

            queries = _queries(data)
            rows = [(q, await fetch(q)) for q in queries]
            validate(queries[2], cli.MARKET_SIZE.inputSchema)
            validate(rows[2][1], cli.MARKET_SIZE.outputSchema)
            assert len({d["analysis_id"] for _, d in rows}) == 4
            confirmed = [(q, await fetch(q)) for q in _approvals(data)]
            both = [(q, await fetch(q)) for q in _two_offers(_approvals(data))]
            primary = rows[0][1]
            answers = []
            for q in primary["follow_ups"]:
                follow = dict(analysis_id=primary["analysis_id"], question=q["question"])
                reply = await fetch(dict(queries[0], version=data.version, ai=False, follow_up=follow))
                assert reply["reply"] == q
                answers.append(reply)
            return rows, confirmed, answers, both

    cases = asyncio.run(read_cases())
    if not shutil.which("node"):
        pytest.skip("Node required to check OpenClaw cross-study binding")
    script = r"""
        import assert from "node:assert/strict";
        import {readFileSync} from "node:fs";
        import {dispatch, dispatchConfirmedOffers} from "./dispatch.mjs";
        import {captureReceipt, followEvidence, resolveFollow} from "./follow-binding.mjs";
        import {verifyJoin} from "./brand-review-verify.mjs";
        import {managerCard} from "../feishu-expert/card.mjs";
        const [rows, confirmed, replies, both] = JSON.parse(readFileSync(0,"utf8"));
        const [brand,env,risk,price] = rows.map(x=>x[1]);
        const prompt = "容声冰箱只看专业电商，市场变化对品牌的影响有多大？哪款要先处理，做活动会不会破坏同门价序？";
        const signal = new AbortController().signal;
        const dispatchReview = async (bad=-1, draft="PICK 0 1 3", change=null) => {
          let pos=0,active=false;
          const answer = await dispatch(prompt,signal,{
            async read(tool,args) {
              assert.equal(tool,"get_market_size");
              assert.ok(!active); active=true;
              const i=pos++, [query,d]=rows[i];
              assert.deepEqual(args,query);
              assert.ok(!args.pricing_trial && !args.promotion_brief && !args.promotion_selection);
              const input=structuredClone(d);
              await Promise.resolve(); active=false;
              if (bad===i) {
                if (change) change(input);
                else input.version="different";
              }
              return captureReceipt(tool,args,input);
            },
            pick(skill,body) {
              assert.doesNotMatch(JSON.stringify(body),/analysis_id|evidence_sha256|member_sha256|weekly_edition/u);
              return draft;
            }
          });
          assert.equal(pos,4);
          return answer;
        };
        const brief=await dispatchReview();
        assert.equal(brief.source,brand.analysis_id);
        assert.deepEqual(brief.binding.studies.map(s=>s.source).sort(),rows.map(x=>x[1].analysis_id).sort());
        assert.deepEqual(brief.binding.additional.map(x=>x.question),["PS-02"]);
        assert.equal(brief.sections[0].body,risk.operating_review.checks[0].detail);
        assert.match(brief.sections[0].body,/XY-505A/u);
        const card=JSON.stringify(managerCard(brief));
        for (const text of ["品牌影响","首查与改判","大盘项","份额项","同期市场","26W08","单周成交参照","未获独立选款","活动前暂停"])
          assert.ok(card.includes(text),text);
        assert.doesNotMatch(card,/analysis_id|members_sha256|pricing_trial|evidence_sha256|weekly_edition/u);
        const proof=followEvidence(brief);
        assert.equal(brief.followUps[0].question,brand.follow_ups[2].question);
        for (const [i,item] of brief.followUps.entries()) {
          const choice={number:i+1,question:item.question};
          assert.deepEqual(await resolveFollow(proof,choice,signal,()=>assert.fail()),item);
          const real=replies.find(d=>d.reply.question===item.question);
          const read=(tool,args)=>{
            assert.deepEqual(args,{...rows[0][0],version:brand.version,ai:false,
              follow_up:{analysis_id:brand.analysis_id,question:item.question}});
            return captureReceipt(tool,args,structuredClone(real));
          };
          assert.deepEqual(await resolveFollow(structuredClone(proof),choice,signal,read),item);
          const other=await resolveFollow(structuredClone(proof),choice,signal,(tool,args)=>
            captureReceipt(tool,args,{...real,reply:risk.follow_ups[i]}));
          assert.ok(other.clarification);
        }
        assert.equal((await dispatchReview(-1,"PICK 9 9 9")).actionSource,"default");
        await assert.rejects(dispatchReview(0));
        for (const [i,id] of [[1,"BA-03"],[2,"BA-02"],[3,"PS-03"]]) {
          const partial=await dispatchReview(i);
          assert.equal(partial.source,brand.analysis_id);
          assert.ok(!partial.binding.studies.some(s=>s.question===id));
          assert.ok(partial.binding.additional.some(s=>s.status==="unverified" && s.question===id));
          assert.ok(followEvidence(partial));
          managerCard(partial);
        }
        for (const mutate of [d=>d.operating_review.checks[0].losses=[],
          d=>d.operating_review.goal="units",d=>d.operating_review.checks[0].scope_index=1,
          d=>d.provenance.evidence.at(-1).field_path="/reviews/0",d=>d.operating_review.checks[0].brand_sha256="0".repeat(64),
          d=>d.offset=1,d=>d.earlier_window.push("26W01")]) {
          const partial=await dispatchReview(2,undefined,mutate);
          assert.ok(!partial.binding.studies.some(s=>s.question==="BA-02"));
        }
        for (const [d,id,mutation] of [
          [env,"BA-03",d=>d.changes[0].reporting.groups[0].members_sha256="0".repeat(64)],
          [env,"BA-03",d=>d.changes[0].reporting.groups[0].evidence_sha256="0".repeat(64)],
          [env,"BA-03",d=>d.windows.previous.reverse()],
          [risk,"BA-02",d=>d.operating_review.checks[0].group_skus.push("A")],
          [risk,"BA-02",d=>d.operating_review.checks[0].losses[0].sku="B"],
          [risk,"BA-02",d=>d.operating_review.checks[0].environment_sha256="0".repeat(64)],
          [price,"PS-03",d=>d.pricing_ladder.week="26W07"],
          [price,"PS-03",d=>d.pricing_ladder.members.A.in_brand_scope=false]]) {
          const copy=structuredClone(d);mutation(copy);
          assert.throws(()=>verifyJoin(brand,copy,id,env));
        }
        const {scope,weekly_edition}=confirmed[0][1];
        const common={scope,weekly_version:weekly_edition.version};
        const auth={promotion:{...common,question:"PS-02",
          prompt:"容声冰箱专业电商 XY-505A 参加，XY-600B 作对照，按已确认简报试算两周促销",
          request:confirmed[1][0],valid_from:"2026-12-07",valid_until:"2026-12-20"},
          pricing:{...common,question:"PS-03",request:confirmed[3][0],
          prompt:"容声冰箱在专业电商，按已确认方案试算同门 XY-505A 的价格梯度会不会倒挂？"}};
        let pos=0;
        const run=async (a,expected=confirmed)=>dispatchConfirmedOffers(signal,{read(tool,args){
          const [q,d]=expected[pos++];assert.deepEqual(args,q);return captureReceipt(tool,args,structuredClone(d));
        },pick(){return "PICK 0 1 1"}},a);
        for (const change of [a=>delete a.promotion.valid_from,a=>a.promotion.valid_until="2026-12-19",
          a=>a.pricing.request.channel="平台电商",a=>a.promotion.request.promotion_brief.items[0].can_stack=false,
          a=>a.pricing.request.pricing_trial.items[0].discounts.reverse(),a=>a.pricing.request.pricing_trial.items[0].sku="B",
          a=>a.pricing.request.pricing_trial.items[0].basis_cny="90",
          a=>a.promotion.request.promotion_brief.items.push({sku:"B"},{sku:"X"})]) {
          const wrong=structuredClone(auth);change(wrong);await assert.rejects(run(wrong));assert.equal(pos,0);
        }
        const combined=await run(auth);
        assert.equal(pos,4);
        assert.deepEqual(combined.binding.studies.map(s=>s.question),["PS-02","PS-03"]);
        assert.ok(followEvidence(combined));
        assert.match(combined.report,/暂停该方案/u);
        assert.match(combined.report,/19 台/u);
        assert.match(combined.report,/190.00 元/u);
        assert.match(combined.report,/反转/u);
        managerCard(combined);
        pos=0;
        const pair=structuredClone(auth);
        pair.promotion.prompt="容声冰箱专业电商 XY-505A、XY-600B 参加，互为对照，试算两周促销";
        pair.pricing.prompt="容声冰箱在专业电商，按已确认方案试算同门 XY-505A 和 XY-600B 的价格梯度会不会倒挂？";
        pair.promotion.request=both[1][0];
        pair.pricing.request=both[3][0];
        const joint=await run(pair,both);
        assert.equal(pos,4);
        assert.match(joint.report,/530.00 元/u);
        assert.doesNotMatch(joint.sections[0].body,/触及停止条件/u);
        assert.equal(both[3][1].pricing_review.withdrawals.length,3);
        assert.equal(both[3][1].pricing_review.comparisons.find(r=>r.basis==="trial").status,"narrowed");
        managerCard(joint);
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(cases), text=True)
