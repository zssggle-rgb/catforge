import {test} from "node:test";
import assert from "node:assert/strict";
import {digest,judgeQuestion,questionBrief,questionAnswer} from "./question-judgment.mjs";
import {checkMarketView,checkSides,inspectJudgment,reviewRequest,reviewResult} from "../acceptance/question-check.mjs";
import {assembleReviews,prepareQuestions,resumeInputs,writeQuestion} from "../acceptance/question-replay.mjs";
import {replayChoices} from "../acceptance/choice-replay.mjs";
import {replayFacts} from "../acceptance/fact-replay.mjs";
import {liveJudgment} from "./live-judgment.mjs";
import {managerCard} from "../feishu-expert/card.mjs";

function fixture(goal="trial") {
  const common={category_code:"X",version:"v",edition:"e"};
  const own={...common,sku:"A",model:"one",role:"own"};
  const other={...common,sku:"B",model:"two",role:"competitor"};
  const plan={goal,subjects:[own,other],anchors:["which"],needs:["value"]};
  const request={prompt:"which option?",plan,answer:"old answer",label:"winner"};
  const products=[{role:"subject",sku:"A",model:"one"},{role:"peer",sku:"B",model:"two"}];
  for (const p of products) p.sources=[{kind:"claim",value:p.sku,evidence_id:p.sku,label:"usage",boundary:"component",links:[]}];
  const panels=[{channel:"web",cohort:"c",comparable:2,included:["A","B"],evidence_sha256:"ledger",
    totals:Array(8).fill({units:4,revenue:12}),series:{A:Array(8).fill({units:2,revenue:8}),
      B:Array(8).fill({units:2,revenue:4})}}];
  const decision_inputs={weeks:[1,2,3,4,5,6,7,8],edition:"e",products,panels};
  const receipt={scope:{category_code:"X",project_id:"g",source_id:"s",instance:"i"},version:"v",
    analysis_id:"d",own:{identity:own},decision_inputs};
  const graph={responses:{receipt}};
  const discovery=replayFacts([plan],graph,[]);
  const choices=replayChoices([request],discovery,graph,[]);
  const [task]=prepareQuestions([request],discovery,graph,[],choices);
  return {task,request,discovery,graph,choices};
}
const response=job=>{
  const {phase,input}=job;
  const refs=Object.keys(input.facts);
  const data={initial:{choice:"wait",proposal:"hold",reason:"original",counter:"caveat",refs},
    challenge:{choice:"wait",proposal:"keep",premise:"premise",objection:"another explanation",refs},
    decide:{choice:"wait",answer:"hold",reason:"credible",response:"retain",effect:"keep",caution:"conditional",refs},
    direct:{answer:"compare",reason:"shared",caution:"bounded",refs}};
  return {digest:job.digest,body:JSON.stringify(data[phase])};
};

test("sealed questions do not leak labels, drafts, expectations or cross-turn state",async()=>{
  const {task,choices,discovery,graph,request}=fixture();
  const jobs=[];
  const row=await writeQuestion(task,job=>{
    jobs.push(structuredClone(job));
    const reply=response(job);
    job.input.prompt="changed";
    return reply;
  });
  assert.deepEqual(row.issues,[]);
  assert.deepEqual(jobs.map(x=>x.phase),["initial","challenge","decide"]);
  assert.deepEqual(jobs[0].input,jobs[1].input);
  assert.equal(jobs[1].input.initial,undefined);
  assert.ok(!JSON.stringify(jobs).includes("old answer"));
  assert.equal(jobs[2].input.initial.reason,"original");
  assert.equal(jobs[2].input.challenge.objection,"another explanation");
  assert.equal(row.answer.decision.status,"candidate");
  assert.ok(!row.answer.text.includes("another explanation"));
  choices[0].candidate.problem.prompt="another";
  assert.throws(()=>prepareQuestions([request],discovery,graph,[],choices));
  assert.throws(()=>questionBrief(choices[0].candidate,{},request.plan.subjects));
});

test("an invalid opponent answer cannot be replaced with the initial answer",async()=>{
  const {task}=fixture();
  for (const broken of [{digest:"foreign"},{body:"no json"},{body:"{}"}]) {
    const result=await judgeQuestion(task.brief,j=>j.phase==="challenge"?{...response(j),...broken}:response(j));
    assert.equal(result.status,"pending");
    assert.equal(result.trace.decide,undefined);
    assert.ok(inspectJudgment(task.brief,result).length);
    assert.throws(()=>questionAnswer({problem:task},result));
  }
});

test("live decisions render only after review, without internal opinions or extra reads",async()=>{
  for (const goal of ["trial","compare"]) {
    const {request,graph}=fixture(goal);
    const receipt=graph.responses.receipt;
    const pack={receipt,version:receipt.version,source:receipt.analysis_id,missing:[],evidence:[]};
    const catalogPlan={...request.plan,subjects:request.plan.subjects.map(({edition,...row})=>row)};
    const crossed=structuredClone(catalogPlan);
    crossed.subjects[0].edition="another-edition";
    let calls=0;
    const rejected=await liveJudgment(()=>calls++)(request.prompt,crossed,pack,new AbortController().signal);
    assert.equal(calls,0);
    assert.equal(rejected.decision.review,"pending");
    for (const impact of [null,"qualify","change","broken"]) {
      const phases=[];
      const run=liveJudgment(job=>{
        phases.push(job.phase);
        if (job.phase!=="review") return response(job);
        assert.equal(job.input.initial,undefined);
        const findings=impact?[{impact,field:"answer",code:"support",refs:["Q"],why:"internal"}]:[];
        return {digest:job.digest,body:JSON.stringify({assessment:"internal",findings})};
      });
      const result=await run(request.prompt,catalogPlan,pack,new AbortController().signal);
      assert.deepEqual(phases,goal==="trial"?["initial","challenge","decide","review"]:["direct","review"]);
      assert.equal(result.decision.review,({change:"revise",broken:"pending",qualify:"qualify"})[impact]??"usable");
      assert.equal(result.headline.includes("待复核"),["change","broken"].includes(impact));
      assert.doesNotMatch(JSON.stringify(managerCard(result)),/another explanation|internal|old answer/);
    }
  }
});

test("direct comparisons require peer evidence but no manufactured decision or follow-up",async()=>{
  const {task}=fixture("compare");
  const row=await writeQuestion(task,response);
  assert.deepEqual(row.issues,[]);
  assert.deepEqual(row.events.map(e=>e.phase),["direct"]);
  assert.ok(row.answer.decision.omitted.includes("next"));
  assert.ok(JSON.stringify(task.brief.facts).includes("component"));
  const bad=await writeQuestion(task,j=>{
    const v=JSON.parse(response(j).body);
    v.refs=v.refs.filter(k=>task.brief.facts[k].sku==="A");
    return {digest:j.digest,body:JSON.stringify(v)};
  });
  assert.equal(bad.answer,null);
});

test("a decision, a reply and a different subject cannot be spliced together",async()=>{
  const {task,request}=fixture();
  const row=await writeQuestion(task,response);
  const baseline=[{...request,answer:row.answer}];
  const [{previous,current}]=assembleReviews([task],[row],baseline);
  assert.deepEqual(previous,current);
  assert.ok(!JSON.stringify(current.input).includes("original"));
  assert.equal(current.input.options,undefined);
  assert.throws(()=>assembleReviews([task],[],baseline));
  assert.throws(()=>assembleReviews([task],[{...row,token:"foreign"}],baseline));
  const copy=structuredClone(row);
  copy.answer.headline="different";
  assert.throws(()=>assembleReviews([task],[copy],baseline));
  row.result.trace.initial.result.choice="test";
  assert.ok(inspectJudgment(task.brief,row.result).includes("inconsistent"));
  row.result.verdict.refs=["S999"];
  assert.ok(inspectJudgment(task.brief,row.result).includes("reference"));
  assert.ok(inspectJudgment({...task.brief,prompt:"different"},row.result).includes("binding"));
});

test("independent review separates a limited claim from a decision-changing fault",async()=>{
  const {task}=fixture();
  const {answer}=await writeQuestion(task,response);
  const req=reviewRequest(task.brief,answer);
  const make=findings=>({digest:req.digest,body:JSON.stringify({assessment:"assessment",findings})});
  const claim={field:"reason",code:"fact",why:"time period",impact:"qualify",refs:["S1"]};
  assert.equal(reviewResult(req,make([])).status,"usable");
  assert.equal(reviewResult(req,make([claim])).status,"qualify");
  assert.equal(reviewResult(req,make([{...claim,impact:"change"}])).status,"revise");
  assert.equal(reviewResult(req,make([{...claim,refs:["invented"]}])).status,"pending");
  assert.equal(reviewResult(req,make([{...claim,field:"next"}])).status,"pending");
  assert.equal(reviewResult(req,{digest:digest([])}).status,"pending");
});

test("resume binds exact phase inputs, accepts integer handles and never resamples an opinion",async()=>{
  const {task}=fixture();
  const calls=[];
  const first=await writeQuestion(task,job=>{
    if (job.phase==="decide") throw Error("timeout");
    const r=response(job),v=JSON.parse(r.body);
    v.refs=v.refs.map(k=>Number(k.slice(1)));
    return {...r,body:JSON.stringify(v)};
  });
  assert.equal(first.result.status,"pending");
  assert.throws(()=>resumeInputs([task],[]));
  assert.throws(()=>resumeInputs([task],[{...first,index:2}]));
  const [next]=resumeInputs([task],[{...first,index:0}]);
  const written=await writeQuestion(next,job=>{calls.push(job.phase);return response(job);});
  assert.deepEqual(calls,["decide"]);
  assert.deepEqual(written.issues,[]);
  assert.deepEqual(written.events.slice(0,2),first.events);
  await assert.rejects(writeQuestion({...next,prior:next.prior.concat(next.prior)},response));
  next.prior[0].digest="foreign";
  await assert.rejects(writeQuestion(next,response));
  for (const bad of [0,-1,"1 to 3",99]) {
    const result=await judgeQuestion(task.brief,j=>{
      const reply=response(j);
      reply.body=JSON.stringify({...JSON.parse(reply.body),refs:[bad]});
      return reply;
    });
    assert.equal(result.status,"pending");
  }
});

test("only a unique literal display label can stand in for an option ID",async()=>{
  const {task}=fixture();
  const [a,b]=task.brief.options;
  async function withChoice(choice) {
    return judgeQuestion(task.brief,job=>{
      const reply=response(job);
      if (job.phase==="decide") reply.body=JSON.stringify({...JSON.parse(reply.body),choice});
      return reply;
    });
  }
  assert.equal((await withChoice(a.label+"，原因另列")).verdict.choice,a.id);
  for (const ambiguous of [a.label+"，"+b.label,"反对"+a.label,a.label.slice(0,2),null]) {
    assert.equal((await withChoice(ambiguous)).status,"pending");
  }
});

test("a tracked comparison may be outside the denominator and a change belongs to the subject",()=>{
  const {request,graph}=fixture();
  const panel=graph.responses.receipt.decision_inputs.panels[0];
  panel.included=["A"];
  panel.series.A=structuredClone(panel.series.A).map(r=>({...r}));
  panel.series.A[7].revenue=6;
  const facts=replayFacts([request.plan],graph,[]);
  const choices=replayChoices([request],facts,graph,[]);
  const [{brief}]=prepareQuestions([request],facts,graph,[],choices);
  const signals=Object.values(brief.facts);
  const pair=signals.find(e=>e.kind==="pair");
  assert.equal(pair.value.对手属于固定组,false);
  assert.deepEqual(pair.value.对手近期前后两周.固定组份额百分比,[null,null]);
  assert.equal(pair.value.本品减对手成交价差.末两单周.own,-1);
  const counter=signals.find(e=>e.kind==="exception");
  assert.equal(counter.sku,"A");
  assert.equal(counter.对照,"B");
  pair.value.对手属于固定组=true;
  assert.equal(checkMarketView(brief,graph.responses.receipt,[]),false);
});

test("two-sided evidence belongs to each speaker even with the same topic",()=>{
  const {request,discovery,choices,graph}=fixture("compare");
  const candidate=structuredClone(choices[0].candidate);
  candidate.evidence.push({ref:"SX",kind:"partial",peer:"B",value:[{topic:"use",left:"only a",right:"only b"}]},
    {ref:"SY",kind:"overlap",channel:"web",peer:"B",value:[{topic:"use",left:[{benefit:"a"}],right:[{benefit:"b"}]}]});
  const present=()=>questionBrief(candidate,discovery[0].facts,request.plan.subjects,graph.responses.receipt);
  const brief=present();
  assert.ok(checkSides(brief,candidate));
  for (const ref of ["SX","SY"]) {
    const changed=structuredClone(brief),item=changed.facts[ref].value[0];
    assert.equal(item.本品.sku,"A");
    assert.equal(item.对手.sku,"B");
    item.对手.材料=item.本品.材料;
    assert.equal(checkSides(changed,candidate),false);
  }
  candidate.evidence.at(-1).peer="A";
  assert.throws(present,/sides/);
});

test("peer share uses the same dates and denominator as peer volume",()=>{
  const {task,graph}=fixture();
  const pair=Object.values(task.brief.facts).find(e=>e.kind==="pair");
  assert.deepEqual(pair.value.对手近期前后两周,{台数:[4,4],固定组份额百分比:[50,50]});
  pair.value.对手近期前后两周.固定组份额百分比[0]=0;
  assert.equal(checkMarketView(task.brief,graph.responses.receipt,[]),false);
});

test("census sales date follows the transaction week even when product material lags",()=>{
  const {graph}=fixture();
  const receipt=graph.responses.receipt;
  const book={sku:"A",channel:"web",cohort:"c",graph_weeks:[4,5,6,7],
    members:{C:{series:[1,1,1,1,1,2,3,4].map(units=>({units}))}}};
  const brief={sku:"A",weeks:receipt.decision_inputs.weeks,facts:{S1:{
    kind:"outside",sku:"C",channel:"web",value:{交易周及销量:{5:1,6:2,7:3,8:4},
      属于成交固定组:true,产品图谱截止周仅限价值资料:7}}}};
  assert.equal(checkMarketView(brief,receipt,[book]),true);
  brief.facts.S1.value.交易周及销量={4:1,5:2,6:3,7:4};
  assert.equal(checkMarketView(brief,receipt,[book]),false);
});
