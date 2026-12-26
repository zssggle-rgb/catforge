import {test} from "node:test";
import assert from "node:assert/strict";
import {portfolioInputs,portfolioInputBatches} from "./portfolio-input.mjs";
import {portfolioCandidates} from "./portfolio-candidates.mjs";
import {portfolioQuestions} from "./portfolio-questions.mjs";
import {choiceFacts,choiceMethod,parseChoice,applyChoice} from "./portfolio-choice.mjs";
import {judgeChoice,portfolioAnswer} from "./portfolio-judgment.mjs";
import {portfolioBook,renderPortfolio} from "./portfolio-reader.mjs";
import {weeklyBrief} from "./weekly-brief.mjs";
import {weeklyFacts} from "./weekly-facts.mjs";
import {plan} from "./task.mjs";
import {hasStudyIntent,weeklySubject} from "./study.mjs";

function sample(goal="销量及市场份额"){
  const weeks=["a","b","c","d","e","f","g","h"];
  const series=p=>weeks.map((_,i)=>({units:i<6?4:p,revenue:(i<6?4:p)*(1+p)}));
  const products=["a","b","p"].map((sku,i)=>({sku,model:"Model "+sku,role:["subject","sibling","peer"][i],
    purchase:{sku,review_status:"internal",position_refs:[],reasons:{r:{benefit:"same",role:"primary",
       uses:[{standard:sku+"/s",evidence:["q"]}]}}},
    sources:[{kind:"claim",value:"source",evidence_id:"q",links:[{standard:sku+"/s",reasons:["r"],parameters:[],axes:["v"]}]}]}));
  const panel={channel:"X",cohort:"same",members:3,comparable:3,evidence_sha256:"source",
    included:["a","b","p"],series:{a:series(6),b:series(1),p:series(5)},
    totals:weeks.map(()=>({units:100,revenue:500}))};
  const data={version:"release",scope:{instance:"a",category_code:"other",snapshot:"s",fact_manifest_hash:"m",
      source_id:"i",project_id:"j"},own:{identity:{sku:"a",model:"Model a",brand:"own"}},
    weekly_edition:{weeks,version:"w"},decision_inputs:{products,axes:{v:"axis"},edition:"e",market:"group",weeks,panels:[panel]}};
  const rows=portfolioInputs([data],goal),c=portfolioCandidates([data],goal);
  const [book]=portfolioQuestions([data],rows,c,goal);
  const [batch]=portfolioInputBatches([data],goal);
  return {data,rows,book,facts:choiceFacts(batch,book,c[0])};
}

const proposal={focus:"M1",edge:null,decision:"保留分工",why:"方向不稳",defer:"暂缓价格研究",risk:"换周反转"};

test("weekly request keeps a single resolved model and never consumes a price trial",async()=>{
  for (const q of ["经营五问","最近经营得怎么样？","价格是否需要调整，为什么？"])
    assert.equal(hasStudyIntent("ABC-505A "+q),true);
  assert.equal(weeklySubject("ABC-505A 降价 5% 试算"),undefined);
  assert.equal(weeklySubject("ABC-505A 和 ABC-506B 经营五问"),undefined);
  const task=await plan("ABC-505A 经营五问");
  assert.equal(task.weekly,true);
  assert.deepEqual(task.args,{own:"ABC-505A",lookup:"model",view:"diagnosis"});
  assert.equal((await plan("ABC-505A 经营诊断")).weekly,true);
  assert.notEqual((await plan("ABC-505A 只看专业电商经营诊断")).weekly,true);
});

test("single literal identifiers keep their full suffix and never swallow constraints",async()=>{
  for (const id of ["XY12D","21D-M+","AB-23C/D9-H(T)","RC/ZX-982","K900/Z-780"]) {
    assert.equal((await plan(id+" 经营五问")).args.own,id);
    assert.equal(hasStudyIntent(id+" 与竞品相比有什么优势和不足？"),true);
  }
  for (const text of ["AA-12 降价 5% 经营诊断","AA-12 和 BC-13 经营五问",
     "AA-12 升级版经营五问","AA-12 只看平台电商经营诊断","30 经营五问"])
    assert.equal(weeklySubject(text),undefined);
});

test("weekly output retains simultaneous growth, risk and shared evidence",()=>{
  const {data}=sample();
  for (const p of data.decision_inputs.products) {
    p.purchase.reasons.r.role="核心";
    p.sources[0].value="axis statement";
  }
  const a=weeklyBrief({},data);
  assert.match(a.report,/Model b 份额承压/);
  assert.match(a.report,/增长对手，跟踪Model p/);
  assert.match(a.report,/对照线索【axis】/);
  assert.doesNotMatch(a.report,/双方都讲/);
  assert.match(a.action,/Model b/);
  data.decision_inputs.products.reverse();
  assert.deepEqual(weeklyBrief({},data),a);
  data.decision_inputs.products.find(p=>p.role==="subject").sources[0].value="unrelated";
  assert.doesNotMatch(weeklyBrief({},data).report,/双方都讲/);
});

test("compare-only material remains paired across roles without authorising copy",()=>{
  const {data}=sample(), d=data.decision_inputs;
  d.comparisons={p:[{topic:"用途",basis:"P",reason:"r",left:"侧一",right:"侧二",
    left_ids:["a"],right_ids:["b"]}]};
  d.products[0].purchase.reasons.r.role="待核";
  const brief=weeklyBrief({},data);
  assert.match(brief.sections[2].body,/部分重合【用途】，本款「侧一」，对方「侧二」/);
  assert.doesNotMatch(brief.sections[3].body,/侧一/);
  delete d.comparisons;
  d.outcomes={p:[{match:"U",axis:"v",left:["q"],right:["q"],reasons:[]}]};
  assert.doesNotMatch(weeklyBrief({},data).sections[2].body,/Model p[^\n]*【/);
});

test("missing, zero, single-period peak and contradictory denominators remain distinct",()=>{
  const {data}=sample();
  const p=data.decision_inputs.panels[0];
  p.series.a[7]={units:0,revenue:0};
  assert.equal(weeklyFacts(data)[0].own.kind,"observe");
  p.series.a[6]={units:0,revenue:0};
  assert.match(weeklyBrief({},data).report,/缺可比价差/);
  p.series.a[6]=p.series.a[7]={units:2,revenue:12};
  p.members=4;
  p.reported=p.totals.map((_,i)=>({units:i<6?500:100,revenue:500,observed_skus:4}));
  assert.match(weeklyBrief({},data).report,/方向不一致/);
  p.included=["b","p"];
  p.comparable=2;
  p.series.a[0]=null;
  const missing=weeklyBrief({},data);
  assert.equal(missing.decision.status,"limited");
  assert.doesNotMatch(missing.report,/Model p|Model b/);
});

test("a cheaper, growing alternative warrants a conditional trial, no exclusive claim",()=>{
  const {data}=sample();
  const p=data.decision_inputs.panels[0];
  p.series.a=p.series.a.map((_,i)=>({units:i<6?6:3,revenue:i<6?60:30}));
  data.decision_inputs.products[0].purchase=null;
  const r=weeklyBrief({},data);
  assert.match(r.report,/小范围价格试验/);
  assert.match(r.report,/缺双方可核原文/);
  assert.doesNotMatch(r.report,/双方都讲/);
  p.series.a=p.series.a.map(x=>({...x,revenue:x.units}));
  assert.match(weeklyBrief({},data).report,/不追降/);
});
const ruling={...proposal,response:"收窄表述",tradeoff:"有共同能力",refs:[["M1","r"]],
  work:"验证场景",use:"决定是否保留表达",switchWhen:{member:"M1",metric:"share",direction:"up",effect:"重新观察"}};
const review={omit:[],hold:false,note:"可以保留"};
const parse=(p,f,phase="decide",plan=ruling)=>parseChoice(JSON.stringify(p),phase,f,plan);

test("blind materials have authorised roles, full and recent windows, no old choices",()=>{
  const {facts}=sample();
  assert.equal(facts.products.M1.series.length,7);
  assert.deepEqual(facts.products.M1.series[2],[12,6,7]);
  assert.equal(sample("销额").facts.products.M1.series[2][0],84);
  assert.equal(facts.products.P1.model,"Model p");
  assert.equal(facts.shared.length,1);
  assert.equal(facts.initial,undefined);
  assert.equal(facts.plan,undefined);
  assert.ok(Object.values(facts.edges).some(d=>d.source==="within-roster"));
});

test("unbound work, wrong owners and impossible followups are rejected locally",()=>{
  const {facts}=sample();
  for(const diff of [{work:null},{use:null},{refs:[]},{focus:"P1"},{edge:"not-an-edge"},
      {switchWhen:{...ruling.switchWhen,member:"P1"}},{switchWhen:{...ruling.switchWhen,direction:"unknown"}},
      {refs:[["M1","foreign"]]},{refs:[["P1","r"]]}])
    assert.throws(()=>parse({...ruling,...diff},facts));
  assert.throws(()=>parse({...review,omit:["decision"]},facts,"audit"));
  assert.throws(()=>parse({...proposal,risk:null},facts,"challenge"));
  const waiting=parse({...proposal,response:"保留意见"},facts);
  assert.equal(waiting.work,null);
  assert.equal(waiting.switchWhen,null);
  assert.equal(applyChoice(waiting,null),null);
  assert.equal(applyChoice(waiting,{...review,hold:true}),null);
  const active=applyChoice(ruling,parse({...review,omit:["tradeoff","work","switchWhen"]},facts,"audit"));
  assert.deepEqual(active.refs,[]);
  for(const k of ["work","use","switchWhen","tradeoff"])assert.equal(active[k],null);
  assert.equal(active.decision,ruling.decision);
});

test("two independent calls and a blind audit, including a derived comparator and withdrawn work",async()=>{
  const {data,rows,facts}=sample();
  const [edge,pair]=Object.entries(facts.edges).find(([,p])=>p.source==="within-roster");
  const plan={...ruling,edge,focus:pair.other,refs:[[pair.owner,"r"]]};
  const requests=[];
  const run=async q=>{
    requests.push(q);
    return JSON.stringify(q.phase==="audit"?{...review,omit:["work"]}:q.phase==="decide"?plan:proposal);
  };
  const result=await judgeChoice(rows[0],facts,run,AbortSignal.timeout(3000));
  assert.equal(result.status,"reviewed");
  assert.equal(requests.length,4);
  assert.equal(requests[1].initial,undefined);
  assert.equal(requests[3].challenge,undefined);
  assert.equal(requests[3].initial,undefined);
  const answers=portfolioBook([data],rows,[result])(data,rows[0].facts.scope.goal);
  const answer=portfolioAnswer(rows,result,"a");
  assert.equal(answer.method,choiceMethod);
  assert.equal(answer.gaps[1],-pair.gap[1]);
  assert.equal(answer.work,null);
  const shown=renderPortfolio({},data,answers).report;
  assert.match(shown,/本周决定/);
  assert.match(shown,/下期复核/);
  assert.doesNotMatch(shown,/验证场景|另需工作/);
});

test("a final optional defect stops at its own boundary and still requires blind review",async()=>{
  const {data,rows,facts}=sample();
  const decide={...ruling,refs:[["P1","unknown"]],use:null,switchWhen:{...ruling.switchWhen,member:"P1"}};
  for(const hold of [true,false]){
    const requests=[];
    const run=async req=>{
      requests.push(req);
      return JSON.stringify(req.phase==="decide"?decide:req.phase==="audit"?{...review,hold}:proposal);
    };
    const r=await judgeChoice(rows[0],facts,run,AbortSignal.timeout(3000));
    assert.deepEqual(requests.map(x=>x.phase),["initial","challenge","decide","decide","audit"]);
    assert.deepEqual(requests.at(-1).plan.withheld,["tradeoff","work","switchWhen"]);
    assert.deepEqual(r.plan.refs,[]);
    for(const k of ["work","use","tradeoff","switchWhen"]) assert.equal(r.plan[k],null);
    assert.equal(r.active?.decision,hold?undefined:ruling.decision);
    const shown=renderPortfolio({},data,[portfolioAnswer(rows,r,"a")]).report;
    assert.equal(shown.includes("单项待核"),!hold);
    assert.doesNotMatch(shown,/验证场景|重新观察|有共同能力/);
  }
  for(const core of [{response:null},{decision:""},{focus:"P1"},{edge:"unknown"}])
    assert.throws(()=>parseChoice(JSON.stringify({...decide,...core}),"decide",facts,null,true));
});

test("display the bound peer and comparison without changing model numbers or raw replies",async()=>{
  const {data,rows,facts}=sample();
  const [edge,pair]=Object.entries(facts.edges).find(([,e])=>e.other==="P1");
  const plan={...ruling,edge,focus:pair.owner,why:"与P1比较，保留X-P1"};
  const run=async q=>JSON.stringify(q.phase==="audit"?review:q.phase==="decide"?plan:proposal);
  const r=await judgeChoice(rows[0],facts,run,AbortSignal.timeout(3000));
  const answer=portfolioAnswer(rows,r,"a");
  const shown=renderPortfolio({},data,[answer]).report;
  assert.ok(shown.includes("与Model p比较，保留X-P1"));
  assert.equal(answer.why,plan.why);
});
