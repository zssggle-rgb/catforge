import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import test from "node:test";
import {discoverFacts} from "./important-facts.mjs";
import {checkFacts} from "../acceptance/fact-check.mjs";
import {replayFacts} from "../acceptance/fact-replay.mjs";
import {probeFacts} from "../acceptance/fact-probes.mjs";

function example(goal="monitor") {
  const identity={version:"v",edition:"e",category_code:"generic"};
  const plan={goal,subjects:[{...identity,sku:"a",role:"own"}],needs:["share"]};
  const scope={project_id:"test",source_id:"default",instance:"scope",category_code:"generic"};
  const weeks=[1,2,3,4,5,6,7,8];
  const series=(qty,prices)=>qty.map((units,i)=>({units,revenue:units*(prices[i]??4)}));
  const a=series([8,8,8,8,9,1,3,6],[0,0,0,0,2,22,8,7]);
  const b=series([4,4,4,4,1,9,5,4],[0,0,0,0,1,21,5,5]);
  const c=series([2,2,2,2,1,2,10,18],[]);
  const totals=a.map((r,i)=>({units:r.units+b[i].units+c[i].units,revenue:r.revenue+b[i].revenue+c[i].revenue}));
  const cohort=createHash("sha256").update(JSON.stringify(["a","b","c"])).digest("hex");
  const member=(series,brand)=>({model:brand,brand,series,leads:{q:{topic:"common",benefits:[]}}});
  const books=[{...scope,...identity,weeks,graph_weeks:weeks.slice(0,7),channel:"web",sku:"a",cohort,
    evidence_sha256:"all",members:{a:member(a,"A"),b:member(b,"B"),c:member(c,"C")}}];
  const p={channel:"web",cohort,evidence_sha256:"e",series:{a,b},comparable:3,included:["a","b"],totals};
  const evidence={topic:"shared",basis:"P",left:"a1",right:"b1",left_ids:["1"],right_ids:["2"]};
  const products=[{sku:"b",role:"peer",model:"B",sources:[]},{sku:"a",role:"subject",model:"A",sources:[]}];
  const inputs={edition:"e",weeks,products,panels:[p],comparisons:{b:[evidence]}};
  const receipt={scope,own:{identity:{sku:"a"}},analysis_id:"s",version:"v",decision_inputs:inputs};
  return {plan,receipt,books,inputs,p,peer:{...identity,sku:"b",role:"competitor"}};
}

test("single-unit sensitivity does not erase relative loss or hide a composition reversal",()=>{
  const {plan,receipt,books,peer}=example("trial");
  plan.subjects.push(peer);
  const result=discoverFacts(plan,receipt,books);
  assert.deepEqual(checkFacts(plan,receipt,books,result).issues,[]);
  const [r]=result.channels;
  assert.equal(r.competition,null);
  assert.equal(r.oneUnit,true);
  assert.ok(r.tiedShare<r.trend.early);
  assert.deepEqual(r.pairs[0].reversals[0].weekly,[1,1]);
  assert.equal(r.pairs[0].reversals[0].pooled,-15);
  assert.equal(result.comparisons[0].quotes[0].basis,"P");
  assert.deepEqual(r.pairs[0].cheaperButLosing,[]);
});

test("same denominator, shared evidence and scope survive input permutations",()=>{
  const {plan,receipt,books,inputs}=example();
  const before=structuredClone(receipt);
  const probes=probeFacts(plan,receipt,books);
  assert.ok(probes.some(r=>r.kind==="equal-week-weights"));
  assert.deepEqual(probes.filter(r=>!r.pass),[]);
  assert.deepEqual(receipt,before);
  const r=discoverFacts(plan,receipt,books);
  const found=r.channels[0].competition.leaders.find(x=>x.sku==="c");
  assert.equal(found.role,"watch");
  assert.equal(found.shared[0].topic,"common");
  inputs.products.reverse();
  books[0].members=Object.fromEntries(Object.entries(books[0].members).reverse());
  assert.deepEqual(discoverFacts(plan,receipt,books),r);
  assert.equal(checkFacts(plan,receipt,books,r).status,"verified");
  books[0].members.c.brand="A";
  const s=discoverFacts(plan,receipt,books);
  assert.equal(s.channels[0].competition.leaders.find(x=>x.sku==="c").role,"sibling");
  assert.equal(checkFacts(plan,receipt,books,s).status,"verified");
});

test("a stale or incomplete roster cannot expand a valid pair",()=>{
  const {plan,receipt,books}=example();
  for (const patch of [{instance:"diff"},{edition:"diff"},{weeks:[]},{members:{}},{cohort:"old"}]) {
    const [r]=discoverFacts(plan,receipt,[{...books[0],...patch}]).channels;
    assert.equal(r.competition,null);
    assert.equal(r.roster,"unreconciled");
    assert.equal(r.pairs.length,1);
  }
  const extra=structuredClone(books);
  extra[0].members.c.series[1].revenue+=1;
  assert.equal(discoverFacts(plan,receipt,extra).channels[0].roster,"unreconciled");
  assert.equal(discoverFacts(plan,receipt,books.concat(books)).channels[0].roster,"unreconciled");
  assert.equal(discoverFacts(plan,receipt).channels[0].roster,"unavailable");
});

test("unknown price or missing comparison basis stays local",()=>{
  const {plan,receipt,p,inputs}=example("premium");
  p.series.b[4]=null;
  p.series.a[6]={units:0,revenue:0};
  inputs.comparisons.b[0].right_ids=[];
  const result=discoverFacts(plan,receipt);
  const [r]=result.channels;
  assert.equal(r.pairs[0].reversals.length,0);
  assert.equal(r.pairs[0].recent.driver,null);
  assert.equal(r.pairs[0].weekly[2].gap,null);
  assert.equal(result.comparisons[0].quotes.length,0);
  assert.equal(r.trend.early,43.48);
  assert.deepEqual(checkFacts(plan,receipt,[],result).issues,[]);
  p.series.a[7]=null;
  p.included=[];
  assert.equal(discoverFacts(plan,receipt).channels[0].trend,null);
});

test("value only, facts only, unresolved channels and foreign targets",()=>{
  const {plan,receipt,books}=example("compare");
  plan.needs=["value"];
  const results=replayFacts([plan],{responses:{receipt}},books);
  assert.equal(results[0].status,"verified");
  assert.deepEqual(results[0].facts.channels,[]);
  plan.goal="facts";
  plan.needs=["volume"];
  const trade=discoverFacts(plan,receipt,books);
  assert.deepEqual([trade.channels[0].focus,trade.profiles],[[],[]]);
  assert.deepEqual(checkFacts(plan,receipt,books,trade).issues,[]);
  plan.channel="elsewhere";
  const absent=discoverFacts(plan,receipt,books);
  assert.deepEqual(absent.missingChannels,["elsewhere"]);
  assert.equal(checkFacts(plan,receipt,books,absent).status,"review");
  plan.subjects[0].edition="another";
  assert.throws(()=>discoverFacts(plan,receipt,books));
  assert.throws(()=>replayFacts([],{responses:{}},[]));
  assert.equal(replayFacts([plan],{responses:{receipt}},books)[0].status,"review");
});

test("independent recomputation rejects altered facts and missing counterevidence",()=>{
  const {plan,receipt,books}=example();
  for (const change of [
    (r,x)=>{r.scope.version="other";},(r,x)=>{x.oneUnit=false;},(r,x)=>{x.pairs[0].reversals=[];},
    (r,x)=>{x.pairs[0].recent.driver="own";},(r,x)=>{x.competition.leaders=[];},
    (r,x)=>{x.competition.leaders[0].shared=[];},(r,x)=>{x.weeklyUnits[1]++;},
    (r,x)=>{x.focus=[];},r=>{r.comparisons[0].quotes[0].basis="D";},
    r=>{r.profiles=[];},r=>{r.channels=[];}
  ]) {
    const r=structuredClone(discoverFacts(plan,receipt,books));
    change(r,r.channels[0]);
    assert.equal(checkFacts(plan,receipt,books,r).status,"review",String(change));
  }
});
