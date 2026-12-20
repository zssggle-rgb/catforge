"""BA-02. Small independent ledgers, channel boundaries and original receipts."""

import asyncio
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.brand_exposure import review_channel
from catforge_gtm.brand_risk import read_brand_risk
from catforge_gtm.brand_performance import read_brand_performance
from catforge_gtm.catalog import Weekly, canonical_hash
from catforge_gtm.consumer_map import read_consumer_map
from catforge_gtm.market_environment import read_environment
from catforge_gtm.market_size import read_market_study
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from test_knowledge import bundle
from test_market import snap
from test_market_size import sized
from test_portfolio_contributions import brand
from test_product_diagnosis import with_history
from test_transport import client


QUERY = dict(category_code="REFRIGERATOR", brand="容声", view="brand_risk")


def _report(snapshot, **options):
    query = SizingRequest(**(QUERY | {"channel": "电商"} | options))
    return get_market_size({"REFRIGERATOR": snapshot}, query)


def _sales(snapshot, a, b, x, members="AB"):
    brand(snapshot, members)
    for sku, amounts in zip("ABX", (a, b, x), strict=True):
        snapshot.catalog.retail[sku] = tuple(
            Weekly(sku=sku, channel="电商", week=f"26W{i:02}", quantity=i if value else 0, amount=value,
                   evidence_id=f"{sku}:{i}", source="fixture")
            for i, value in enumerate(amounts, 1) if value != "-")
    return snapshot


def test_full_denominators_independent_of_page_and_all_tied_exclusions(sized):
    _sales(sized, [5000, 4500, 4000], [5000, 4500, 4000], [40000, 41000, 42000])
    first = _report(sized, limit=1)
    d = first.decisions[0]
    assert d.urgency == "persistent" and d.exposure_cny == 1000
    assert [p.share_pct for p in d.three.periods] == [20, 18, 16]
    assert all(p.market_revenue == 50000 for p in d.three.periods)
    assert d.three.members_sha256 == canonical_hash(["A", "B", "X"])
    assert d.three.periods[-1].evidence_sha256 == canonical_hash(["A:3", "B:3", "X:3"])
    assert [t.sku for t in d.exclusions] == ["A", "B"]
    assert [t.sku for t in d.biggest_declines] == ["A", "B"]
    assert all(t.still_declining and t.remaining_pct[-1] == Decimal(400000) / 46000 for t in d.exclusions)
    assert d.matched.own_skus == 2
    r, = first.reviews
    assert r.risk == 0 and r.opportunity == 1 and r.overlap_skus == 1
    assert first.decisions[1].capture == "unknown"
    assert "1,000.00元" in first.follow_ups[1].answer
    assert "承接证据不足" in first.follow_ups[2].answer
    assert "量额反向" in first.follow_ups[0].answer
    assert "并列" in first.follow_ups[0].answer
    assert first.priority_signals[1] not in first.signals
    second = _report(sized, offset=1, limit=1, version=first.version)
    assert second.analysis_id != first.analysis_id and second.signals != first.signals
    assert second.decisions == first.decisions and second.reviews == first.reviews
    assert first.report == second.report and first.follow_ups == second.follow_ups
    assert second.priority_signals == first.priority_signals
    with pytest.raises(ValueError, match="超出"):
        _report(sized, offset=first.signal_count, version=first.version)


def test_removal_tests_all_tied_leaders_and_uses_both_sides(sized):
    _sales(sized, [8000, 7000, 4000], [2000, 2000, 4000], [40000, 41000, 42000])
    d = _report(sized).decisions[0]
    assert d.urgency == "sensitive" and d.exposure_cny == 1000
    assert [x.still_declining for x in d.exclusions] == [False, True]
    assert d.exclusions[0].remaining_pct[0] == Decimal(200000) / 42000
    assert d.exclusions[1].remaining_pct[0] == Decimal(800000) / 48000
    _sales(sized, [100, 90, 80], [None, None, None], [100, 110, 120])
    d = _report(sized).decisions[0]
    assert d.exclusions[0].still_declining is None and d.exclusions[0].remaining_pct == (None,) * 3


def test_disjoint_cohorts_recovery_missing_third_period_and_zero(sized):
    _sales(sized, [100, 80, 60], ["-", 0, 300], [100, 120, 140])
    d = _report(sized).decisions[0]
    assert d.urgency == "check_sample" and d.exposure_cny == 20
    assert d.matched.brand_skus == 2 and d.three.brand_skus == 1
    assert [p.share_pct for p in d.matched.periods] == [40, 72]
    assert [p.share_pct for p in d.three.periods] == [50, 40, 30]
    _sales(sized, [100, 80, 90], [0, 0, 0], [100, 120, 110])
    result = _report(sized)
    assert result.decisions[0].urgency == "recovered" and "回升" in result.follow_ups[1].answer
    skipped = _report(sized, compare_week="26W01")
    assert skipped.decisions[0].urgency == "watch" and not skipped.earlier_window
    _sales(sized, [0, 90, 80], [0, 0, 0], [0, 110, 120])
    d = _report(sized).decisions[0]
    assert d.three.periods[0].share_pct is None and d.urgency == "watch" and d.exposure_cny is None
    _sales(sized, [100, 90, 80], [0, 0, 0], [100, 110, 120])
    assert _report(sized, weeks=2).concentration[0].gross_growth is None
    assert _report(sized, week="26W01").reviews[0].risk is None


def test_directional_contribution_at_half_and_mixed_ownership(sized):
    _sales(sized, [50, 50, 60], [50, 50, 60], [80, 80, 65], members="ABX")
    result = _report(sized)
    c, = result.concentration
    assert result.brand_members == 3 and result.brand_own_members == 2
    assert c.growth_leaders == ("A型-1", "B型-1") and c.half_or_more and c.turns_nonpositive
    assert c.after_one_leader == -5 and c.net_revenue == 5 and c.gross_growth == 20 and c.gross_decline == 15
    assert c.largest_growth_share_pct == 50 and c.top_three_growth_share_pct == 100
    assert "任一并列" in result.follow_ups[0].answer
    _sales(sized, [50, 50, 40], [50, 50, 30], [80, 80, 100], members="ABX")
    result = _report(sized)
    d = result.decisions[result.reviews[0].opportunity]
    assert d.capture == "captured" and not d.matched.own_skus
    assert "非本品" in result.follow_ups[2].answer
    c = result.concentration[0]
    assert c.growth_count == 1 and c.net_revenue < 0 and not c.turns_nonpositive


def test_latest_week_recovery_does_not_erase_long_window_or_trigger_action(sized):
    sales = [8, 8, 8, 8, 6, 6, 2, 8]
    snapshot = _sales(with_history(sized), sales, [0] * 8, [20 - v for v in sales])
    data = _report(snapshot, weeks=2)
    d = data.decisions[0]
    assert d.urgency == "check_sample" and d.latest_share_change_pp == 30
    assert [p.share_pct for p in d.three.periods] == [40, 30, 25]
    assert d.exposure_cny == 2 and "末周份额较上周回升" in data.follow_ups[1].answer
    # A missing older cell changes only C3. It is not a zero sale.
    snapshot.catalog.retail["A"] = tuple(r for r in snapshot.catalog.retail["A"] if r.week != "26W03")
    current = _report(snapshot, weeks=2)
    m = next(row for row in current.decisions if row.kind == "market")
    assert m.urgency == "watch" and m.three.brand_skus == 1 and m.matched.brand_skus == 2
    assert m.exposure_cny is None and m.three.periods[0].share_pct == 0


def test_dual_signals_do_not_hide_the_next_opportunity_or_rank_by_percentage(sized):
    data = _report(_sales(sized, [50, 45, 40], [50, 45, 40], [400, 410, 420]))
    risk, candidate = data.decisions[:2]
    first = risk.model_copy(update={"capture": "lagging"})
    second = first.model_copy(update={"exposure_cny": first.exposure_cny / 2, "key": "small", "capture": "none"})
    groups = [{"A"}, {"B"}, {"B","X"}]
    review = review_channel([second, first, candidate], "电商", groups)
    assert review.risk == 1 and review.opportunity == 2 and review.overlap_skus == 1
    reverse = review_channel([first, second, candidate], "电商", groups)
    assert reverse.risk == 0 and reverse.opportunity == 2 and reverse.overlap_skus == 0


def test_partial_brand_sample_and_repeated_older_cells_fail_closed(sized):
    _sales(sized, [100, None, 60], [100, "-", 30], [100, 120, 140])
    result = _report(sized)
    assert result.concentration[0].matched_skus == 0 and result.concentration[0].half_or_more is None
    assert all(not d.matched.brand_skus for d in result.decisions)
    study = read_market_study(sized)
    env = read_environment(sized, study, read_consumer_map(sized))
    perf = read_brand_performance(sized, study, "容声")
    with pytest.raises(ValueError, match="名单"):
        read_brand_risk(sized, study, perf.model_copy(update={"members": perf.members[:-1]}), env)
    sized.catalog.retail["X"] += sized.catalog.retail["X"][:1]
    with pytest.raises(ValueError, match="重复"):
        read_brand_risk(sized, study, perf, env)

@pytest.mark.skipif(not shutil.which("node"), reason="Node required for the study receipt checks")
def test_risk_mcp_receipt_paging_and_bound_followups(sized):
    async def read_cases():
        snapshot = with_history(sized)
        brand(snapshot, "AB")
        for sku, rows in snapshot.catalog.retail.items():
            snapshot.catalog.retail[sku] = rows + tuple(
                r.model_copy(update={"channel": "另渠道", "evidence_id": "other:" + r.evidence_id})
                for r in rows if r.week >= "26W05" or sku == "X")
        cases, replies = [], []
        async with client(cli.application(snapshot, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)

            async def read(**opts):
                args = QUERY | {"weeks": 4} | opts
                raw = await session.call_tool(tool.name, args)
                assert not raw.isError, raw.content[0].text[:150]
                return args, raw.structuredContent

            cases.append(await read())
            data = cases[0][1]
            validate(data, tool.outputSchema)
            for q in data["follow_ups"]:
                _, again = await read(ai=False, version=data["version"], follow_up=dict(
                    analysis_id=data["analysis_id"], question=q["question"]))
                assert again["reply"] == q
                replies.append(again)
            cases.append(await read(channel="电商", limit=1, market="厨房"))
            cases.append(await read(channel="电商", limit=1, market="厨房", version=data["version"], offset=1))
            cases.append(await read(weeks=1, week="26W01"))
            cases.append(await read(weeks=2, week="26W08", compare_week="26W03", brand="X"))
            cases.append(await read(weeks=2, channel="电商"))
            for bad in (dict(brand=None), dict(brand="unknown"), dict(version="wrong"), dict(channel="门店"),
                        dict(weeks=14), dict(offset=1), dict(compare_week="26W07")):
                assert (await session.call_tool(tool.name, QUERY | {"weeks": 4} | bad)).isError
        return cases, replies

    script = """
        import {readFileSync} from "node:fs";
        import assert from "node:assert/strict";
        import { dispatch } from "./dispatch.mjs";
        import { captureReceipt, followEvidence, resolveFollow } from "./follow-binding.mjs";
        import { managerCard } from "../feishu-expert/card.mjs";
        import { skillInstructions } from "./runtime.mjs";
        const { default: study } = await import("./studies/BA-02.mjs");
        const [cases,replies] = JSON.parse(readFileSync(0,"utf8"));
        for (const [args,data] of cases) assert.equal(study.verify(data,{args}),true);
        const [args,data] = cases[0];
        for (const patch of [{brand:"其他"},{market:"厨房"},{week:"26W05"},{category_code:"TV"},{weeks:2},
          {channel:"平台电商"},{version:"other"},{offset:1},{limit:1},{view:"size"},{fields:["M1"]}])
          assert.throws(()=>study.verify(data,{args:{...args,...patch}}));
        for (const mutate of [d=>d.concentration.reverse(),d=>d.reviews.reverse(),d=>d.earlier_window.push("26W01"),
          d=>d.brand_name="其他",d=>d.version="wrong",d=>d.weekly_edition.version="wrong",
          d=>d.concentration[1].gross_growth="1",d=>d.signals.reverse(),d=>d.windows.previous.reverse(),
          d=>d.decisions[0].matched.periods[1].market_revenue="1",d=>d.decisions[0].evidence_sha256="fake",
          d=>d.decisions[0].matched.members_sha256=d.decisions[0].matched.evidence_sha256,
          d=>d.reviews[0].risk=1,d=>d.signal_count++,d=>d.next_offset=0,d=>d.gaps.pop(),
          d=>d.provenance.evidence[0].field_path="/concentration/1",
          d=>d.report.findings[0].evidence_refs=d.report.findings[3].evidence_refs,d=>d.follow_ups[0].answer="换答"]) {
          const bad=structuredClone(data);
          mutate(bad);
          assert.throws(()=>study.verify(bad,{args}));
        }
        const signal=new AbortController().signal;
        const ask = draft => dispatch("容声冰箱最值得先处理的风险和机会有哪些？",signal,{
          read(tool,query){
            assert.equal(tool,"get_market_size");
            assert.deepEqual(query,args);
            return captureReceipt(tool,query,structuredClone(data));
          },
          pick(skill,input){
            assert.equal(skill,"catforge-business-performance");
            assert.match(skillInstructions(skill,input.study),/BA-02 品牌经营风险与机会/);
            assert.doesNotMatch(JSON.stringify(input),/members_sha256|evidence_ids|analysis_id|weekly_edition/);
            return draft;
          }
        });
        const brief=await ask("PICK 1 1 3");
        assert.equal(brief.actionSource,"agent");
        assert.equal((await ask("PICK 9 9 9")).actionSource,"default");
        const card=JSON.stringify(managerCard(brief));
        for (const term of ["容声","风险与反证","增长与承接","增长依赖","第三个完整窗口","不能跨渠道合计","来源"])
          assert.ok(card.includes(term),term);
        assert.doesNotMatch(card,/members_sha256|evidence_ids|analysis_id|weekly_edition/);
        const proof=followEvidence(brief);
        assert.ok(proof && brief.followUps.length===3 && brief.followUps[0].question===data.follow_ups[2].question);
        for (const [i,item] of brief.followUps.entries()){
          const choice={number:i+1,question:item.question};
          const saved=replies.find(r=>r.reply.question===item.question);
          const read=(tool,query)=>{
            assert.deepEqual(query,{...args,version:data.version,ai:false,
              follow_up:{analysis_id:data.analysis_id,question:item.question}});
            return captureReceipt(tool,query,structuredClone(saved));
          };
          assert.deepEqual(await resolveFollow(proof,choice,signal,()=>assert.fail()),item);
          assert.deepEqual(await resolveFollow(structuredClone(proof),choice,signal,read),item);
          const bad=await resolveFollow(structuredClone(proof),choice,signal,(tool,query)=>{
            const changed=structuredClone(saved);
            changed.reply.answer="错绑";
            return captureReceipt(tool,query,changed);
          });
          assert.ok(bad.clarification);
        }
    """
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(read_cases())), text=True)
