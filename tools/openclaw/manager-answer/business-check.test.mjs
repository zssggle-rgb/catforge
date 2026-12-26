import assert from "node:assert/strict";
import test from "node:test";
import {audit} from "../acceptance/business-check.mjs";
import {contrasts,observations} from "../acceptance/business-panel.mjs";
import {replay} from "../acceptance/business-replay.mjs";
import {judge} from "../acceptance/business-judge.mjs";

function example() {
  const subject={sku:"a",role:"own",model:"one",version:"v",edition:"e",category_code:"test"};
  const cells=(units,price)=>units.map(n=>({units:n,revenue:n*price}));
  const panel={channel:"web",evidence_sha256:"ledger",comparable:3,included:["a","b"],
    totals:cells([10,10,10,10,10,10,20,20],6),
    series:{a:cells([4,4,4,4,4,4,3,3],7), b:cells([3,3,3,3,3,3,5,4],5)}};
  const inputs={market:"x",weeks:[1,2,3,4,5,6,7,8],edition:"e",panels:[panel],
    products:[{sku:"a",role:"subject",model:"one"},{sku:"b",role:"peer",model:"two"}]};
  const extra={sku:"a",channel:"web",edition:"e",totals:[40,20,40,20],rank:[
    {sku:"a",model:"one",nums:[16,8,6,3]},{sku:"b",model:"two",nums:[12,6,9,4]},
    {sku:"c",model:"three",nums:[12,6,25,13]}]};
  const receipt={scope:{project_id:"test",category_code:"test"},analysis_id:"src",version:"v",
    own:{identity:{sku:"a"}},decision_inputs:inputs};
  const answer={source:"src",version:"v",headline:"盯住 two",sections:[{label:"判断依据",body:"近期销量上升"}],
    action:"确认对手的替代性",decision:{goal:"monitor",refs:["F1"],status:"reviewed"}};
  const record={id:123,prompt:"哪家变化值得注意",plan:{subjects:[subject],goal:"monitor",channel:"web"},
    evidence:[{sku:"a",peer:"b",edition:"e",version:"v",channel:"web",id:"F1",refs:["ledger"],
      text:"对手均价5元",measures:{"元":[5]}}],answer};
  return {record,receipt,extra,panel,inputs,answer};
}
const accepted=JSON.stringify({assessment:"合理",findings:[]});
const finding={field:"answer",code:"alternative",impact:"qualify",why:"有增长较快的组内成员待查",refs:["M1"]};
const review=patch=>JSON.stringify({assessment:"有遗漏",findings:[{...finding,...patch}]});

test("independent aggregation exposes untracked movement without promoting it to a substitute",()=>{
  const {inputs,panel,extra}=example();
  const data=contrasts(inputs,panel,"a",null,extra);
  assert.deepEqual(data.ownShare,[40,15,15,15]);
  assert.deepEqual(data.peers[0].ownMinusPeer,[2,2,2,2]);
  assert.deepEqual(data.peers[0].ownShareExcludingPeer,[57.14,19.35,20,18.75]);
  assert.equal(data.leaders[0].shown,false);
  assert.equal(data.leaders[0].gain,19);
  assert.equal(data.leaders[0].sharePoints,32.5);
  assert.equal(contrasts(inputs,panel,"a","b",extra).leaders,undefined);
  for(const field of ["edition","sku","channel"])
    assert.equal(contrasts(inputs,panel,"a",null,{...extra,[field]:"other"}).leaders,undefined);
});

test("zero volume, missing weeks and non-members do not create prices or shares",()=>{
  const {inputs,panel}=example();
  panel.series.a[4]=null;
  panel.series.a[7]={units:0,revenue:0};
  panel.included=["b"];
  const result=contrasts(inputs,panel,"a","b");
  assert.equal(result.ownShare,null);
  assert.equal(result.ownQty[0],null);
  assert.equal(result.ownQty[3],0);
  assert.equal(result.peers[0].ownMinusPeer[3],null);
  assert.deepEqual(result.peers[0].recentPriceChanges,[null,0,null]);
  assert.equal(result.peers[0].ownShareExcludingPeer,undefined);
});

test("a verdict needs independently verifiable scope, goal, cited peer and quantities",async()=>{
  for(const [expected,change] of [
    ["goal",e=>e.answer.decision.goal="other"],["reference",e=>e.answer.decision.refs=["F8"]],
    ["quantity",e=>e.answer.headline="对手均价55元"],
    ["input",e=>e.panel.evidence_sha256="another"],["input",e=>e.record.evidence[0].edition="foreign"],
    ["input",e=>e.record.plan.channel="other"],["input",e=>e.answer.version="old"],
    ["input",e=>e.receipt.scope.category_code="other"],["input",e=>e.receipt.analysis_id="foreign"],
    ["roster",e=>e.extra.totals[1]++],["roster",e=>e.extra.rank[0].sku="b"],
    ["peer",e=>{
      e.record.plan.subjects.push({...e.record.plan.subjects[0],role:"competitor",sku:"b",model:"two"});
      e.record.evidence[0].peer=null;
    }],
  ]){
    const e=example(); change(e);
    let calls=0;
    const r=await audit(e.record,e.receipt,e.extra,()=>{calls++;return accepted;});
    assert.equal(r.issue,expected);
    assert.equal(calls,0);
  }
});

test("semantic review sees neither key, expectations, rejected draft nor suppressed claim",async()=>{
  const {record,receipt,answer,extra}=example();
  record.raw=record.expected=record.id="hidden";
  answer.decision.status="limited";
  answer.decision.omitted=["next"];
  answer.action="hidden";
  let captured;
  const result=await audit(record,receipt,extra,req=>{captured=req;return accepted;});
  assert.ok(!JSON.stringify(captured).includes("hidden"));
  assert.equal(result.status,"limited");
  answer.decision.refs=[];
  assert.equal((await audit(record,receipt,extra,()=>accepted)).issue,"withheld");
});

test("replay binds answer, facts and instructions while allowing paraphrase and local concerns",async()=>{
  const {record,receipt,extra,answer}=example();
  const run=reply=>audit(record,receipt,extra,()=>reply);
  const original=await run(accepted);
  assert.equal(original.status,"usable");
  assert.equal((await run(review({}))).status,"qualify");
  const decision=await run(review({impact:"change"}));
  assert.equal(decision.status,"revise");
  assert.equal(decision.digest,original.digest);
  answer.headline="关注 two";
  const next=await run(accepted);
  assert.notEqual(next.digest,original.digest);
  assert.equal(next.status,"usable");
});

test("incomplete or ungrounded reviewer output never passes",async()=>{
  const {record,receipt,extra}=example();
  for(const raw of ["{}",review({refs:["M9"]}),review({refs:[]}),review({impact:"approve"}),
    review({code:"style"}),review({field:"caution"}),review({refs:["__proto__"]})]){
    assert.equal((await audit(record,receipt,extra,()=>raw)).status,"pending");
  }
  const timeout=await audit(record,receipt,extra,()=>{throw Error("private");});
  assert.equal(timeout.status,"pending");
  assert.ok(!JSON.stringify(timeout).includes("private"));
});

test("blind replay binds reviews by content and preserves duplicate observations in order",async()=>{
  const {record,receipt,extra}=example();
  const data={records:[record,{...record,id:5}],graph:{responses:{receipt}},rosters:[extra]};
  const requests=await replay(data);
  assert.equal(requests.length,1);
  const reply={digest:requests[0].digest,body:accepted};
  const scores=await replay(data,[reply]);
  assert.deepEqual(scores.map(r=>r.status),["usable","usable"]);
  assert.equal(scores[0].observations[0].kind,"outside-shortlist");
  assert.equal((await replay(data,[]))[0].status,"pending");
  await assert.rejects(replay(data,[reply,reply]));
  await assert.rejects(replay(data,[{...reply,digest:"stale"}]));
});

test("stateless adapter rejects rewritten questions and incomplete turns",async()=>{
  const {record,receipt}=example();
  const [req]=await replay({records:[record],graph:{responses:{receipt}}});
  const fake=stopReason=>(model,context)=>{
    assert.deepEqual(context.tools,[]);
    assert.equal(context.messages.length,1);
    return {result:async()=>({stopReason,content:[{type:"text",text:accepted}]})};
  };
  const run=(r,stop="stop")=>judge(r,{id:"stub"},"unused",fake(stop));
  assert.equal((await run(req)).body,accepted);
  await assert.rejects(run({...req,input:{}}));
  await assert.rejects(run({...req,instructions:"different"}));
  await assert.rejects(run(req,"length"));
});

test("sensitivity notes do not assign causality and require comparable observations",()=>{
  const peer={model:"two",recentPriceChanges:[5,2,3],ownShareExcludingPeer:[10,8,6,5]};
  const panel={channel:"local",ownQty:[6,5,3,2],ownShare:[30,20,17,21],peers:[peer]};
  assert.deepEqual(observations(panel).map(r=>r.kind),
    ["one-unit-sensitive","own-led-gap","widening-gap-with-loss","last-share-sensitive"]);
  assert.deepEqual(observations({...panel,ownQty:[null,5],ownShare:null}).map(r=>r.kind),["own-led-gap"]);
});
