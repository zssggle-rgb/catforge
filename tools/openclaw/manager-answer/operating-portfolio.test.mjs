import assert from "node:assert/strict";
import {test} from "node:test";
import {portfolioFacts} from "./operating-portfolio.mjs";
import {inputFor,portfolioInputs,readComparison} from "./portfolio-input.mjs";
import {judgePortfolio,portfolioAnswer,portfolioCase} from "./portfolio-judgment.mjs";
import {portfolioBook,renderPortfolio} from "./portfolio-reader.mjs";
import {comparisonReader,evidenceView} from "./portfolio-evidence.mjs";
import {parseImpact,valueFacts,valueMethod} from "./portfolio-value.mjs";
import {portfolioCandidates} from "./portfolio-candidates.mjs";
import {portfolioQuestions,questionPrice} from "./portfolio-questions.mjs";

function sample(sku="lo", peer="p") {
  const weeks=["1","2","3","4","5","6","7","8"];
  const product=(k,role)=>({sku:k,model:"model "+k,role,purchase:null,sources:[]});
  const items=["lo","hi"].map(s=>product(s,s===sku?"subject":"sibling"));
  // Intentionally use the same local reason and evidence IDs for different products.
  for (const p of items) {
    const standard=p.sku+"/a";
    p.purchase={sku:p.sku,review_status:"internal",position_refs:[],reasons:{
      local:{benefit:p.model,role:"primary",uses:[{standard,evidence:["quote"]}]}}};
    p.sources=[{kind:"claim",evidence_id:"quote",links:[{standard,reasons:["local"],parameters:[]}]}];
  }
  const rows=(x,y,price=3)=>weeks.map((_,i)=>{
    const units=i<6?x:y;
    return {units:String(units),revenue:String(units*price)};
  });
  const panel={channel:"market",cohort:"fixed",evidence_sha256:"proof-"+sku,
    members:5,comparable:4,totals:rows(100,200,6),included:["lo","hi",peer],
    series:{lo:rows(10,30),hi:rows(20,60,5),[peer]:rows(30,30)}};
  return {scope:{instance:"a",source_id:"b",project_id:"c",category_code:"ANY",snapshot:"d",fact_manifest_hash:"e"},
    own:{identity:{sku,brand:"brand"}},version:"release",weekly_edition:{weeks,version:"weekly"},
    decision_inputs:{edition:"edition",weeks,market:"segment",products:[...items,product(peer,"peer")],panels:[panel]}};
}

test("question evidence keeps the same owners, goals and source windows after an entry swap",()=>{
  const data=[sample(),sample("hi","q")];
  const goal="销额",rows=portfolioInputs(data,goal),candidates=portfolioCandidates(data,goal);
  const [book]=portfolioQuestions(data,rows,candidates,goal);
  assert.deepEqual([book],portfolioQuestions([...data].reverse(),rows,candidates,goal));
  assert.throws(()=>portfolioQuestions(data,rows,candidates),/版本/);
  assert.throws(()=>portfolioQuestions(data,rows,[],goal),/版本/);
  assert.deepEqual(book.windows.slice(0,2),[["5","6"],["7","8"]]);
  assert.equal(book.questions.find(q=>q.sku==="lo").changes.fixed[0],2.5);
  assert.equal(book.aggregate.reported,null);
  assert.equal(book.directions.find(d=>d.other==="q").owner,"hi");
  assert.equal(book.directions.find(d=>d.other==="p").owner,"lo");
  assert.deepEqual(book.directions.find(d=>d.other==="hi").gap,Array(6).fill(-2));
  const request={input:book.input,via:book.directions.find(d=>d.other==="hi").id,
    left:"hi",right:"lo",weeks:["7","8"]};
  assert.equal(questionPrice(book,request).value,2);
  assert.equal(questionPrice(book,{...request,left:"lo",right:"hi"}).value,-2);
  assert.throws(()=>questionPrice(book,{...request,right:"p"}),/对象/);
  assert.throws(()=>questionPrice(book,{...request,input:"another"}),/范围/);
  assert.throws(()=>questionPrice(book,{...request,weeks:["6","8"]}),/期间/);
  const empty=structuredClone(book);
  empty.directions.find(d=>d.id===request.via).gap[1]=null;
  assert.equal(questionPrice(empty,request).value,null);
});

test("question lookup keeps no-baseline cases empty and derived pairs distinct",()=>{
  const d=sample(),p=d.decision_inputs.panels[0];
  const read=()=>portfolioQuestions([d],portfolioInputs([d]),portfolioCandidates([d]))[0];
  for(const w of p.series.hi.slice(6)) Object.assign(w,{units:5,revenue:25});
  p.reported=p.totals.map(row=>({...row,observed_skus:p.comparable}));
  const book=read();
  const pair=book.directions.find(d=>d.owner==="hi" && d.other==="lo");
  assert.equal(pair.source,"within-roster");
  assert.equal(pair.signal,null);
  assert.deepEqual(pair.joint.reported,pair.joint.fixed);
  assert.ok(!book.directions.some(d=>d.owner==="hi" && d.other==="p"));
  p.included=[];
  p.comparable=0;
  assert.equal(read().aggregate,null);
  assert.deepEqual(read().directions,[]);
});

test("tiny changes survive serialization without acquiring a direction",()=>{
  const d=sample(),p=d.decision_inputs.panels[0];
  for(const w of p.totals) Object.assign(w,{units:100000,revenue:600000});
  for(const w of p.series.lo.slice(6)) Object.assign(w,{units:9,revenue:27});
  const copy=x=>JSON.parse(JSON.stringify(x));
  const [book]=portfolioQuestions([d],copy(portfolioInputs([d])),copy(portfolioCandidates([d])));
  assert.equal(book.questions.find(q=>q.sku==="lo").changes.fixed[0],0);
  assert.deepEqual(book,copy(book));
});

test("candidate goals use their own denominator, with no made-up evidence or peer",()=>{
  const d=sample(),p=d.decision_inputs.panels[0];
  for (const w of p.series.lo.slice(6)) w.revenue=30;
  const find=goal=>portfolioCandidates([d],goal)[0].issues.find(x=>x.sku==="lo");
  assert.equal(find().kind,"growth");
  const value=find("销额");
  assert.equal(value.kind,"pressure");
  assert.deepEqual(value.trend.totals,[60,60]);
  assert.deepEqual(value.questions.checkClaims,[]);
  assert.deepEqual(value.questions.externalGains,[]);
  assert.throws(()=>find("unsupported"),/目标/);
});

test("repeated products retain only supported driver paths without disturbing price facts",()=>{
  const a=sample(),b=sample("hi");
  for(const d of [a,b]) {
    for(const p of d.decision_inputs.products.slice(0,2)) {
      p.sources[0].value="documented";
      p.sources[0].links[0].axes=["common","one-sided"];
    }
    const rows=d.decision_inputs.panels[0].series.lo;
    for (const w of rows.slice(6)) Object.assign(w,{units:8,revenue:24});
  }
  b.decision_inputs.products[0].sources[0].links[0].axes=["common"];
  const [r]=portfolioCandidates([a,b]),swap=portfolioCandidates([b,a]);
  assert.deepEqual([r],swap);
  const q=r.issues.find(x=>x.sku==="lo").questions;
  assert.deepEqual(q.checkClaims,[{id:"common",others:["hi"]}]);
  assert.deepEqual(q.lastPrices.higher,["hi"]);
  assert.deepEqual(q.latePrices.higher,["hi"]);
  assert.equal(r.products.find(x=>x.sku==="lo").links[0].name,null);
});

test("candidate dossier keeps a real external gain and its proper owner, including single-sided cases",()=>{
  const d=sample(),p=d.decision_inputs.panels[0];
  for (const w of p.series.lo.slice(6)) Object.assign(w,{units:12,revenue:36});
  for (const w of p.series.p.slice(6)) Object.assign(w,{units:70,revenue:210});
  const [r]=portfolioCandidates([d]);
  const q=r.issues.find(x=>x.sku==="lo").questions;
  assert.deepEqual(q.externalGains,["p"]);
  assert.equal(r.comparisons.find(c=>c.other==="p").otherTrend.kind,"growth");
  p.included=[];
  p.comparable=0;
  const [empty]=portfolioCandidates([d]);
  assert.equal(empty.aggregate,null);
  assert.ok(empty.issues.every(x=>x.kind==="no-baseline"));
  assert.deepEqual(empty.comparisons,[]);
});

test("entry identity and tracked rivals never enter shared products, facts or key",()=>{
  const left=sample(),right=sample("hi","q");
  right.decision_inputs.products.reverse();
  const [a]=portfolioFacts([left]), [b]=portfolioFacts([right]);
  assert.deepEqual(a.common,b.common);
  assert.equal(a.key,b.key);
  const groups=portfolioFacts([left,right]);
  assert.deepEqual(groups,portfolioFacts([right,left]));
  assert.equal(groups.length,1);
  const [{entries,common}]=groups;
  assert.deepEqual(entries.map(e=>e.evidence),["proof-hi","proof-lo"]);
  assert.deepEqual(entries.map(e=>e.comparisons.find(p=>p.role==="peer").sku),["q","p"]);
  assert.equal(common.mode,"portfolio");
  assert.equal(common.aggregate.units.points,15);
  assert.equal(common.aggregate.revenue.points,10.83);
  assert.deepEqual(common.aggregate.units.period,{before:60,after:180,delta:120,marketEffect:60});
  assert.equal(common.aggregate.units.market.recent.equivalent,60);
  for (const p of common.products) {
    assert.equal(p.profile.reasons[0].sku,p.sku);
    assert.equal(p.profile.reasons[0].benefit,p.model);
    assert.equal(p.metrics.units.mix.direction,0);
  }
  for (const e of entries) assert.equal(e.comparisons.find(c=>c.role==="sibling").signal,"both_up");
});

test("one eligible product has no invented internal change, an absent product is not zero",()=>{
  const data=sample(),p=data.decision_inputs.panels[0];
  p.included=["hi","p"];
  p.series.lo[6]=null;
  data.decision_inputs.products[0].purchase=null;
  const [row]=portfolioFacts([data],"销额");
  assert.equal(row.scope.goal,"销额");
  assert.equal(row.common.mode,"single");
  assert.equal(row.common.products[0].metrics.revenue.mix,null);
  assert.equal(row.common.products[1].metrics,null);
  assert.equal(row.common.products[1].profile,null);
  assert.equal(row.entries[0].comparable,false);
  assert.ok(row.entries[0].comparisons.every(c=>c.signal==="reference" && c.joint===null && c.mix===null));
  p.included=["p"];
  const [empty]=portfolioFacts([data]);
  assert.equal(empty.common.aggregate,null);
  assert.equal(empty.common.mode,"unknown");
});

test("zero volume keeps zero sales and unknown price, zero market invalidates comparison",()=>{
  const data=sample(),p=data.decision_inputs.panels[0];
  for (const rows of [p.totals,...Object.values(p.series)]) rows[7]={units:0,revenue:0};
  const [{common}]=portfolioFacts([data]);
  assert.equal(common.aggregate.units.values[7],0);
  assert.equal(common.aggregate.units.points,null);
  assert.equal(common.aggregate.units.period.marketEffect,null);
  assert.equal(common.aggregate.prices[7],null);
  assert.equal(common.products[0].metrics.units.mix.stability,"unknown");
});

test("independent scopes stay separate, same-scope contradictions cannot win by ordering",()=>{
  for (const change of [x=>x.version="other",x=>x.scope.instance="elsewhere",
      x=>x.decision_inputs.panels[0].channel="other",x=>x.decision_inputs.panels[0].cohort="different",
      x=>x.scope.category_code="different",x=>x.own.identity.brand="other"]) {
    const other=sample();
    change(other);
    assert.equal(portfolioFacts([sample(),other]).length,2);
  }
  const changed=sample("hi");
  changed.decision_inputs.panels[0].series.lo[4].units="9";
  assert.throws(()=>portfolioFacts([sample(),changed]),/共同事实冲突/);
  assert.throws(()=>portfolioFacts([sample(),sample()]),/重复组合入口/);
  assert.throws(()=>portfolioFacts([]),/缺少/);
});

function contrast(sku="lo",peer="p") {
  const data=sample(sku,peer), {products,panels:[panel]}=data.decision_inputs;
  const rows=xs=>xs.map(units=>({units,revenue:units*2}));
  panel.totals=rows(Array(8).fill(100));
  panel.series.lo=rows([5,5,5,5,30,30,20,20]);
  panel.series.hi=rows([20,20,20,20,10,10,15,15]);
  const prior=sku==="lo"?40:5;
  panel.series[peer]=rows([prior,prior,prior,prior,10,10,25,25]);
  for (const p of products) {
    if (!p.purchase) {
      p.purchase=structuredClone(products[0].purchase);
      p.purchase.sku=p.sku;
      p.purchase.reasons.local.uses[0].standard=p.sku+"/a";
      p.sources=[structuredClone(products[0].sources[0])];
      p.sources[0].links[0].standard=p.sku+"/a";
    }
    p.sources[0].value="quote "+p.sku;
    p.sources.push({kind:"parameter",evidence_id:"same",field:"f",label:"F",value:p.sku});
  }
  return data;
}

test("a shared agenda retains recent pressure despite a favourable long window",()=>{
  const a=contrast(), b=contrast("hi","q"),rows=portfolioInputs([a,b]);
  const [row]=rows,scope=row.facts.key;
  assert.deepEqual(rows,portfolioInputs([b,a]));
  assert.equal(inputFor(rows,scope,"hi"),inputFor(rows,scope,"lo"));
  assert.deepEqual(row.pending,[]);
  const single=portfolioInputs([a])[0];
  assert.deepEqual(single.pending,["hi"]);
  assert.notEqual(single.key,row.key);
  assert.throws(()=>inputFor([single],scope,"hi"));
  assert.throws(()=>inputFor(rows,scope,"p"));
  assert.throws(()=>inputFor([...rows,...rows],scope,"hi"));
  assert.throws(()=>inputFor([{...row,reviews:[]}],scope,"hi"));
  assert.throws(()=>readComparison(row,"hi","p"));
  const pair=readComparison(row,"lo","p");
  assert.deepEqual(pair.selection,["recent-pressure"]);
  assert.equal(pair.bilateral,true);
  assert.deepEqual(pair.sides.map(p=>p.reasons[0].evidence[0].value),["quote lo","quote p"]);
  assert.deepEqual(pair.sides.map(p=>p.parameters[0].value),["lo","p"]);
  assert.equal(row.reviews.find(x=>x.sku==="hi").kind,"check-recovery");
  assert.ok(readComparison(row,"hi","q").selection.includes("long-mix-loss"));
  assert.throws(()=>portfolioInputs([a],"other"));
});

test("a missing profile withholds one comparison, opposite source values fail closed",()=>{
  const a=contrast(),b=contrast("hi");
  const before=portfolioInputs([a,b])[0];
  b.decision_inputs.products[0].purchase=null;
  const [row]=portfolioInputs([a,b]);
  assert.deepEqual(row.facts,before.facts);
  assert.notEqual(row.key,before.key);
  assert.deepEqual(row.comparisons.find(c=>c.owner==="lo" && c.other==="p").missing,["lo"]);
  assert.equal(readComparison(row,"lo","p").bilateral,false);
  assert.equal(readComparison(row,"hi","p").bilateral,true);
  b.decision_inputs.products[2].sources[0].value="conflict";
  assert.throws(()=>portfolioInputs([a,b]),/来源内容冲突/);
  a.decision_inputs.products[2].sources.push(a.decision_inputs.products[2].sources[0]);
  assert.throws(()=>portfolioInputs([a]),/标识/);
});

test("non-entry declines recur across channels only in the same authorised scope",()=>{
  const a=contrast("hi"),[panel]=a.decision_inputs.panels;
  const b=structuredClone(a);
  b.scope.project_id="unrelated";
  a.decision_inputs.panels.push({...panel,channel:"another",cohort:"second"});
  const rows=portfolioInputs([a,b],"销额");
  for (const row of rows) {
    const risk=row.reviews.find(r=>r.sku==="lo");
    assert.equal(risk.kind,"check-decline");
    assert.equal(risk.also.length,row.facts.scope.project_id==="unrelated"?0:1);
    assert.deepEqual(row.pending,["lo"]);
  }
  const [common]=portfolioInputs([sample()]);
  assert.ok(common.comparisons.some(c=>c.reasons.includes("joint-growth")));
  assert.equal(common.comparisons.some(c=>c.reasons.includes("long-mix-loss")),false);
  assert.deepEqual(readComparison(common,"lo","p").selection,[]);
});

test("invalid ownership, invalid membership and broken fixed data fail closed",()=>{
  for (const change of [
    (x,p)=>p.included.push("lo"),(x,p)=>p.comparable=6,(x,p)=>p.series.lo[0]=null,
    (x,p)=>p.series.lo[0].units="-",(x,p)=>p.series.lo[0].units=95,
    (x,p)=>p.series.p[1].revenue=9000,(x,p)=>p.series.lo.pop(),
    x=>x.own.identity.brand=null,x=>x.decision_inputs.products[0].purchase.sku="x",
    x=>x.decision_inputs.products[0].sources=[],x=>x.decision_inputs.products[0].role="peer",
    x=>x.decision_inputs.panels.push(x.decision_inputs.panels[0]),
    x=>x.weekly_edition.weeks=["wrong"]
  ]) {
    const data=sample();
    change(data,data.decision_inputs.panels[0]);
    assert.throws(()=>portfolioFacts([data]));
  }
});

const ruling={move:"verify",focus:"M2",edge:null,why:"同时走弱",action:"核实分工",
  response:"对手增长但不能认定转单",switchWhen:"若恢复则调回日常观察",local:{M1:"复核增长",M2:"准备对照"}};
const feedback={hold:false,omit:[],note:"可执行"};

test("neutral value view keeps local reasons distinct, preserves unknowns and excludes private lookups",()=>{
  const data=[contrast(),contrast("hi","q")],rows=portfolioInputs(data),row=rows[0];
  const facts=portfolioCase(rows,row),read=comparisonReader(data,rows);
  const v=valueFacts(row,facts,read);
  assert.deepEqual(v,valueFacts(row,facts,comparisonReader(data.toReversed(),rows)));
  assert.deepEqual(Object.keys(v.edges),Object.keys(facts.edges));
  assert.equal(v.values.M1.reasons[0][4][0],"quote "+v.members.M1.sku);
  assert.equal(v.values.M2.reasons[0][4][0],"quote "+v.members.M2.sku);
  assert.equal(v.values.M1.recent.length,4);
  assert.deepEqual(v.values.M1.reasons[0][3],[]);
  assert.equal("reasons" in facts.values.M1,false);
  const review={...feedback,omit:["M1","M1"],effect:"context",note:"产品依据支持有限的分工或比较"};
  assert.deepEqual(parseImpact(review,ruling).omit,["M1"]);
  for(const bad of [{effect:""}, {note:" "}, {hold:1}, {omit:["M3"]}])
    assert.throws(()=>parseImpact({...review,...bad},ruling));
});
function reply(phase){
  if(phase==="audit") return feedback;
  if(phase==="decide") return ruling;
  return {focus:phase==="initial"?"M1":"M2",edge:null,move:"observe",why:"比较变化",action:"复核持续性",risk:"遗漏风险"};
}

test("both proposals see the same neutral evidence, switch direction before deciding, withhold unsupported local work",async()=>{
  const data=[contrast(),contrast("hi","q")],rows=portfolioInputs(data),row=rows[0];
  const read=comparisonReader(data,rows),signal=AbortSignal.timeout(4000),calls=[];
  const complete=async q=>{
    calls.push(q);
    if(q.phase==="audit") return JSON.stringify({effect:"changes",hold:false,omit:["M1"],
      note:"产品依据支持有限的分工或比较"});
    const edge=Object.keys(q.facts.edges)[{initial:0,challenge:1,decide:2}[q.phase]];
    const focus=q.facts.edges[edge].owner;
    const id=q.phase==="challenge"&&!q.invalid ? "wrong" : "local";
    return JSON.stringify({...reply(q.phase),edge,focus,tradeoff:"按不同用途分工",refs:[[focus,id]]});
  };
  const r=await judgePortfolio(rows,row,complete,signal,read,valueMethod);
  assert.equal(r.status,"reviewed");
  assert.equal(r.active.local.M1,undefined);
  assert.equal(r.active.local.M2,ruling.local.M2);
  assert.deepEqual(calls.map(q=>q.phase),["initial","challenge","challenge","decide","audit"]);
  assert(calls.every(q=>q.facts===calls[0].facts));
  assert(calls.every(q=>("initial" in q)===(q.phase==="decide") && ("plan" in q)===(q.phase==="audit")));
  assert(calls[0].facts.values[calls[0].facts.edges[r.plan.edge].other].reasons.length);
  const readBack=portfolioBook(data,rows,[r])(data[0],row.facts.scope.goal);
  const result=renderPortfolio({},data[0],readBack);
  assert.equal(result.decision.method,valueMethod);
  assert(result.report.includes(r.plan.tradeoff));
  assert(!result.report.includes("quote "));
  assert.throws(()=>portfolioBook(data,rows,[r,{...r,method:"wrong"}]));
  await assert.rejects(judgePortfolio(rows,row,complete,signal,null,valueMethod));
});

test("market-only proposal can proceed but invalid evidence never reaches the business decision",async()=>{
  const data=[contrast()],rows=portfolioInputs(data),row=rows[0],read=comparisonReader(data,rows);
  const review={...feedback,effect:"market",note:"市场事实足以支持当前安排"};
  const run=async (refs,tradeoff)=>judgePortfolio(rows,row,async q=>JSON.stringify(
    q.phase==="audit" ? review : {...reply(q.phase),refs,tradeoff}),AbortSignal.timeout(3000),read,valueMethod);
  assert.equal((await run([],null)).status,"reviewed");
  for(const [refs,tradeoff] of [[[],"无依据"],[[["M2","local"]],"无关对手"],[[["M1","bad"]],"错误引用"]]){
    const result=await run(refs,tradeoff);
    assert.equal(result.status,"held");
    assert.equal(result.active,null);
  }
});

test("each read is a projection of the same ruling, independent of entry and call order",async()=>{
  const data=[contrast(),contrast("hi","q")],rows=portfolioInputs(data),requests=[];
  const complete=async q=>{
    requests.push(q);
    return JSON.stringify(q.phase==="audit"?{...feedback,omit:["M1"]}:reply(q.phase));
  };
  const r=await judgePortfolio(rows,rows[0],complete,AbortSignal.timeout(10000));
  assert.deepEqual(requests.map(x=>x.phase),["initial","challenge","decide","audit"]);
  assert.deepEqual(requests[0].facts,requests[1].facts);
  assert.equal("initial" in requests[1],false);
  assert.equal("challenge" in requests[3],false);
  assert.equal(requests[3].plan.action,ruling.action);
  assert.equal(requests[1].facts.values.M1.benefits[0][1],"quote hi");
  const book=portfolioBook(data,rows,[r]);
  const [a,b]=data.map(d=>book(d,"销量及市场份额")[0]);
  assert.equal(a.id,b.id);
  assert.equal(a.focus,"lo");
  assert.equal(b.task,null);
  assert.equal(a.task,ruling.local.M2);
  assert.equal(b.action,a.action);
  assert.match(renderPortfolio({},data[1],[b]).report,/组合风险.*model lo/);
  assert.throws(()=>book(data[0],"销额"));
  assert.throws(()=>portfolioBook(data,rows,[]));
  assert.throws(()=>portfolioBook(data,rows,[r,r]));
  assert.throws(()=>portfolioAnswer(rows,{...r,active:null},"hi"));
  data[0].version="new";
  assert.throws(()=>book(data[0],"销量及市场份额"));
  assert.throws(()=>portfolioBook(data,rows,[r]));
});

test("a risk on the second side compares against the first, with names in both views",async()=>{
  const data=[contrast(),contrast("hi","q")],rows=portfolioInputs(data);
  const facts=portfolioCase(rows,rows[0]);
  const [edge,pair]=Object.entries(facts.edges).find(([,v])=>!v.external);
  const run=async q=>JSON.stringify(q.phase==="decide"
    ?{...ruling,focus:pair.other,edge,why:"M1与M2的"+edge+"对照"}:reply(q.phase));
  const result=await judgePortfolio(rows,rows[0],run,AbortSignal.timeout(5000));
  const answers=portfolioBook(data,rows,[result])(data[0],"销量及市场份额");
  assert.equal(answers[0].comparison,facts.members[pair.owner].model);
  const {early,late}=facts.members[pair.owner].trend;
  assert.deepEqual(answers[0].basis.comparison,[early,late]);
  assert.deepEqual(answers[0].basis.focus,pair.share);
  assert.notEqual(answers[0].model,answers[0].comparison);
  const report=renderPortfolio({},data[0],answers).report;
  assert.doesNotMatch(report,/[ME]\d/);
  assert.match(report,/审查意见/);
  assert.match(report,/5–6 与 7–8/);
});

test("invalid directions retry locally, unavailable review cannot restore a plan",async()=>{
  const rows=portfolioInputs([contrast()]),first=rows[0];
  const run=fn=>judgePortfolio(rows,first,fn,AbortSignal.timeout(3000));
  const r=await run(async q=>{
    if(!q.invalid && q.phase==="decide")return JSON.stringify({...ruling,edge:"elsewhere"});
    return JSON.stringify(reply(q.phase));
  });
  assert.equal(r.status,"reviewed");
  assert.deepEqual(r.calls.map(c=>c.phase),["initial","challenge","decide","decide","audit"]);
  for(const bad of ["initial","challenge","decide","audit"]){
    const held=await run(async q=>q.phase===bad?"bad":JSON.stringify(reply(q.phase)));
    assert.equal(held.status,"held");
    assert.equal(held.active,null);
    assert.equal(portfolioAnswer(rows,held,"lo").action,null);
  }
  const veto=await run(async q=>JSON.stringify(q.phase==="audit"?{...feedback,hold:true}:reply(q.phase)));
  assert.equal(veto.active,null);
  const unavailable=await run(async q=>{
    if(q.phase==="challenge")throw Error("offline");
    return JSON.stringify(reply(q.phase));
  });
  assert.equal(unavailable.plan,null);
  assert.equal(unavailable.calls.length,2);
});

test("no baseline, missing cross-channel facts and unrelated actors do not manufacture votes",async()=>{
  const a=contrast(),[panel]=a.decision_inputs.panels;
  a.decision_inputs.panels.push({...panel,channel:"other"});
  const rows=portfolioInputs([a]);
  assert.throws(()=>portfolioCase([rows[0]],rows[0]));
  for(const p of a.decision_inputs.panels)p.included=[];
  const empty=portfolioInputs([a]);
  const result=await judgePortfolio(empty,empty[0],async()=>assert.fail(),AbortSignal.timeout(1000));
  assert.equal(result.calls.length,0);
  const answer=portfolioAnswer(empty,result,"lo");
  assert.equal(renderPortfolio({},a,[answer]).decision.status,"limited");
  assert.throws(()=>portfolioAnswer(empty,result,"hi"));
});

test("on-demand evidence follows both blind choices then only the actual ruling",async()=>{
  const data=[contrast(),contrast("hi","q")],agenda=portfolioInputs(data),row=agenda[0];
  const read=comparisonReader(data,agenda),facts=portfolioCase(agenda,row);
  const keys=Object.keys(facts.edges),seen=[];
  const run=async request=>{
    const {phase,facts:f}=request;
    seen.push(f.comparison);
    if(phase==="audit")return JSON.stringify(feedback);
    const edge=keys[{initial:0,challenge:1,decide:2}[phase]];
    return JSON.stringify({...reply(phase),edge,focus:f.edges[edge].owner});
  };
  const r=await judgePortfolio(agenda,row,run,AbortSignal.timeout(3000),read);
  assert.equal(r.status,"reviewed");
  assert.deepEqual(seen.slice(0,2),[undefined,undefined]);
  assert.deepEqual(seen[2].directions.map(d=>d.edge),keys.slice(0,2));
  assert.deepEqual(seen[3].directions.map(d=>d.edge),[keys[2]]);
  assert.equal(seen[3].products.length,2);
  assert.deepEqual(read(row,facts,[keys[0],keys[0]]),read(row,facts,[keys[0]]));
  assert.deepEqual(read(row,facts,[null]).products,[]);
  assert.throws(()=>read(row,facts,["missing"]));
  assert.throws(()=>read({...row,key:"foreign"},facts,[]));
  assert.throws(()=>comparisonReader([data[0]],agenda));
  assert.deepEqual(comparisonReader(data.toReversed(),agenda)(row,facts),read(row,facts));
});

test("ambiguous context, absent profiles and unsold weeks retain only the supported scope",()=>{
  const data=[contrast(),contrast("hi")];
  for(const d of data){
    d.decision_inputs.panels[0].series.p[0]={units:0,revenue:0};
    const own=d.decision_inputs.products.find(p=>p.sku==="lo");
    own.purchase.reasons.local.uses[0].scene=d.own.identity.sku;
    d.decision_inputs.products.find(p=>p.sku==="p").purchase=null;
  }
  const agenda=portfolioInputs(data,"销额"),row=agenda[0],facts=portfolioCase(agenda,row);
  const read=comparisonReader(data,agenda);
  const edge=Object.keys(facts.edges).find(k=>facts.edges[k].other==="p" && facts.edges[k].owner==="M2");
  const result=read(row,facts,[edge]),[own,other]=result.products;
  assert.equal(result.goal,"销额");
  assert.deepEqual(own.reasons[0].uses,[]);
  assert.equal(own.quotes[0].value,"quote lo");
  assert.equal(other.parameters[0].value,"p");
  assert.deepEqual(other.reasons,[]);
  assert.equal(result.directions[0].bilateral,false);
  assert.equal(result.directions[0].weekly[0].other.price,null);
  assert.equal(result.directions[0].weekly[0].ownerMinusOther,null);
  const view=evidenceView(facts,result);
  assert.equal(view.values.M2,undefined);
  assert.equal(view.comparison.products[0].quotes[0],"quote lo");
});
