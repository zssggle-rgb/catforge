import test from "node:test";
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {discoverFacts} from "./important-facts.mjs";
import {prepareChoice} from "./choice-input.mjs";
import {checkChoice} from "../acceptance/choice-check.mjs";
import {replayChoices} from "../acceptance/choice-replay.mjs";
import {probeChoice} from "../acceptance/choice-probes.mjs";
import {fourWeekContext} from "./market-contrasts.mjs";

const copy=x=>JSON.parse(JSON.stringify(x));
const find=(c,kind)=>c.evidence.find(r=>r.kind===kind);
const by=(c,id)=>c.options.find(o=>o.id===id);
function example(goal="follow",named=true) {
  const identity={version:"v",edition:"e",category_code:"arbitrary"};
  const own={...identity,sku:"own",role:"own"},other={...identity,sku:"peer",role:"competitor"};
  const scope={project_id:"qa",category_code:"arbitrary",instance:"env",source_id:"example"};
  const plan={goal,subjects:named?[own,other]:[own],channel:"store",anchors:["first","second"],needs:["gap"]};
  const request={prompt:"first and second",plan};
  const series=(n,price)=>[2,2,2,2,...n].map((units,i)=>({units,revenue:units*(price?.[i-4]??10)}));
  const rows={own:series([8,6,5,8],[6,8,14,14]),peer:series([9,11,41,12],[10,10,9,11]),
    new:series([2,3,7,17])};
  const weeks=[1,2,3,4,5,6,7,8],ids=Object.keys(rows);
  const cohort=createHash("sha256").update(JSON.stringify(ids.slice().sort())).digest("hex");
  const total=(k,i)=>ids.reduce((s,id)=>s+rows[id][i][k],0);
  const panel={series:{own:rows.own,peer:rows.peer},channel:"store",cohort,evidence_sha256:"panel",
    totals:weeks.map((_,i)=>({units:total("units",i),revenue:total("revenue",i)})),
    included:["own","peer"],comparable:3};
  const members=Object.fromEntries(ids.map(id=>[id,{series:rows[id],model:id,brand:id,
    leads:{x:{topic:"benefit",benefits:[{benefit:id,evidence:[id]}]}}}]));
  const books=[{...scope,...identity,channel:"store",cohort,sku:"own",members,weeks,
    graph_weeks:weeks.slice(0,7),evidence_sha256:"all"}];
  const products=[{sku:"own",model:"L",role:"subject",sources:[
    {kind:"claim",label:"x",value:"condition",evidence_id:"L",boundary:"component"}]},
    {sku:"peer",model:"R",role:"peer",sources:[]}];
  const quote={topic:"same use",basis:"P",left:"L",right:"R",left_ids:["L"],right_ids:["R"]};
  const inputs={weeks,edition:"e",products,panels:[panel],comparisons:{peer:[quote]}};
  const receipt={scope,analysis_id:"source",version:"v",own:{identity:own},decision_inputs:inputs};
  const graph={responses:{receipt}};
  request.receipt=receipt;
  const get=()=>copy(discoverFacts(plan,receipt,books));
  const run=(facts=get(),records=[request],all=books)=>replayChoices(records,
    [{facts,status:"verified",issues:[]}],graph,all,true);
  return {request,plan,panel,inputs,books,graph,get,run};
}

test("level counterexample cannot suppress the opposite weekly movements or select a price",()=>{
  const {get,request,run}=example();
  const facts=get(),packet=prepareChoice(request,facts);
  assert.equal(find(packet,"inverse").value.length,3);
  assert.ok(by(packet,"hold").limits.includes(find(packet,"inverse").ref));
  assert.ok(by(packet,"match").limits.includes(find(packet,"cheaper-loss").ref));
  assert.ok(by(packet,"match").limits.includes(find(packet,"peer-rebound").ref));
  assert.ok(by(packet,"terms").support.includes(find(packet,"own-rise").ref));
  assert.equal(packet.decision,undefined);
  assert.deepEqual(run()[0].issues,[]);
  const f=copy(packet);
  f.options.reverse();
  assert.deepEqual(checkChoice(request,facts,f).issues,[]);
  f.problem.scope.source="elsewhere";
  assert.ok(checkChoice(request,facts,f).issues.includes("question"));
});

test("partial comparison and a lead cannot authorise an attributed premium",()=>{
  const {request,inputs,get}=example("premium");
  for (const basis of ["D","P","R",null]) {
    inputs.comparisons.peer[0].basis=basis;
    const facts=get(),c=prepareChoice(request,facts);
    assert.deepEqual(by(c,"attribute").support,[]);
    const kind=({D:"bilateral",P:"partial",R:"lead"})[basis]??"unmatched";
    assert.ok(find(c,kind));
    assert.ok(find(c,"product"));
    assert.ok(probeChoice(request,facts,c).every(p=>p.pass));
    assert.deepEqual(checkChoice(request,facts,c).issues,[]);
  }
});

test("trial prerequisites survive low counts and missing weeks only affect linked evidence",()=>{
  const {request,get,panel}=example("trial");
  const c=prepareChoice(request,get());
  assert.ok(by(c,"test").limits.includes(find(c,"one-unit").ref));
  // 13 + 53 + 24 sales in the last interval, plus one in both counts.
  assert.equal(find(c,"one-unit").value.tiedShare,Number((100*14/91).toFixed(2)));
  assert.ok(by(c,"test").support.includes(find(c,"wider-loss").ref));
  panel.series.peer[6]=null;
  const partial=get(),p=prepareChoice(request,partial);
  assert.equal(find(p,"inverse").value.length,1);
  assert.equal(find(p,"wider-loss"),undefined);
  assert.deepEqual(find(p,"product"),{...find(c,"product"),ref:find(p,"product").ref});
  assert.deepEqual(checkChoice(request,partial,p).issues,[]);
});

test("new movement is not established substitution, absent roster does not remove tracked pairs",()=>{
  const {request,get,run,plan,graph}=example("monitor",false);
  const facts=get(),c=prepareChoice(request,facts);
  assert.equal(find(c,"base").peer,"peer");
  assert.equal(find(c,"outside").peer,"new");
  assert.ok(c.evidence.some(e=>e.kind==="movement" && e.peer==="new"));
  assert.equal(find(c,"outside").value.graphWeeks.at(-1),7);
  assert.ok(probeChoice(request,facts,c).every(p=>p.pass));
  assert.deepEqual(run()[0].issues,[]);
  const limited=discoverFacts(plan,graph.responses.receipt);
  const p=prepareChoice(request,limited);
  assert.ok(find(p,"pair"));
  assert.ok(find(p,"roster-gap"));
  assert.equal(find(p,"outside"),undefined);
  assert.equal(run(limited,[request],[])[0].status,"verified");
});

test("same scope with different goals cannot share decisions or import answer fields",()=>{
  for (const goal of ["adjust","compare","facts","explain","overview","copy","advantage","message"]) {
    const {request,get,run}=example(goal);
    const facts=get(),candidate=prepareChoice({...request,answer:"leak"},facts);
    assert.equal(candidate.options.length===0,["facts","compare","copy","advantage"].includes(goal));
    assert.ok(!JSON.stringify(candidate).includes("leak"));
    assert.deepEqual(run()[0].issues,[]);
    request.plan.goal="trial";
    assert.throws(()=>prepareChoice(request,facts));
    assert.ok(checkChoice(request,facts,candidate).issues.includes("question"));
  }
});

test("ambiguous discovery, forged references, unsigned drafts and foreign questions fail locally",()=>{
  const {request,graph,get,books,run}=example();
  const facts=get(),v={facts,status:"verified",issues:[]},alt=copy(v);
  alt.facts.channels[0].units[0]++;
  assert.equal(run(alt.facts)[0].issues[0],"source");
  assert.equal(replayChoices([request],[v,alt],graph,books)[0].status,"review");
  assert.throws(()=>replayChoices([],[],graph));
  const invalid=copy(request);
  invalid.prompt="unrelated";
  assert.deepEqual(run(facts,[invalid,null,request]).map(r=>r.status),["review","review","verified"]);
  const draft=prepareChoice(request,facts);
  draft.options[0].limits.push("ghost");
  assert.ok(checkChoice(request,facts,draft).issues.includes("links"));
  assert.equal(checkChoice(request,facts,null).status,"review");
  assert.equal(replayChoices([request],[v],{responses:{}})[0].status,"review");
  assert.throws(()=>prepareChoice(example("follow",false).request,facts));
});

test("signed zero in a cent-rounded difference survives JSON, real changes remain detectable",()=>{
  const {panel,get,run}=example();
  panel.series.peer[6].revenue=410;
  panel.series.peer[7].revenue=119.99;
  const facts=get(),last=facts.channels[0].pairs[0].last;
  assert.equal(last.other,0);
  assert.equal(run(facts)[0].status,"verified");
  for (const value of [null,"0",-0.01,0.01]) {
    last.other=value;
    assert.ok(run(facts)[0].source.issues.includes("price-source"));
  }
});

test("pooled history uses the authorised denominator and cannot borrow the last week",()=>{
  const {request,panel,get}=example();
  const context=fourWeekContext(panel,"own","peer");
  assert.deepEqual(context.units,[8,73]);
  assert.deepEqual(context.price,[10,9.6]);
  assert.deepEqual(context.gap,{before:0,after:0.69,own:0.3,other:-0.4,driver:"other"});
  const facts=get(),c=prepareChoice(request,facts);
  const pair=find(c,"pair").value;
  pair.fourWeek.gap=pair.last;
  assert.ok(checkChoice(request,facts,copy(c)).issues.includes("evidence-pair"));
  panel.included=["own"];
  panel.series.peer[1]=null;
  const limited=fourWeekContext(panel,"own","peer");
  assert.deepEqual(limited.share,[null,null]);
  assert.equal(limited.gap.before,null);
  assert.equal(limited.gap.driver,null);
  assert.equal(limited.price[1],9.6);
});

test("a large member can reverse the apparent recovery without replacing official shares",()=>{
  const {request,panel,books,get}=example("monitor",false);
  // The tracked member contracts from 41 to 12. The subject also falls,
  // losing ground to the expanding remainder.
  panel.series.own[7]={units:4,revenue:56};
  panel.totals[7].units-=4;
  panel.totals[7].revenue-=56;
  const f=get(),c=prepareChoice(request,f);
  assert.equal(books[0].members.own.series[7].units,4);
  assert.deepEqual(find(c,"flip").value.remaining,[12,21]);
  assert.deepEqual(find(c,"flip").value.share,[41.67,19.05]);
  assert.deepEqual(find(c,"trade").value.weekly.slice(-2),[9.43,12.12]);
  assert.ok(by(c,"defend").limits.includes(find(c,"flip").ref));
  assert.ok(by(c,"investigate").support.includes(find(c,"movement").ref));
  assert.deepEqual(checkChoice(request,f,c).issues,[]);
  assert.ok(probeChoice(request,f,c).every(p=>p.pass));
});
