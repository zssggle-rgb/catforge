import test from "node:test";
import assert from "node:assert/strict";
import { actionOptions, pairScope } from "./action-options.mjs";
import { businessQuestion, prepareReview, useEvidence } from "./operating-brief.mjs";
import { reviewDecision } from "./decision-review.mjs";
import { stressTest } from "./counterevidence.mjs";

function example() {
  const cells = (first,last,price=10) => Array.from({length:8},(_,i)=>{
    const units=i<4 ? first : last;
    return {units,revenue:units*(i<4 ? 10 : price)};
  });
  const series = {a:cells(20,10,14),b:cells(10,30)};
  const panel={channel:"门店",comparable:4,series,included:["a","b"],totals:cells(100,100)};
  const facts={F1:{kind:"market",sku:"a",channel:"门店",text:"本款"},
    F2:{kind:"sibling",sku:"b",channel:"门店",text:"同组"}};
  const products=[{sku:"a",model:"甲",role:"subject"},{sku:"b",model:"乙",role:"sibling"}];
  const inputs={panels:[panel],products,weeks:[1,2,3,4,5,6,7,8]};
  const claim = (sku,value,k,label) => ({sku,kind:"claim",value,label,evidence_id:"hidden",
    links:[{axes:[k],point:k,label,parameters:["mode"]}]});
  const param=(sku,value)=>({sku,value,kind:"parameter",field:"mode",label:"连接方式"});
  const ctx={scope:{sku:"a",goal:"销量",edition:"v"},model:"甲",products:{a:"甲",b:"乙"},facts,
    sources:{V1:claim("a","快速启动","start","响应"),V2:claim("b","瞬时启动","start","响应"),
      V3:claim("a","离线连接","offline","连接"),V4:param("a","本地"),V5:param("b","本地")},
    axes:{start:"启动",offline:"离线"},stress:stressTest(inputs,"销量"),
    options:actionOptions(inputs,facts,"销量")};
  ctx.brief=prepareReview(ctx,inputs);
  return {ctx,inputs};
}

test("joint improvement, relative loss and price separation can coexist",()=>{
  const {ctx,inputs}=example();
  const o=ctx.options["terms-F2"], brief=ctx.brief.comparisons.F2;
  assert.deepEqual(brief.joint,[10,10]);
  assert.deepEqual(brief.without,[-7.94,-7.94]);
  assert.match(brief.question,/升级/);
  assert.match(businessQuestion({...o,premium:false},brief),/仍偏弱/);
  assert.match(businessQuestion({...o,trend:"方向不稳"},brief),/组合份额上升/);
  assert.match(businessQuestion({...o,trend:"方向不稳"},{joint:null}),/共同压力/);
  assert.match(businessQuestion({...o,action:"rival",premium:false},brief),/外部/);
  assert.equal(ctx.brief.values.P1.fieldChecks[0].field,"S1");
  ctx.sources.V5.value="云端";
  assert.equal(prepareReview(ctx,inputs).values.P1.fieldChecks[0].field,"D1");
  inputs.panels[0].included.pop();
  assert.deepEqual(pairScope(inputs,ctx.scope,o),{joint:null,without:null});
});

test("same material before all three calls, no copied recommendation for challenger",async()=>{
  const {ctx}=example();
  const signal=new AbortController().signal;
  const proposal={pick:"terms-F2",priority:"recover",counter:"F1",issue:"保护产品组合",
    premise:"核实升级利益",reason:"同类能力需要比较使用体验",basis:["C1","S1","A1"]};
  const challenge={outcome:"limit",ref:"F2",test:"S1",reason:"登记相同限制推断"};
  const decision={...proposal,outcome:"limit",ref:"F2",response:"保留体验待核",instead:"observe-F1",
    whyFirst:"先看同门分工",ifYes:"成立就研究选购任务",ifNo:"否则重看对外压力"};
  const run=(final={},counter={})=>reviewDecision(ctx,async p=>{
    assert.deepEqual(p.values,ctx.brief.values);
    assert.equal(p.comparisons.F2.widerPremium,true);
    assert(!JSON.stringify(p.values).includes("hidden"));
    if (p.phase==="challenge") {
      assert(!p.choices && !p.diagnosis && !p.claim.pick && !p.claim.reason);
      return JSON.stringify({...challenge,...counter});
    }
    return JSON.stringify(p.phase==="diagnose"?proposal:{...decision,...final});
  },signal);
  const got=await run();
  assert.deepEqual(got.final.quotes,["V1","V2"]);
  assert.equal(got.objectionSource.id,"S1");
  assert.match(got.reasoning.text,/登记相同/);
  const changed=await run({outcome:"change",pick:"observe-F1",counter:"F2",basis:[],instead:"terms-F2"});
  assert.equal(changed.testedComparison.peer,"b");
  assert.equal(changed.valueComparison,null);
  assert.equal(changed.reasoning,null);
  assert.equal(changed.objectionSource.ref,"F2");
  const negated=await run({response:"不能证明本款具有独有优势"});
  assert.equal(negated.final.pick,proposal.pick);
  const observe={...proposal,basis:[],pick:"observe-F1",counter:"F2"};
  const fromObservation=await reviewDecision(ctx,async p=>JSON.stringify({
    diagnose:observe,challenge,decide:{...decision,...observe,instead:"terms-F2"}
  }[p.phase]),signal);
  assert.equal(fromObservation.testedComparison.peer,"b");
  assert.equal(fromObservation.objectionSource.ref,"F2");
  for(const patch of [{basis:[]},{basis:["C1","D1"]},{quotes:["V2","V1"]},
    {reason:"对照品不支持该功能"},{ifYes:"若剔除末周依然走弱则研究"}])
    await assert.rejects(run(patch),{stage:"decide"});
  await assert.rejects(run({},{test:"D1"}),{stage:"challenge"});
  assert.throws(()=>useEvidence(null,["C1"]));
  assert.throws(()=>useEvidence(ctx.brief.records.F2,["C1","C1"]));
  assert.deepEqual(useEvidence(null,[]),{basis:[],quotes:[]});
});
