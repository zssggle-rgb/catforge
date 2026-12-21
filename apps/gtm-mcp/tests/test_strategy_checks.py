import asyncio
import json
import shutil
import subprocess
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from jsonschema import validate

from catforge_gtm import cli
from catforge_gtm.catalog import Material, OfferDetail, Weekly
from catforge_gtm.market_size_report import SizingRequest, get_market_size
from catforge_gtm.observations import CopyRevision, Observations
from catforge_gtm.semantic import Membership
from catforge_gtm.strategy_checks import direction
from test_market_size import bundle, sized, snap
from test_product_value import valued
from test_transport import client


def args(**extra):
    return dict(category_code="REFRIGERATOR", brand="甲牌", weeks=1, view="competitor_strategy") | extra


def report(snapshot, **extra):
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**args(**extra)))


def weekly(sku, cells, channel="平台电商", width=1):
    return tuple(Weekly(sku=sku, week=f"26W{i + 1:02d}", channel=channel, quantity=qty, amount=amount,
                        evidence_id=f"{channel}:{sku}:{i}", source="test")
                 for i in range(len(cells) * width) for qty, amount in [cells[i // width]])


@pytest.fixture
def brand(valued):
    for sku in ("X", "Y"):
        valued.catalog.products[sku] = valued.catalog.products[sku].model_copy(update={"brand": "甲牌"})
    valued.knowledge.profiles["Y"].memberships.append(
        Membership(sku="Y", market="阳台", node="market:balcony", basis="verified"))
    valued.catalog.retail = {"X": weekly("X", [(1, 100), (5, 450), (9, 720)]),
                             "Y": weekly("Y", [(9, 450), (5, 200), (1, 30)])}
    return replace(valued, market_bands=None)


def test_price_mix_reversals_and_removing_the_leader(brand):
    r = report(brand)
    checks = r.strategy_checks
    ch, = checks.channels
    assert (checks.comparable, checks.sustained) == (2, 2)
    assert [m.fixed.shift for m in ch.markets] == ["toward", "away"]
    assert all(m.market_in_step and m.sensitive_skus == ("X",) for m in ch.markets)
    assert [w.observed_price for w in ch.windows] == [55, 65, 75]
    assert ch.common == ch.adjacent
    for step in ch.common:
        assert step.price == -10 and step.mix == 20 and step.delta == 10 and step.opposite
        assert step.falling == ("X", "Y") and not step.rising
    assert ch.price_sensitive_skus == ("X",) and ch.without_leader[0].steps[0].delta == -10
    assert "方向相反" in r.report.findings[0].detail and "仅" not in r.summary
    assert "移除" in r.follow_ups[2].answer
    one = report(brand, market="厨房")
    assert not one.strategy_checks.comparable and "指定单一市场" in one.summary
    with pytest.raises(ValueError, match="重复"):
        brand.catalog.retail["X"] += (brand.catalog.retail["X"][0],)
        report(brand)


def test_boundary_reversal_mixed_weeks_and_zero_denominators(brand):
    assert direction("甲", [10, 14, 15]).shift == "toward"
    assert direction("甲", [15, 14, 10]).shift == "away"
    assert direction("甲", [10, 14, Decimal("14.999999")]).shift == "no_sustained_shift"
    assert direction("甲", [19, 14, 26]).shift == "no_sustained_shift"
    assert direction(None, [19, 22, 26]).shift == "unavailable"
    brand.catalog.retail["X"] = weekly("X", [(0, 0), (1, 10), (1, 10)])
    brand.catalog.retail["Y"] = weekly("Y", [(0, 0), (2, 20), (1, 10)])
    r = report(brand)
    ch, = r.strategy_checks.channels
    assert not r.strategy_checks.comparable and ch.markets[0].fixed.shares[0] is None
    assert ch.common[0].delta is None and ch.common[1].price is None and ch.adjacent[1].price == 0
    assert ch.adjacent[1].skus == ("X", "Y")
    brand.catalog.retail["X"] = weekly("X", [(1, 0), (1, 10), (1, 10)])
    brand.catalog.retail["Y"] = weekly("Y", [(None, 0), (1, 10), (1, 10)])
    partial = report(brand)
    c, = partial.strategy_checks.channels
    assert partial.strategy_checks.comparable == 0
    assert c.windows[0].incomplete == ("Y",) and c.windows[0].paired_cells == 1
    assert c.common[0].price == 10 and c.common[0].mix == 0 and c.common[0].before == 0
    assert c.windows[0].fixed.expected_cells == 1
    short = report(brand, week="26W01")
    assert len(short.periods) == 1 and "缺连续三窗" in short.summary
    assert not short.strategy_checks.channels[0].common and "不能比较" in short.follow_ups[0].answer


def test_weight_only_tied_leaders_and_sample_conflict(brand):
    brand.catalog.retail["X"] = weekly("X", [(1, 20), (2, 40), (3, 60)])
    brand.catalog.retail["Y"] = weekly("Y", [(6, 60), (4, 40), (2, 20)])
    c, = report(brand).strategy_checks.channels
    assert all(p.price == 0 and p.mix == p.delta for p in c.common)
    assert [x.sku for x in c.without_leader] == ["X", "Y"]
    brand.catalog.retail["Y"] = weekly("Y", [(None, None), (1, 1000), (1, 1)])
    brand.catalog.retail["X"] = weekly("X", [(1, 20), (1, 10), (1, 30)])
    c, = report(brand).strategy_checks.channels
    assert c.opposite_samples == (0, 1)
    assert c.windows[1].first_seen == ("Y",) and c.common[0].skus == ("X",)
    assert c.adjacent[1].delta < 0 and c.common[1].delta > 0


def test_reversal_not_promoted_and_zero_base_kept_unknown(brand):
    brand.catalog.retail["X"] = weekly("X", [(1, 19), (1, 14), (1, 26)])
    brand.catalog.retail["Y"] = weekly("Y", [(1, 81), (1, 86), (1, 74)])
    r = report(brand)
    assert r.strategy_checks.comparable == 2 and r.strategy_checks.sustained == 0
    assert "19.00%→14.00%→26.00%" in r.report.findings[0].detail
    assert "未达到连续同向" in r.report.findings[0].detail
    brand.catalog.retail["X"] = weekly("X", [(0, 0), (0, 0), (0, 0)])
    brand.catalog.retail["Y"] = weekly("Y", [(None, None), (1, 10), (2, 20)])
    empty = report(brand)
    assert not empty.strategy_checks.channels[0].without_leader
    assert "缺少可判断" in empty.summary


def actions(brand):
    brand.catalog.materials["X"] += (Material(evidence_id="registered", source="test", kind="parameter",
                                              label="online_week", value="2026年2周"),)
    brand.catalog.offers["X"] = tuple(
        OfferDetail(platform="P", platform_sku="link", shop="店", source="test", raw_row_id=str(day),
                    day=date(2026, 1, day), collected_at=datetime(2026, 1, day, 10), evidence_id=f"offer{day}",
                    low_hand_price_cny=100 + day, goods_promotion=terms)
        for day, terms in [(4, None), (5, None), (6, None), (7, "会员")])
    revisions = tuple(CopyRevision(sku="X", period=date(2026, 1, day), source=source, titles=[str(day)],
                                   evidence_id=f"word{day}") for day, source in [(3, "a"), (5, "a"), (6, "b"), (12, "a")])
    return replace(brand, observations=Observations(scope=brand.scope, windows={}, revisions=revisions))


def test_actions_by_date_same_terms_and_source(brand):
    data = actions(brand)
    r = report(data)
    a = r.strategy_checks.actions
    assert a.any_skus == a.multiple == ("X",)
    assert a.counts == {"registration": 1, "quote": 2, "wording": 2}
    assert sum(row.crosses_start for row in a.events) == 3
    assert tuple(e.window for e in a.events) == (1, 1, 1, 1, 2)
    assert r.strategy_shift == "unverified" and r.configuration_history == "unavailable"
    assert "合计去重1款" in r.report.findings[1].detail and "首销" in r.follow_ups[1].answer
    assert "2026-01-05的105元变为2026-01-06的106元" in r.report.findings[1].detail
    assert "2026-01-05和2026-01-12的同源文案" in r.report.findings[1].detail
    early = report(data, week="26W02")
    assert early.strategy_checks.actions.counts["wording"] == 1
    assert len(early.periods) == 2 and not early.strategy_checks.comparable
    gap = report(data, compare_week="26W01")
    assert gap.strategy_checks.actions.counts == {"registration": 0, "quote": 0, "wording": 1}


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required for manager adapter tests")
def test_strategy_sdk_receipt_cards_and_bound_answers(brand):
    snapshot = actions(brand)
    weeks = [f"26W{i:02d}" for i in range(1, 13)]
    snapshot = replace(snapshot, weekly_edition=snapshot.weekly_edition.model_copy(update={"weeks": tuple(weeks)}))
    snapshot.catalog.retail["X"] = (weekly("X", [(1, 100), (5, 450), (9, 720)], width=4)
                                    + weekly("X", [(1, 100), (1, 110), (1, 120)], "专业电商", 4))
    snapshot.catalog.retail["Y"] = (weekly("Y", [(9, 450), (5, 200), (1, 30)], width=4)
                                    + weekly("Y", [(1, None), (1, 120), (1, 80)], "专业电商", 4))

    async def capture():
        saved = []
        async with client(cli.application(snapshot, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)
            for q in [args(weeks=4), args(weeks=4, channel="平台电商", market="厨房"),
                      args(week="26W01", channel="专业电商"), args(week="26W02")]:
                result = await session.call_tool(tool.name, q)
                assert not result.isError, result.content
                d = result.structuredContent
                if not saved:
                    validate(q, tool.inputSchema)
                    validate(d, tool.outputSchema)
                saved.append((q, d))
            q, d = saved[0]
            for follow in d["follow_ups"]:
                follow_request = dict(q, version=d["version"],
                                      follow_up={"question": follow["question"], "analysis_id": d["analysis_id"]})
                reply = await session.call_tool(tool.name, follow_request)
                assert reply.structuredContent["reply"] == follow
                assert (await session.call_tool(tool.name, dict(follow_request, channel="专业电商"))).isError
            for extra in [dict(brand=None), dict(brand="未授权"), dict(market="不存在"), dict(channel="其他"),
                          dict(week="26W55"), dict(weeks=14), dict(offset=1), dict(version="other")]:
                assert (await session.call_tool(tool.name, q | extra)).isError
        return saved

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import adapter from './studies/CR-02.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const saved=JSON.parse(readFileSync(0,'utf8'));
const signal=new AbortController().signal;
const prompts=['甲牌冰箱近期的产品和价格策略变了吗？','平台电商，甲牌冰箱市场为「厨房」的产品策略变了吗',
 '专业电商，甲牌冰箱的产品策略变了吗，截至26W01每期一周','截至26W02甲牌冰箱的产品策略变了吗，每期一周'];
for(const [j,[args,d]] of saved.entries()){
 assert.equal(adapter.verify(d,{args}),true);
 for(const pick of ['PICK 1 1 2','PICK 99 98 97']){
  const result=await dispatch(prompts[j],signal,{read:(name,q)=>{
    assert.equal(name,'get_market_size');assert.deepEqual(q,args);return captureReceipt(name,q,structuredClone(d));
  },pick:()=>pick});
  const card=managerCard(result);
  assert.ok(Buffer.byteLength(JSON.stringify(card))<=28000);
  const visible=JSON.stringify(card.body.elements.filter(x=>x.tag!=='collapsible_panel'));
  for(const s of ['甲牌','暂不能确认','实','首销','未映射到成交渠道','改款']) assert.ok(visible.includes(s),s);
  if(!j) for(const s of ['-10.00','+20.00','均价和同款价格项方向相反','合计去重1款','去主力款']) assert.ok(visible.includes(s),s);
  if(j>=2) assert.ok(visible.includes('缺连续三窗'));
  const binding=followEvidence(result);
  assert.equal(binding.order.length,3);
  for(const [i,n] of binding.order.entries()){
   const {question,answer}=d.follow_ups[n-1];
   assert.deepEqual(await resolveFollow(binding,{number:i+1,question},signal,()=>assert.fail()),{question,answer});
  }
 }
}
const [args,d]=saved[0];
for(const change of [
 x=>x.periods.reverse(),x=>x.channels.pop(),x=>x.channels[0].cohort_skus.pop(),x=>x.brand='乙牌',
 x=>x.profile.question_id='CR-02',x=>x.profile.members[0].role='own',x=>x.profile.weekly_edition.version='old',
 x=>x.strategy_checks.actions.multiple=[],x=>x.strategy_checks.actions.scope='平台电商',
 x=>x.observed_actions[0].quote_changes[0].current.shop='另一家',x=>x.observed_actions[0].wording_changes[0].current.source='b',
 x=>x.strategy_checks.channels[0].rows.pop(),x=>x.strategy_checks.channels[0].common[0].mix='999',
 x=>x.strategy_checks.channels[0].without_leader.pop(),x=>x.strategy_checks.channels[0].windows.reverse(),
 x=>x.strategy_shift='changed',x=>x.configuration_history='available',x=>x.follow_ups[1].answer='确定新品',
 x=>x.gaps=[],x=>x.provenance.evidence[0].field_path='/summary',x=>x.report.findings.reverse(),
]){
 const altered=structuredClone(d);change(altered);
 assert.notDeepEqual(altered,d,String(change));
 assert.throws(()=>adapter.verify(altered,{args}),String(change));
}
for(const override of [{view:'size'},{category_code:'TV'},{brand:'其他'},{market:'厨房'},{channel:'专业电商'},
 {version:'old'},{weeks:1},{week:'26W02'},{offset:1},{dimension:'sku'},{fields:['M1']}]) {
 assert.throws(()=>adapter.verify(d,{args:{...args,...override}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(capture())), text=True)
