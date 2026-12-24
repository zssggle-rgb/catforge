"""In-memory graph, SDK and picker checks. No external model or transmission."""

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
from catforge_gtm.market_size import SizingFilter
from catforge_gtm.new_product import NewProductPlan, read_new_product_plan
from catforge_gtm.new_product_paths import _status, assess_existing_supply
from catforge_gtm.new_product_report import describe_new_product
from catforge_gtm.product_value_report import ValueMapRequest
from test_layout_findings import bundle, change, linked, sized, snap, valued  # noqa: F401
from test_transport import client

ARGS = dict(category_code="REFRIGERATOR", view="new_product", weeks=1, market="厨房", channel="电商")


def read(s, channel="电商", **kw):
    return read_new_product_plan(s, SizingFilter(), market="厨房", channel=channel, **kw)


def add_scene(s):
    a, x = (s.knowledge.profiles[sku] for sku in ("A", "X"))
    for key in ("U1", "S"):
        x.definitions[key] = a.definitions[key]
    for r in a.relations:
        if r.name == "使用场景":
            x.relations.append(r.model_copy(update={"source": x.questions[0].node}))
        elif r.name == "归入通用场景":
            x.relations.append(r)


def test_whole_roster_no_cross_question_context_and_no_double_count(linked):
    p = read(linked)
    assert p.method_version == "1.1" and not p.candidates
    assert p == NewProductPlan.model_validate_json(p.model_dump_json())
    r = p.review
    assert len(r.directions) == r.totals["verify"] == 6
    assert r.combined_skus == ("A", "X") and r.combined.revenue == 800 and r.combined.units == 7
    assert r.roster["A"].band == "高" and r.roster["B"].band == "低"
    assert r.rules.cuts == (100,) and p.price_period == "26W02" and p.week == "26W03"
    assert all(d.fields == {"M1": ("X",), "M2": ("X",)} for d in r.directions)
    assert not r.examples[0].reference.scenes
    assert not r.trials and not read(linked, band="低").review.directions
    assert len(read(linked, need="task:b").review.directions) == 2
    with pytest.raises(ValueError, match="需求分组"):
        read(linked, need="自由文本")
    with pytest.raises(ValueError, match="价带"):
        read(linked, band="假标签")
    add_scene(linked)
    plan = read(linked)
    assert len(plan.candidates) == 3 and len(plan.review.directions) == 6
    assert len({x.position.need for x in plan.candidates}) == 3
    for item in plan.candidates:
        ref, = item.references
        assert ref.sku == "X" and len(ref.question_nodes) == 1 and ref.scenes and ref.audiences
        assert ref.linked_responses == ("节能",) and ref.evidence_ids
        assert item.required == ("耗电",) and item.required_basis == "core_question"
    report = describe_new_product(plan, ValueMapRequest(**ARGS))
    assert "暂缓" in report.follow_ups[2].answer and "26W02" in report.follow_ups[1].answer
    assert len({x.evidence_refs for x in report.follow_ups}) == 3


def test_no_bands_missing_zero_and_wrong_period(linked):
    a = read(linked, channel="另渠道")
    assert not a.review.rules and not a.review.directions and not a.candidates
    assert a.market_observation.growth.revenue_pct is None
    assert not read(replace(linked, market_bands=None)).review.rules
    missing = linked.market_bands.model_copy(update={"cuts": {}, "labels": {}})
    assert not read(replace(linked, market_bands=missing)).review.directions
    with pytest.raises(ValueError, match="周表版本"):
        read(replace(linked, market_bands=linked.market_bands.model_copy(update={"period": "25W52"})))
    for amount in (Decimal(0), None):
        change(linked, "X", amount=amount)
        p = read(linked)
        assert "X" in p.review.unpriced and p.review.roster["X"].revenue == amount
        assert p.review.combined.revenue == 300 and not p.candidates
    change(linked, "X", amount=Decimal(500))
    linked.catalog.retail.pop("B")
    assert all(x.action == "verify" and "B" in x.cell.unresolved for x in read(linked).review.directions)


def test_reverse_with_existing_limitation_and_remove_main_reference(linked):
    # Controlled decision inputs built from the same SDK-format path. These
    # parameter checks and the extra responding machine are synthetic.
    add_scene(linked)
    p = read(linked, need="task:b", band="高")
    r = p.review
    e = r.examples[0].reference
    base = r.directions[0].cell.model_copy(update={"own": (), "status": "observed_gap"})
    peer = e.model_copy(update={"state": "linked"})
    extra = peer.model_copy(update={"response": e.response.model_copy(update={"sku": "test-peer"})})
    cell = base.model_copy(update={"market_reference": ("X", "test-peer")})
    roster = r.roster | {"test-peer": r.roster["X"].model_copy(update={"revenue": Decimal(160)})}

    def assess(*current, item=cell):
        shown = {("X", item.need): [peer], ("test-peer", item.need): [extra], ("A", item.need): current}
        return assess_existing_supply(item, shown, roster)[0]

    trial = assess()
    assert trial.action == "prototype" and trial.removed == "X" and trial.remaining_revenue == 160
    assert assess_existing_supply(cell, {("X", cell.need): [peer], ("test-peer", cell.need): [extra],
                                         ("A", cell.need): []}, roster, missing_link=True)[0].action == "verify"
    assert assess(item=base).action == "verify"
    assert assess(item=cell.model_copy(update={"own_scope": ()})).action == "verify"
    assert assess(item=cell.model_copy(update={"unresolved": ("B",)})).action == "verify"
    own = peer.model_copy(update={"response": e.response.model_copy(update={"sku": "A", "value": "alternative"})})
    assert assess(own).action == "existing"
    assert assess(own.model_copy(update={"state": "limited"})).action == "iteration"
    assert assess(own, own.model_copy(update={"state": "limited"})).action == "verify"
    assert assess(own.model_copy(update={"state": "claim"})).action == "verify"
    assert assess(own.model_copy(update={"scenes": ("另一情境",)})).action == "verify"


def test_only_scoped_evidence_can_distinguish_a_limit_from_an_unknown(linked):
    first = read(linked).review.examples[0].reference.response
    checked = first.model_copy(update={"evidence_scope": "linked_parameters", "prerequisites": ("同工况",)})
    assert _status(first) == "claim"
    for source, outcome in [("本规格可核", "linked"), ("同条件实测未达标", "limited"),
                            ("不支持", "unknown"), ("是否达标待核", "unknown"), ("厂家声明", "claim")]:
        assert _status(checked.model_copy(update={"support": source})) == outcome
    assert _status(checked.model_copy(update={"quote": " - "})) == "unknown"
    assert _status(checked.model_copy(update={"support": "本规格可核", "prerequisites": ()})) == "claim"


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required for the in-memory delivery adapter")
def test_new_product_sdk_dispatch_and_replay(linked):
    add_scene(linked)
    for sku, rows in linked.catalog.retail.items():
        linked.catalog.retail[sku] = tuple(r.model_copy(update={"channel": "专业电商"}) if r.channel == "电商" else r
                                           for r in rows)
    bands = linked.market_bands.model_copy(update={"channels": ("专业电商",)})

    async def collect():
        cases = []
        for basis, filters in [(bands, {}), (bands, dict(week="26W03", band="高", need="task:b")), (None, {})]:
            async with client(cli.application(replace(linked, market_bands=basis), "fixture")) as session:
                tool = next(t for t in (await session.list_tools()).tools if t.name == cli.VALUE_MAP.name)
                args = ARGS | dict(channel="专业电商") | filters
                validate(args, tool.inputSchema)
                result = await session.call_tool(tool.name, args)
                assert not result.isError, result.content
                data = result.structuredContent
                validate(data, tool.outputSchema)
                cases.append((args, data))
                for q in data["follow_ups"]:
                    follow = dict(analysis_id=data["analysis_id"], question=q["question"])
                    params = args | dict(version=data["version"], follow_up=follow)
                    assert (await session.call_tool(tool.name, params)).structuredContent["reply"] == q
                    assert (await session.call_tool(tool.name, params | {"channel": "另渠道"})).isError
        return cases

    script = """
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {dispatch} from "./dispatch.mjs";
import {captureReceipt,followEvidence,resolveFollow} from "./follow-binding.mjs";
import {managerCard} from "../feishu-expert/card.mjs";
const cases = JSON.parse(readFileSync(0,"utf8"));
const signal = new AbortController().signal;
for (const [args,data] of cases) {
  const prompt = "专业电商，基础市场「厨房」，" + (args.band ? "26W03，价带「高」，需求键task:b，" : "") +
    "下款冰箱应该优先定义什么产品？";
  const call = (result,pick) => dispatch(prompt,signal,{read:(name,query)=>{
    assert.equal(name,"get_product_value_map");
    assert.deepEqual(query,args);
    return captureReceipt(name,query,structuredClone(result));
  },pick});
  const output = await call(data,(skill,request)=>{
    assert.equal(skill,"catforge-product-definition");
    assert.equal(request.study,"PI-01");
    return "PICK 0 1 2";
  });
  const follow = followEvidence(output);
  assert.deepEqual(follow.order,[2,1,3]);
  for (const [i,n] of follow.order.entries()){
    const {question,answer}=data.follow_ups[n-1];
    assert.deepEqual(await resolveFollow(follow,{number:i+1,question},signal,()=>assert.fail()),{question,answer});
  }
  const card = JSON.stringify(managerCard(output));
  assert.ok(Buffer.byteLength(card) < 28000);
  assert.ok(card.includes(data.new_product_plan.review.rules ? "现款" : "缺少"));
  if (!data.new_product_plan.candidates.length) continue;
  for (const change of [
    p=>p.source_methods["CI-03"]="old", p=>p.week="26W02", p=>p.channel="另渠道",
    p=>p.selected_band="低", p=>p.selected_need="其他任务", p=>p.market="别的市场",
    p=>p.review.directions.pop(), p=>p.review.roster.X.role="own", p=>p.review.combined.revenue="0",
    p=>p.candidates[0].references[0].sku="A", p=>p.review.examples[0].reference.response.quote="无关",
    (_,d)=>d.report.findings[0].detail="可以立项", (_,d)=>d.follow_ups[1].answer="可直接上市",
    (_,d)=>d.provenance.evidence[1].field_path="/new_product_plan/version"
  ]){
    const copy=structuredClone(data);
    change(copy.new_product_plan,copy);
    let picked=false;
    await assert.rejects(call(copy,()=>{picked=true;}));
    assert.ok(!picked);
  }
}
"""
    subprocess.run(["node", "--input-type=module", "-e", script], check=True,
                   cwd=Path(__file__).resolve().parents[3] / "tools/openclaw/manager-answer",
                   input=json.dumps(asyncio.run(collect())), text=True)
