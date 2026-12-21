"""PI-03 scenarios from the same synthetic catalog as PR-04 and BA-04."""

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
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.portfolio_coverage_review import (
    Coverage, PortfolioTrial, _actions, hypothetical_replacement, rank_actions, review_coverage,
)
from catforge_gtm.portfolio_plan import build_portfolio_plan, read_plan_sources
from catforge_gtm.product_layout import _overlaps
from test_layout_findings import bundle, linked, sized, snap, valued  # noqa: F401
from test_position_comparison import rename
from test_retail import period
from test_transport import client


@pytest.fixture
def store(linked):
    weeks = tuple(f"26W{i:02d}" for i in range(1, 9))
    for sku, model in (("A", "XY-505A"), ("B", "XY-600B")):
        rename(linked, sku, model)
    for sku, units, price in (("A", 30, 100), ("B", 20, 90), ("X", 40, 125)):
        linked.catalog.retail[sku] = tuple(period(sku, w, q, q * price, "专业电商")
                                            for w, q in zip(weeks, [40] * 4 + [units] * 4, strict=True))
    return replace(linked, market_bands=linked.market_bands.model_copy(update={"channels": ("专业电商",)}),
                   weekly_edition=linked.weekly_edition.model_copy(update={"weeks": weeks}))


def request(store, **changes):
    args = dict(category_code="REFRIGERATOR", version=store.version, view="portfolio_plan", channel="专业电商",
                weeks=4, brand="样牌")
    return args | changes


def get(store, **changes):
    return get_market_size({"REFRIGERATOR": store}, SizingRequest(**request(store, **changes)))


def sources(store):
    study = read_market_study(store, SizingFilter(weeks=4))
    return study, read_plan_sources(store, study, market=None, channel="专业电商", brand="样牌")


def test_brand_selection_uses_independent_basis_and_real_question_proofs(store):
    result = get(store)
    plan, review = result.portfolio_plan, result.coverage_review
    assert review.contribution_analysis_id == get(store, view="portfolio", portfolio_focus="overview").analysis_id
    assert review.comparable_bands and review.eligible_skus == ("A",)
    assert {c.kind for c in review.coverage} >= {"band", "combination", "scene"}
    assert len(review.opportunities) > 3
    assert all(g.direction == "verify" and not g.comparable and g.observed_revenue == 5000 and
               [m.sku for m in g.competitors] == ["X"] and g.fields for g in review.opportunities)
    assert any(g.partial == ("A",) for g in review.opportunities)
    study, source = sources(store)
    supported = {k: [item.model_copy(update={"support": "本规格可核", "prerequisites": ("同环境",),
                                              "evidence_scope": "linked_parameters"}) for item in ps]
                 for k, ps in source.proofs.items()}
    verified = review_coverage(study, replace(source, proofs=supported), review.contribution_analysis_id)
    assert sum(g.direction == "test_new" for g in verified.opportunities) == 2
    assert all(g.standards[0].evidence_ids and (g.direction == "verify") == bool(g.partial)
               for g in verified.opportunities)
    first = next(a for a in review.actions if a.removed[0].sku == "A")
    assert first.status == "protect" and first.exposed_revenue == 12000
    assert first.comparable_decrease == 4000 and first.lost
    assert plan.layout_week == "26W08" and plan.price_period == "26W02"
    assert all(m.identity.brand == "样牌" for m in plan.roles)
    assert review.own_count == 2 and plan.business.windows.current == review.windows.current
    assert set(review.windows.current).isdisjoint(review.windows.previous)
    store.catalog.products["A"] = store.catalog.products["A"].model_copy(update={"brand": "乙牌"})
    only = get(store, market="厨房")
    assert [r.identity.sku for r in only.portfolio_plan.roles] == ["B"]
    assert only.coverage_review.own_count == 2
    assert any(g.direction == "coordinate" and g.other_own[0].sku == "A" for g in only.coverage_review.opportunities)
    with pytest.raises(ValueError):
        get(store, portfolio_trial={"remove_skus": ["A", "B"]})


@pytest.mark.parametrize("basis", [None, "25W52", "other_channel"])
def test_no_comparable_partition_keeps_own_contribution_without_claiming_zero_loss(store, basis):
    update = {"channels": ("平台电商",)} if basis == "other_channel" else {"period": basis}
    bands = store.market_bands.model_copy(update=update) if basis else None
    data = get(replace(store, market_bands=bands))
    review = data.coverage_review
    assert not review.comparable_bands and not review.opportunities and not review.coverage
    assert all(a.status == "unavailable" and a.lost is None for a in review.actions)
    assert "暂不能确认撤款" in data.summary and review.contribution_analysis_id in data.report.findings[1].detail
    assert all(r.role == "verify" for r in data.portfolio_plan.roles)


def test_action_uses_whole_roster_and_never_credits_hypothetical_new_supply(store):
    _, source = sources(store)
    a, b = sorted(source.plan.roles, key=lambda m: m.identity.sku)
    third = a.model_copy(update={"identity": a.identity.model_copy(update={"sku": "C", "model": "XY-700C"})})
    plan = source.plan.model_copy(update={"roles": (a, b, third)})

    def cell(label, skus, band="高"):
        return Coverage(kind="combination", market="厨房", band=band, value="v", need=label, label=label, skus=skus)

    index = (cell("开门", ["A", "C"]), cell("齐平", ["A", "B"]), cell("开门", ["B"], band="低"))
    singles = list(_actions(plan, index, None, True))
    assert not singles[0].lost and singles[0].retained[0].skus == ("C",)
    assert not singles[2].lost
    joint, = _actions(plan, index, ("A", "C"), True)
    assert joint.lost == (0,) and joint.retained[0].skus == ("B",)
    assert joint.other_bands[0].skus == ("B",) and not joint.after_assumed_transfer
    assert joint.replacement_requirements == joint.lost and joint.exposed_revenue == 24000
    assert hypothetical_replacement((0, 1), frozenset({0})) == (1,)
    assert rank_actions(plan, index, singles)[0].status == "protect"


def test_co_leaders_missing_baselines_and_one_week_decline(store):
    study, source = sources(store)
    layout = source.layout
    a, b = layout.members["A"], layout.members["B"]
    positions = {**layout.members, "B": b.model_copy(update={"band": a.band, "pairs": a.pairs})}
    overlaps = tuple(_overlaps(positions, {(a.market, a.band): ["A", "B"]}))
    layout = layout.model_copy(update={"members": positions, "overlaps": overlaps})
    business = source.plan.business
    page, = business.channels
    items = [r.model_copy(update={"current": r.current.model_copy(update={"units": Decimal(120)})})
             for r in page.products]
    business = business.model_copy(update={"channels": (page.model_copy(update={"products": tuple(items)}),)})
    tied = build_portfolio_plan(study, layout, business, source.strength, channel="专业电商", brand="样牌")
    assert all(r.role == "core_sales_candidate" and "并列" in r.reasoning for r in tied.roles)
    assert tied.replacement_reviews
    # The lower-volume, declining B is a swap candidate only if every
    # existing coverage cell remains after removal, and never if B leads.
    different = build_portfolio_plan(study, layout, source.plan.business, source.strength,
                                     channel="专业电商", brand="样牌")
    cell = Coverage(kind="band", market="厨房", band=a.band, value=None, need=None, label=a.band, skus=["A", "B"])
    keep, swap = rank_actions(different, [cell], _actions(different, [cell], None, True))
    assert keep.status == "protect" and swap.status == "test_swap" and swap.removed[0].sku == "B"
    assert swap.comparable_decrease == 7200
    unique = cell.model_copy(update={"skus": ("B",)})
    assert all(x.status == "protect" for x in _actions(different, [unique], None, True))
    leading = tuple(r.model_copy(update={"current": r.current.model_copy(update={"units": Decimal(160)})})
                    if r.sku == "B" else r for r in page.products)
    market = source.layout.model_copy(update={"members": {**positions, "B": b.model_copy(update={"pairs": a.pairs})}})
    base = business.model_copy(update={"channels": (page.model_copy(update={"products": leading}),)})
    upgrade = build_portfolio_plan(study, market, base, source.strength, channel="专业电商", brand="样牌")
    high = next(r for r in upgrade.roles if r.identity.sku == "A")
    assert high.role == "upgrade_candidate" and high.anchor_sku == "B" and "未见同任务新增" in high.reasoning
    assert not get(store, weeks=1).portfolio_plan.replacement_reviews
    store.catalog.retail["A"] = store.catalog.retail["A"][1:]
    assert not get(store).coverage_review.eligible_skus
    store.catalog.retail["A"] = tuple(period("A", w, 0, 0, "专业电商") if i < 4 else
                                      period("A", w, 30, 3000, "专业电商")
                                      for i, w in enumerate(store.weekly_edition.weeks))
    action = next(a for a in get(store).coverage_review.actions if a.removed[0].sku == "A")
    assert action.comparable_decrease == 0 and not action.overlap_reviews


def test_bad_scope_member_price_or_node_and_unauthorized_trial_are_rejected(store):
    study, source = sources(store)
    with pytest.raises(ValueError):
        build_portfolio_plan(study, source.layout, source.plan.business, source.strength, channel="专业电商")
    for skus in ([], ["A"], ["A", "A"]):
        with pytest.raises(ValueError):
            PortfolioTrial(remove_skus=skus)
    args = request(store, portfolio_trial={"remove_skus": ["A", "B"]})
    for change in [dict(version=None), dict(week="26W08"), dict(view="portfolio"), dict(weeks=1), dict(offset=1)]:
        with pytest.raises(ValueError):
            SizingRequest(**(args | change))
    member = source.layout.members["A"]
    for update in ({"band": "低"}, {"price_evidence": "stale"},
                   {"pairs": (member.pairs[0].model_copy(update={"question_nodes": ("wrong",)}),)}):
        members = {**source.layout.members, "A": member.model_copy(update=update)}
        with pytest.raises(ValueError):
            review_coverage(study, replace(source, layout=source.layout.model_copy(update={"members": members})), "id")
    with pytest.raises(ValueError):
        get(store, portfolio_trial={"remove_skus": ["A", "X"]})


async def receipt(session, args):
    result = await session.call_tool(cli.MARKET_SIZE.name, args)
    assert not result.isError, result.content
    return result.structuredContent


def test_sdk_schema_joint_action_and_follow_ups(store):
    async def run():
        async with client(cli.application(store, "fixture")) as session:
            for args in (request(store), request(store, portfolio_trial={"remove_skus": ["B", "A"]})):
                validate(args, cli.MARKET_SIZE.inputSchema)
                result = await receipt(session, args)
                validate(result, cli.MARKET_SIZE.outputSchema)
                review = result["coverage_review"]
                assert len(review["actions"]) == (1 if args.get("portfolio_trial") else 2)
                if review["remove_skus"]:
                    row, = review["actions"]
                    assert [m["sku"] for m in row["removed"]] == ["B", "A"]
                    assert Decimal(row["exposed_revenue"]) == 19200
                for question in result["follow_ups"]:
                    follow = dict(question=question["question"], analysis_id=result["analysis_id"])
                    assert (await receipt(session, dict(args, follow_up=follow)))["reply"] == question

    asyncio.run(run())

@pytest.mark.skipif(not shutil.which("node"), reason="MCP to manager card needs Node")
def test_mcp_bound_actions_cards_and_wrong_receipts_in_node(store):
    async def run():
        proof = request(store, view="portfolio", portfolio_focus="overview")
        del proof["brand"]
        rows = []
        for data in [store, replace(store, market_bands=None)]:
            async with client(cli.application(data, "fixture")) as session:
                portfolio = await receipt(session, proof)
                ordinary = request(data)
                joint = request(data, portfolio_trial={"remove_skus": ["B", "A"]})
                rows.append([proof, portfolio, ordinary, await receipt(session, ordinary),
                             joint, await receipt(session, joint)])
        return rows

    script = r"""
        import assert from "node:assert/strict";
        import {readFileSync} from "node:fs";
        import * as route from "./dispatch.mjs";
        import {acceptStudy} from "./study-receipt.mjs";
        import {captureReceipt, followEvidence, resolveFollow} from "./follow-binding.mjs";
        import {managerCard} from "../feishu-expert/card.mjs";
        const {default:adapter}=await import("./studies/PI-03.mjs");
        const signal=new AbortController().signal;
        for(const [proof,portfolio,ordinary,singles,joint,both] of JSON.parse(readFileSync(0,"utf8"))){
          const {scope,version,windows,roster,weekly_edition}=portfolio;
          const question="PI-03",weekly_version=weekly_edition.version;
          const prompts=["样牌冰箱专业电商哪些要补位，哪些要合并或保留？",
            "样牌冰箱专业电商，XY-505A撤下后会失去哪些覆盖？",
            "样牌冰箱专业电商，XY-505A和XY-600B一起撤下后会失去哪些覆盖？"];
          for(const [i,prompt] of prompts.entries()){
            const [request,data]=i===2 ? [joint,both] : [ordinary,singles];
            const members=["A","B"].slice(0,i).map(key=>{
              const {sku,model,brand}=roster.find(m=>m.sku===key);
              return {sku,model,brand,role:"own",requested:model};
            });
            const approval={question,prompt,scope,weekly_version,request,...(i===1 && {remove_skus:["A"]})};
            const ctx={question,prompt,models:members.map(m=>m.model),category:proof.category_code,
              channel:proof.channel,channels:[proof.channel],
              ...(i && {participants:{...approval,members,roster,weeks:windows.current,windows,version}})};
            const args=adapter.args(ctx);
            assert.deepEqual({...args,version},request);
            if(i) args.version=version;
            const task={args,question,tool:"get_market_size",skill:"catforge-market-map",prompt,
              models:ctx.models,study:{adapter,ctx:{...ctx,args}}};
            const result=acceptStudy(task,captureReceipt(task.tool,args,structuredClone(data)));
            assert.equal(result.followUps.length,3);
            assert.deepEqual(result.subjects,ctx.models);
            const label=data.coverage_review.comparable_bands?"优先保留":"暂不能确认撤款";
            assert.ok(result.report.includes(label),result.report);
            if(i) assert.ok(result.sections.find(s=>/优先保留|承接待核/.test(s.label)).body.includes("XY-505A"));
            if(!i || route.dispatchConfirmedPortfolio){
              const calls=[];
              const ops={read(tool,query){
                calls.push(query);
                return captureReceipt(tool,query,structuredClone(query.view==="portfolio" ? portfolio : data));
              },pick:()=>"PICK 0 1 2"};
              const answer=i ? await route.dispatchConfirmedPortfolio(prompt,signal,ops,approval)
                             : await route.dispatch(prompt,signal,ops);
              assert.deepEqual(calls,i?[proof,args]:[args]);
              const card=JSON.stringify(managerCard(answer));
              assert.ok(card.includes(label) && Buffer.byteLength(card)<28000);
              const evidence=followEvidence(answer);
              assert.equal(evidence.order.length,3);
              for(const [index,n] of evidence.order.entries()){
                const {question,answer}=data.follow_ups[n-1];
                assert.deepEqual(await resolveFollow(evidence,{number:index+1,question},signal,assert.fail),
                  {question,answer});
              }
            }
            for(const change of [
              d=>d.portfolio_plan.roles[0].identity.brand="其他",
              d=>d.portfolio_plan.business.windows.current.reverse(),
              d=>d.portfolio_plan.business.members.pop(),
              d=>d.coverage_review.actions.pop(),
              d=>d.coverage_review.actions[0].removed[0].model="XY-999A",
              d=>d.coverage_review.actions[0].removed[0].role="unconfirmed",
              d=>d.coverage_review.actions[0].lost=[99999],
              d=>d.coverage_review.links.pop(),
              d=>d.coverage_review.actions[0].exposed_revenue="0",
              d=>d.coverage_review.price_period="25W01",
              d=>d.provenance.evidence[0].field_path="/coverage_review/actions",
              d=>d.report.findings[2].detail="可以立即下架",
              d=>d.follow_ups[0].answer="可直接换代",
              d=>d.gaps.pop()
            ]){
              const copy=structuredClone(data);
              change(copy);
              assert.throws(()=>adapter.verify(copy,task.study.ctx),change.toString());
            }
          }
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(run())), text=True)
