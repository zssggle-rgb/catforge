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
from catforge_gtm.catalog import Material, Weekly
from catforge_gtm.categories import RoutingError
from catforge_gtm.competitor_layout import rank_brand_layouts
from catforge_gtm.competitor_profile import (AudienceEvidence, AudienceGroup, competitor_profile_report,
                                           read_competitor_profile)
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.market_size_report import OperatingInput, SizingRequest, get_market_size
from test_product_value import bundle, sized, snap, valued
from test_transport import client


@pytest.fixture
def mixed(valued):
    for sku in ("A", "B", "X", "Z"):
        product = valued.catalog.products[sku]
        valued.catalog.products[sku] = product.model_copy(update={"brand": "甲甲"})
    return valued


def query(**extra):
    return dict(category_code="REFRIGERATOR", brand="甲甲", view="competitor_profile") | extra


def report(snapshot, **extra):
    return get_market_size({"REFRIGERATOR": snapshot}, SizingRequest(**query(**extra)))


def rows(snapshot, sku, amount, quantity, channel="电商", week="26W03"):
    snapshot.catalog.retail[sku] = (Weekly(sku=sku, week=week, channel=channel, quantity=quantity, amount=amount,
                                          source="test", evidence_id=f"{sku}:{week}:{channel}"),)


def test_multiweek_boundary_unknown_and_shared_fields(mixed):
    d = report(mixed, weeks=2)
    assert d.layout_version == "1.1" and d.method_version == "1.0"
    other, main = d.layout_comparison.channels
    assert other.channel == "另渠道" and other.leaders == ("X",)
    assert not other.bands and other.unpriced_revenue == 140
    assert other.overlapping_skus == ("X",) and other.field_ranking.first == (0, 1)
    assert all(g.skus == ("X",) and g.revenue == 140 and g.share_pct == 100 for g in other.fields)
    assert other.removals[0].remaining_revenue is None and not other.removals[0].fields.first
    assert main.channel == "电商" and main.complete_skus == ("A",)
    assert main.positive_skus == ("A", "B") and main.reported_skus == ("A", "B", "X")
    assert main.unpriced_skus == ("X", "Z") and main.unpriced_revenue == 0
    low, high = main.bands
    assert low.revenue == Decimal("259.999") and high.revenue == 300
    assert low.skus == ("A", "B") and high.skus == ("A",)
    assert main.band_ranking.first == (1,) and main.band_ranking.second == (0,)
    assert main.removals[0].bands.first == (0,) and main.removals[0].bands.first_pct == 100
    assert main.removals[0].remaining_revenue == Decimal("99.999")
    assert not main.field_ranking.first
    assert "首位变化" in d.follow_ups[1].answer and "系列" in d.follow_ups[2].answer
    assert "我品2款、竞品2款" in d.report.findings[2].detail
    assert len(d.layout_comparison.value_only) == 3 and not d.layout_comparison.shared
    scoped = report(mixed, market="厨房", channel="电商")
    assert len(scoped.members) == 3 and len(scoped.layouts) == 1
    assert scoped.layout_comparison.channels[0].bands[0].revenue == Decimal("99.999")


def test_brand_winner_outside_band_and_tied_models(mixed):
    rows(mixed, "A", 90, 1)
    rows(mixed, "B", 90, 1)
    rows(mixed, "X", 150, 1)
    first = report(mixed, channel="电商")
    assert "不在首档" in first.follow_ups[0].answer
    channel, = first.layout_comparison.channels
    assert channel.leaders == ("X",)
    assert channel.bands[0].leaders == ("A", "B")
    assert [t.sku for t in channel.removals] == ["A", "B", "X"]
    for trial in channel.removals[:2]:
        assert not trial.brand_leader and trial.leading_bands == (0,) and trial.remaining_revenue == 240
        assert trial.bands.first == (1,) and trial.bands.first_pct == Decimal("62.5")
        assert trial.bands.lead_pp == 25
    assert channel.removals[-1].bands.first == (0,) and not channel.removals[-1].fields.first
    rows(mixed, "X", 180, 1)
    tied = report(mixed, channel="电商").layout_comparison.channels[0]
    assert tied.band_ranking.first == (0, 1) and tied.band_ranking.lead_pp == 0
    rows(mixed, "B", 180, 2)
    assert report(mixed, channel="电商").layout_comparison.channels[0].leaders == ("B", "X")


def test_unknown_and_zero_are_distinct(mixed):
    for sku in ("A", "B", "X"):
        rows(mixed, sku, None, None)
    missing = report(mixed, channel="电商")
    assert missing.layouts[0].totals.current.revenue is None
    assert "销额未知" in missing.report.findings[0].detail
    rows(mixed, "X", 0, 0)
    empty = report(mixed, channel="电商")
    assert empty.layouts[0].totals.current.revenue == 0
    c, = empty.layout_comparison.channels
    assert c.reported_skus == ("X",) and not c.positive_skus
    assert not c.field_ranking.first and not c.removals and not c.bands
    assert c.fields[0].share_pct is None and c.fields[0].revenue == 0
    rows(mixed, "A", 100, 1)
    limited = report(replace(mixed, market_bands=None), channel="电商")
    assert limited.layout_comparison.price_period is None and not limited.layout_comparison.channels[0].bands
    assert "价带重点待核" in limited.report.findings[0].detail


def test_shared_question_and_series_evidence(mixed):
    def series(value):
        return Material(kind="parameter", label="product_series", value=value, source="test", evidence_id=value)
    mixed.catalog.materials["X"] += (series("系列甲"),)
    mixed.catalog.materials["A"] += (series("系列乙"), series("系列丙"))
    selection = SizingFilter()
    study = read_market_study(mixed)
    data = read_competitor_profile(mixed, study, selection, brand="甲甲")
    assert data.series_status == "partial" and data.series_groups[0].series == "系列甲"
    assert "A" in data.series_unknown_skus
    x = next(m for m in data.members if m.market.sku == "X")
    question = x.market.fields[0].questions[0].node

    def paired(node, ids=("fixture",)):
        evidence = AudienceEvidence(sku="X", question_node=node, evidence_ids=ids)
        group = AudienceGroup(code="A1", name="家庭", skus=("X",), evidence=(evidence,))
        return data.model_copy(update={"audience_groups": (group,), "no_common_audience_skus": ("A", "B", "Z")})

    match = rank_brand_layouts(paired(question), study)
    assert match.both_skus == ("X",) and len(match.shared) == 4
    assert {g.field for g in match.shared} == {"M1", "M2"}
    assert not rank_brand_layouts(paired("wrong"), study).shared
    assert not rank_brand_layouts(paired(question, ()), study).shared
    assert "同题证据" in competitor_profile_report(paired(question), OperatingInput(**query()), study).report.findings[2].detail
    assert competitor_profile_report(data, OperatingInput(**query())).layout_version is None
    for patch in (dict(members=data.members[:-1]), dict(version="old"), dict(members=data.members * 2)):
        with pytest.raises(ValueError):
            rank_brand_layouts(data.model_copy(update=patch), study)
    with pytest.raises(ValueError):
        rank_brand_layouts(data, study.model_copy(update={"observations": study.observations * 2}))
    with pytest.raises((RoutingError, ValueError)):
        read_competitor_profile(mixed, study, SizingFilter(weeks=2), brand="甲甲")
    with pytest.raises((RoutingError, ValueError)):
        report(mixed, brand="不存在")

@pytest.mark.skipif(not shutil.which("node"), reason="Node validates the exact SDK receipts")
def test_sdk_layout_identity_card_and_follow_ups(mixed):
    async def capture():
        saved = []
        async with client(cli.application(mixed, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.MARKET_SIZE.name)
            for args in [query(weeks=1), query(weeks=2), query(channel="电商", market="厨房", week="26W02")]:
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content
                d = result.structuredContent
                if not saved:
                    validate(d, tool.outputSchema)
                saved.append([args, d])
            args, first = saved[0]
            for f in first["follow_ups"]:
                follow = dict(args, version=first["version"],
                              follow_up={"question": f["question"], "analysis_id": first["analysis_id"]})
                response = await session.call_tool(tool.name, follow)
                assert response.structuredContent["reply"] == f
                assert (await session.call_tool(tool.name, dict(follow, channel="电商"))).isError
            for override in [dict(channel="未发布"), dict(brand="其他"), dict(week="26W99"),
                             dict(market="未登记"), dict(offset=1, version=first["version"]),
                             dict(market="厨房", fields=["M1"]), dict(version="old")]:
                assert (await session.call_tool(tool.name, args | override)).isError
        study = read_market_study(mixed)
        profile = read_competitor_profile(mixed, study, SizingFilter(), brand="甲甲")
        legacy = competitor_profile_report(profile, OperatingInput(**args))
        saved.append([args, legacy.model_dump(mode="json")])
        x = next(m for m in profile.members if m.market.sku == "X")
        e = AudienceEvidence(sku="X", question_node=x.market.fields[0].questions[0].node, evidence_ids=("a:1",))
        group = AudienceGroup(code="tag", name="家庭", skus=("X",), evidence=(e,))
        paired = profile.model_copy(update={"audience_groups": (group,), "no_common_audience_skus": ("A", "B", "Z")})
        linked = competitor_profile_report(paired, OperatingInput(**args), study)
        saved.append([args, linked.model_dump(mode="json")])
        return saved

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import adapter from './studies/CR-01.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const saved=JSON.parse(readFileSync(0,'utf8'));
for (const [args,d] of saved) assert.equal(adapter.verify(d,{args}),true);
const [args,d]=saved[0];
const prompt='甲甲冰箱在哪些价带和战场重点布局？';
const signal=new AbortController().signal;
const read=(tool,q)=>{
  assert.equal(tool,'get_market_size');assert.deepEqual(q,args);
  return captureReceipt(tool,q,structuredClone(d));
};
for (const pick of ['PICK 1 1 2','PICK 999 999 999']) {
  const result=await dispatch(prompt,signal,{read,pick:()=>pick});
  const card=managerCard(result);
  assert.ok(Buffer.byteLength(JSON.stringify(card))<=28000);
  const text=JSON.stringify(card.body.elements.filter(e=>e.tag!=='collapsible_panel'));
  for (const s of ['甲甲','另渠道','电商','价带重点待核','跨战场','逐一移去','系列','厨房','同题']) assert.ok(text.includes(s),s);
  const binding=followEvidence(result);
  assert.equal(binding.order.length,3);
  for (const [i,n] of binding.order.entries()) {
    const {question,answer}=d.follow_ups[n-1];
    assert.deepEqual(await resolveFollow(binding,{number:i+1,question},signal,()=>assert.fail()),{question,answer});
  }
}
for (const change of [
  r=>r.brand='另品牌',r=>r.market='厨房',r=>r.members[0].role='competitor',
  r=>r.members[0].values.VALUE1[0].quote='错引',r=>r.windows.current=['26W02'],
  r=>r.layout_comparison.channels[0].rows[0].amount='0',r=>r.layout_comparison.channels[1].rows.pop(),
  r=>r.layout_comparison.channels[0].fields.pop(),r=>r.layout_comparison.channels[1].bands.reverse(),
  r=>r.layout_comparison.channels[0].removals[0].remaining_revenue='0',
  r=>r.layout_comparison.channels[1].band_ranking.first=[],r=>r.layout_comparison.channels[0].overlapping_skus=[],
  r=>r.report.findings[0].evidence_refs=r.report.findings[1].evidence_refs,
  r=>r.provenance.evidence[0].field_path='/members',r=>r.follow_ups[1].answer='其他',r=>r.gaps=[],
  r=>r.series_unknown_skus=[],r=>r.layout_comparison.both_skus=['X'],r=>r.version='other'
]) {
  const changed=structuredClone(d);change(changed);
  assert.throws(()=>adapter.verify(changed,{args}),String(change));
}
for(const override of [{channel:'电商'},{week:'26W02'},{weeks:2},{brand:'乙乙'},{fields:['M1']},
  {market:'厨房'},{offset:1},{version:'other'},{category_code:'TV'},{view:'competitor_strategy'}]) {
  assert.throws(()=>adapter.verify(d,{args:{...args,...override}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(capture())), text=True)
