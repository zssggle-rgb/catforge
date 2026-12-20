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
from catforge_gtm.battlefield_strength import read_battlefield_strength
from catforge_gtm.battlefield_strength_report import StrengthPage, strength_report
from catforge_gtm.catalog import Weekly, canonical_hash
from catforge_gtm.market_size import SizingFilter, read_market_study
from catforge_gtm.product_value import read_product_value_map
from catforge_gtm.product_value_report import ValueMapRequest, get_product_value_map
from catforge_gtm.strength_review import HIGH, LOW, classify, contrast_price_cells
from test_product_value import bundle, sized, snap, valued
from test_transport import client


def query(**extra):
    return dict(category_code="REFRIGERATOR", view="battlefield_strength", limit=15, weeks=1) | extra


def report(snapshot, **extra):
    return get_product_value_map({"REFRIGERATOR": snapshot}, ValueMapRequest(**query(**extra)))


def matched(valued, side=3):
    selection = SizingFilter(weeks=2)
    study = read_market_study(valued, selection)
    values = read_product_value_map(valued, selection)
    source = next(m for m in values.members if m.market.sku == "X")
    segment, = study.market_map.markets
    products, observations = [], []
    for i in range(2 * side):
        own = i < side
        sku = str(i)
        product = source.market.model_copy(update={"sku": sku, "model": "model" + sku,
                                                   "brand": "own" if own else "other"})
        # The second value has a valid quote, but not for a question in these fields.
        evidence = dict(source.values)
        proof = evidence["VALUE2"][0]
        evidence["VALUE2"] = (proof.model_copy(update={"solutions": tuple(
            s.model_copy(update={"question_nodes": ("different",)}) for s in proof.solutions)}),)
        products.append(source.model_copy(update={"market": product, "role": "own" if own else "competitor",
                                                  "values": evidence}))
        for week, units, amount in [("26W02", 3, 165 if own else 135), ("26W03", 1, 135 if own else 165)]:
            observations.append(Weekly(sku=sku, channel="电商", week=week, quantity=units, amount=amount,
                                       evidence_id=sku + week, source="test"))
    fields = tuple(f.model_copy(update={"count": len(products)}) for f in segment.fields)
    catalog = study.market_map.model_copy(update={
        "markets": (segment.model_copy(update={"fields": fields, "count": len(products)}),),
        "members": tuple(m.market for m in products),
    })
    study = study.model_copy(update={"market_map": catalog, "observations": tuple(observations),
                                     "channels": ("电商",)})
    return study, values.model_copy(update={"members": tuple(products)})


def analysis(study, values):
    own = frozenset(m.market.sku for m in values.members if m.role == "own")
    return read_battlefield_strength(study, values, own)


def contrast(study, values, strength):
    return contrast_price_cells(study, values, strength, market=None, field=None, channel=None)


def describe(study, values, **extra):
    args = ValueMapRequest(**query(weeks=2, **extra))
    return strength_report(analysis(study, values), args, field=args.field, offset=args.offset, limit=args.limit,
                           study=study, values=values)


def test_opposite_bands_share_gap_and_repeated_roster(valued):
    study, products = matched(valued)
    first = describe(study, products, limit=1)
    other = describe(study, products, offset=1, limit=1, version=first.version)
    whole = describe(study, products)
    r = first.position_review
    assert first.next_offset == 1 and other.next_offset is None
    assert r == other.position_review == whole.position_review and len(r.fields) == 2
    assert first.report == whole.report == other.report
    assert len(r.observations) == 12 and len(r.baselines) == 2 and len(r.positions) == 4
    assert r.baselines[0].own_share_pct == 50 and r.baselines[0].own.revenue == 900
    a, b = r.positions[:2]
    assert (a.own_share_pct, a.gap_pp, a.own_units, a.competitor_units) == (55, 5, 9, 9)
    assert (b.own_share_pct, b.gap_pp, b.own_units, b.competitor_units) == (45, -5, 3, 3)
    assert (a.at_five, b.at_five, a.opposite, b.opposite) == (HIGH, LOW, (1,), (0,))
    assert r.counts == {"at_three": {HIGH: 2, LOW: 2}, "at_five": {HIGH: 2, LOW: 2},
                        "at_ten": {"balanced": 4}, "four_each": {"insufficient": 4}}
    assert {x.positions for x in r.repeated} == {(0, 2), (1, 3)}
    assert all(x.own_skus == ("0", "1", "2") for x in r.repeated)
    assert all(not c.question for f in r.fields for c in f.citations if c.value == "VALUE2")
    assert r.fields[0].values[1].no_linked_scheme == ("0", "1", "2", "3", "4", "5")
    assert "份额偏低但已有响应" in first.follow_ups[0].answer
    assert "同一组3款" in first.follow_ups[1].answer and "4格不再可比" in first.follow_ups[2].answer
    assert any(e.excerpt == "节能" for e in whole.provenance.evidence)


def test_thresholds_and_missing_observations(valued):
    assert classify(range(2), range(30), 50) == "insufficient"
    assert classify(range(3), range(3), Decimal("4.99999999")) == "balanced"
    assert classify(range(3), range(3), Decimal("-4.99999999")) == "balanced"
    assert classify(range(3), (), 100) == "competitor_not_observed"
    assert classify((), range(3), None) == "own_not_observed"
    assert classify((), (), None) == "none_observed"
    assert classify(range(4), range(4), None) == "insufficient"
    assert classify(range(4), range(4), -10, 10, 4) == LOW
    no_rules = report(replace(valued, market_bands=None))
    r = no_rules.position_review
    assert not r.positions and not r.rules and len(r.baselines) == 4 and len(r.fields) == 2
    assert "不能排出价位强弱" in no_rules.report.findings[0].detail
    assert all(b.no_observed_price_skus == ("X",) for b in r.baselines)
    assert r.baselines[0].unpriced.revenue == 140 and r.baselines[1].unpriced.revenue is None
    assert "不能据此认定没有弱点" in no_rules.follow_ups[0].answer
    blank = report(valued, market="厨房", field="M1", channel="电商")
    assert len(blank.position_review.fields) == 1 and blank.total_battlefields == 1
    assert blank.position_review.counts["at_five"] == {"none_observed": 2}
    assert blank.position_review.baselines[0].own_share_pct is None


def test_weekly_price_on_cut_and_no_inference_from_missing_sales(valued):
    study, values = matched(valued)
    rows = [r.model_copy(update={"quantity": Decimal("1.65")}) if r.week == "26W02" and r.sku == "0"
            else r for r in study.observations]
    result = describe(study.model_copy(update={"observations": tuple(rows)}), values)
    low, high = result.position_review.positions[:2]
    assert "0" not in low.own_skus and "0" in high.own_skus
    assert low.at_five == "insufficient" and high.own_amount == 570
    empty = tuple(r.model_copy(update={"amount": Decimal("0")}) for r in rows)
    report = describe(study.model_copy(update={"observations": empty}), values)
    assert report.position_review.baselines[0].own_share_pct is None
    assert report.position_review.counts["at_five"] == {"none_observed": 4}
    assert "不据此判断价位强弱" in report.report.findings[1].detail
    assert "同场同题方案分别覆盖3款、3款" in report.report.findings[1].detail


def test_unpriced_revenue_remains_in_baseline_and_rejects_lost_fields(valued):
    study, values = matched(valued, 4)
    original = analysis(study, values)
    rows = list(study.observations)
    rows[0] = rows[0].model_copy(update={"quantity": None})
    partial = study.model_copy(update={"observations": tuple(rows)})
    result = describe(partial, values).position_review
    baseline = result.baselines[0]
    assert baseline.own_share_pct == 50 and baseline.unpriced.revenue == 165
    assert not baseline.no_observed_price_skus and result.positions[0].own_amount == 495
    assert result.positions[0].four_each == "insufficient" and result.positions[1].four_each == LOW
    with pytest.raises(ValueError, match="价带成员"):
        contrast(partial, values, original)
    with pytest.raises(ValueError, match="机型周成交重复"):
        contrast(study.model_copy(update={"observations": (*rows, rows[0])}), values, original)
    for changes in ({"battlefields": original.battlefields[1:]}, {"version": "other"}, {"price_period": None}):
        with pytest.raises(ValueError):
            contrast(study, values, original.model_copy(update=changes))


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required for the manager adapter")
def test_original_sdk_paging_card_and_evidence(valued):
    async def capture():
        saved = []
        async with client(cli.application(valued, "fixture")) as session:
            tool = next(t for t in (await session.list_tools()).tools if t.name == cli.VALUE_MAP.name)
            for args in (query(), query(market="厨房", field="M1", channel="电商"),
                         query(week="26W03", weeks=2, limit=1)):
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content
                data = result.structuredContent
                if not saved:
                    validate(args, tool.inputSchema)
                    validate(data, tool.outputSchema)
                saved.append([args, data])
            next_args = dict(args, version=data["version"], offset=data["next_offset"])
            second = await session.call_tool(tool.name, next_args)
            assert second.structuredContent["position_review"] == data["position_review"]
            saved.append([next_args, second.structuredContent])
            args, data = saved[0]
            for f in data["follow_ups"]:
                follow = dict(args, version=data["version"],
                              follow_up={"question": f["question"], "analysis_id": data["analysis_id"]})
                response = await session.call_tool(tool.name, follow)
                assert response.structuredContent["reply"] == f
                assert (await session.call_tool(tool.name, dict(follow, channel="电商"))).isError
            for extra in (dict(channel="未知"), dict(brand="甲牌"), dict(band="高"), dict(field="M1"),
                          dict(market="厨房", field="M9"), dict(offset=2, version=data["version"]),
                          dict(offset=1), dict(week="26W55"), dict(version="other")):
                assert (await session.call_tool(tool.name, args | extra)).isError
        saved.append([query(), report(replace(valued, market_bands=None)).model_dump(mode="json")])
        study, values = matched(valued)
        args = query(weeks=2)
        data = describe(study, values)
        saved.append([args, data.model_dump(mode="json")])
        # Even a producer that rebuilds the ID must supply internally consistent results.
        forged = []
        for path, value in [
            (("fields", 0, "citations", 0, "question"), "other"),
            (("positions", 0, "opposite"), []),
            (("positions", 0, "at_three"), "balanced"),
            (("fields", 1, "market"), "other"),
            (("baselines", 1, "own_share_pct"), "55"),
            (("observations", 1, "week"), "26W02"),
            (("rules", "厨房", "cuts", 0), 300),
            (("repeated", 0, "positions"), [0, 3]),
        ]:
            altered = data.model_dump(mode="json")
            target = altered["position_review"]
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            page = {k: altered[k] for k in StrengthPage.model_fields}
            params = ValueMapRequest(**args).model_dump(mode="json", exclude={"ai", "follow_up", "version"})
            altered["analysis_id"] = canonical_hash(["suggestions-v1", "StrengthPage", page, params, altered["report"],
                                                       altered["follow_ups"], altered["provenance"]["evidence"]])
            forged.append(altered)
        return saved, forged

    script = """
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import adapter from './studies/CR-04.mjs';
import {dispatch} from './dispatch.mjs';
import {captureReceipt, followEvidence, resolveFollow} from './follow-binding.mjs';
import {managerCard} from '../feishu-expert/card.mjs';
const [saved,forged]=JSON.parse(readFileSync(0,'utf8'));
for(const [args,d] of saved) assert.equal(adapter.verify(d,{args}),true);
const signal=new AbortController().signal;
for(const [args,d] of [saved[0],saved.at(-2),saved.at(-1)]){
 const prompt=(args.weeks===2?'最近两周，':'')+'我们在哪些冰箱战场更有优势，弱点在哪？';
 const read=(name,q)=>{assert.equal(name,'get_product_value_map');assert.deepEqual(q,args);
   return captureReceipt(name,q,structuredClone(d))};
 for(const pick of ['PICK 1 1 2','PICK 99 98 97']){
  const result=await dispatch(prompt,signal,{read,pick:()=>pick});
  const card=managerCard(result);
  assert.ok(Buffer.byteLength(JSON.stringify(card))<=28000);
  const text=JSON.stringify(card.body.elements.filter(x=>x.tag!=='collapsible_panel'));
  for(const s of ['战场','同题','销额','缺','不能判性能优劣']) assert.ok(text.includes(s),s);
  if(!d.price_period) assert.ok(text.includes('不能排出价位强弱'));
  if(args.weeks===2) for(const s of ['+5.00','-5.00','份额偏低但已有响应','同一组3款']) assert.ok(text.includes(s),s);
  const binding=followEvidence(result);
  assert.equal(binding.order.length,3);
  for(const [i,n] of binding.order.entries()){
   const {question,answer}=d.follow_ups[n-1];
   assert.deepEqual(await resolveFollow(binding,{number:i+1,question},signal,()=>assert.fail()),{question,answer});
  }
 }
}
const [args,d]=saved.at(-1);
for(const bad of forged) assert.throws(()=>adapter.verify(bad,{args}));
for(const change of [
 x=>x.windows.current.reverse(),x=>x.battlefields.pop(),x=>x.battlefields.reverse(),
 x=>x.position_review.channels.pop(),x=>x.position_review.fields[0].own_skus.pop(),
 x=>x.position_review.positions[0].at_five='balanced',x=>x.position_review.positions[0].opposite=[],
 x=>x.position_review.fields[0].citations[0].quote='替换',x=>x.position_review.fields[0].citations[0].question='错题',
 x=>x.position_review.rules['厨房'].cuts[0]=110,x=>x.position_review.baselines[0].own_share_pct='55',
 x=>x.position_review.repeated=[],x=>x.position_review.observations.pop(),x=>x.position_review.positions.pop(),
 x=>x.follow_ups[0].answer='补写',x=>x.provenance.evidence[0].field_path='/coverage',x=>x.gaps=[],
 x=>x.next_offset=1,x=>x.weekly_edition.version='wrong',x=>x.report.findings.reverse(),
]){
 const altered=structuredClone(d);change(altered);assert.throws(()=>adapter.verify(altered,{args}));
}
for(const override of [{field:'M2'},{market:'厨房'},{channel:'电商'},{version:'old'},{week:'26W02'},{weeks:1},
 {limit:1},{offset:1},{category_code:'TV'},{view:'solutions'},{band:'低'},{brand:'甲'}]){
 assert.throws(()=>adapter.verify(d,{args:{...args,...override}}));
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(capture())), text=True)
