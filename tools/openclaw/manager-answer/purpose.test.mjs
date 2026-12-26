import { test } from "node:test";
import assert from "node:assert/strict";
import { planPurpose } from "./purpose.mjs";
import { collectEvidence, readPurpose } from "./purpose-evidence.mjs";
import { answerPurpose, interpretPurpose } from "./purpose-answer.mjs";
import { managerCard } from "../feishu-expert/card.mjs";

const signal = new AbortController().signal;
const own={sku:"a",role:"own",model:"T-50",category_code:"A",version:"v"};
const other={...own,sku:"b",role:"competitor",model:"Z91/X"};
const subjects=[other,own];
const prompt="专业电商，Z91/X 与 T-50 最近价差如何，值得试降吗？";
const route=async()=>JSON.stringify({goal:"trial",anchors:["价差如何","值得试降吗"],facts:["gap"]});
const plan=await planPurpose(prompt,subjects,route,signal);
const rows=units=>units.map((u,i)=>u==null?null:{units:u,revenue:u*(i<6?190:210)});
const panel={channel:"专业电商",members:3,comparable:2,evidence_sha256:"sealed",included:["a","b"],
  totals:rows(Array(8).fill(100)),series:{a:rows([1,2,3,4,5,6,15,20]),b:rows([6,6,6,6,7,6,8,11])}};
function inputs() {
  return structuredClone({market:"样本",edition:"e",weeks:Array.from({length:8},(_,i)=>"W"+(i+1)),
    products:[{sku:"a",role:"subject",model:"T-50",sources:[{kind:"claim",label:"零件",value:"可拆卸",boundary:"仅选配",evidence_id:"A"}]},
      {sku:"b",role:"peer",model:"Z91/X",sources:[]},{sku:"c",role:"peer",model:"Z91/Y",sources:[]}],
    comparisons:{b:[{topic:"清洁",left:"方便清洗",right:"可清洗",left_ids:["L"],right_ids:["R"]}]},
    panels:[panel,{...panel,channel:"其它"}]});
}

test("purpose does not derive an action from a price comparison or assume a trial percentage",async()=>{
  assert.equal(plan.goal,"trial");
  assert.ok(plan.needs.includes("pressure") && !plan.needs.includes("scenario"));
  assert.equal(plan.channel,"专业电商");
  const ask=async goal=>planPurpose(prompt,subjects,async()=>JSON.stringify({goal,anchors:["价差如何"],facts:["gap"]}),signal);
  assert.deepEqual((await ask("facts")).needs,["gap"]);
  assert.equal((await ask("advantage")).goal,"compare");
  assert.equal(await ask("delegate"),undefined);
  const price=await planPurpose("T-50 价格是否需要调整？",[own],()=>assert.fail("model"),signal);
  assert.equal(price.via,"standard");
  assert.equal(price.goal,"adjust");
  const strengths=await planPurpose("T-50 与竞品相比有什么优势和不足？",[own],route,signal);
  assert.deepEqual(strengths.needs,["claim","value"]);
  const bundle=collectEvidence(strengths,inputs());
  assert.ok(bundle.evidence.some(f=>!f.peer && f.refs.includes("A")));
});

test("specialists retain explicit scope, malformed requests cannot create tasks or tools",async()=>{
  for (const prefix of ["华北区","京东旗舰店","下调5%","平台电商","只看上周"]) {
    let calls=0;
    assert.equal(await planPurpose(prefix+prompt,subjects,()=>{calls++;},signal),undefined);
    assert.equal(calls,0);
  }
  const fail=async raw=>planPurpose(prompt,subjects,async()=>raw,signal);
  for (const text of ["empty","null",'{"goal":"adjust","anchors":["未提及"]}',
    '{"goal":"adjust","anchors":["价差"],"facts":["execute"]}']) assert.equal(await fail(text),undefined);
  assert.equal(await planPurpose(prompt,[other],route,signal),undefined);
  await assert.rejects(planPurpose(prompt,subjects,async()=>{throw Error();},AbortSignal.abort()),{name:"AbortError"});
  assert.equal(await answerPurpose(prompt,subjects,signal,{}),undefined);
});

test("a single verified ledger supplies both windows and only the requested pair and channel",()=>{
  const {evidence,missing,scope}=collectEvidence(plan,inputs());
  assert.deepEqual(missing,[]);
  assert.match(scope,/W5–W6 对 W7–W8/);
  assert.equal(evidence.length,4);
  assert.ok(evidence.every(x=>x.sku==="a" && x.version==="v" && x.edition==="e" && (!x.peer || x.peer==="b")));
  assert.match(evidence[0].text,/10→46 \/ 11→35 \/ 15→20/);
  assert.match(evidence[1].text,/近期净增6台/);
  assert.deepEqual(evidence[3].refs,["L","R"]);
  assert.match(evidence[2].text,/仅选配/);
  assert.throws(()=>collectEvidence({...plan,subjects:[{...own,edition:"bad"}]},inputs()));
});

test("unreported, zero and outside cohort are distinct. Neither neighbours nor missing sides can fill holes",()=>{
  const d=inputs(), p=d.panels[0];
  p.included=["a"];
  p.series.b=rows([1,2,3,4,0,0,1,null]);
  d.comparisons.b[0].right_ids=[];
  const pack=collectEvidence(plan,d);
  assert.ok(pack.missing.includes("pressure") && pack.missing.includes("value"));
  const line=pack.evidence.find(x=>x.peer==="b");
  assert.match(line.text,/不在固定组/);
  assert.doesNotMatch(line.text,/份额/);
  assert.match(line.text,/0→未知/);
  assert.match(line.text,/均价\(元\).*未知/);
  d.products=d.products.filter(x=>x.sku!=="b");
  assert.equal(collectEvidence(plan,d).unmatched,true);
  assert.equal(collectEvidence({...plan,channel:"missing"},d).evidence.some(f=>f.channel),false);
});

test("invalid graph input cannot reach judgment",async()=>{
  await assert.rejects(readPurpose(plan,async (tool,args)=>{
    assert.equal(tool,"analyze_key_product_performance");
    assert.equal(args.own,own.model);
    assert.equal(args.version,own.version);
    return {};
  },signal));
});

test("card preserves grounded responses, tolerates numeric formatting, rejects a wrong goal or invented number",async()=>{
  const pack={...collectEvidence(plan,inputs()),version:"v",source:"analysis"};
  const v={goal:"trial",answer:"T-50 先不试降",reason:"均价从190.00元变化",caution:"待核",next:"复核",refs:["F1","F2"]};
  const render=change=>interpretPurpose(prompt,plan,pack,signal,async()=>JSON.stringify({...v,...change}));
  const result=await render({});
  assert.equal(result.decision.status,"reviewed");
  assert.equal(result.text,result.report+"\n\n"+result.action);
  assert.ok(managerCard(result));
  assert.doesNotMatch((await render({reason:"均价回升（F1、F2）"})).report,/F1/);
  assert.doesNotMatch((await render({reason:"F1显示均价回升"})).report,/F1/);
  const partly=await render({caution:"容量50L"});
  assert.equal(partly.decision.status,"limited");
  assert.deepEqual(partly.decision.omitted,["caution"]);
  assert.doesNotMatch(partly.report,/50L/);
  assert.match(partly.report,/先不试降/);
  assert.equal((await render({reason:"均价回升（F999）"})).decision.status,"limited");
  for(const change of [{reason:"19元"},{goal:"follow"},{refs:["F1"]},{refs:["F8"]},{answer:"https://wrong.invalid"}]) {
    const limited=await render(change);
    assert.equal(limited.decision.status,"limited");
    assert.ok(limited.report.includes("交易对照"));
    assert.doesNotMatch(limited.report,/先不试降/);
  }
  const limited=await interpretPurpose(prompt,plan,{...pack,missing:["share"]},signal,async()=>{throw Error();});
  assert.match(limited.report,/尚缺/);
  assert.match(limited.report,/方便清洗/);
  assert.doesNotMatch(limited.report,/Z91\/Y/);
});

test("only one unambiguous original product claim may repair a missing quantity citation",async()=>{
  const data=inputs();
  const pack=collectEvidence(plan,data);
  const claim={...pack.evidence[2],text:"可选组件功率65W"};
  const response=async()=>JSON.stringify({goal:"trial",answer:"暂缓",reason:"参考销量",
    caution:"尚需验证",next:"核实65W组件是否选配",refs:["F1","F2"]});
  const run=(...extras)=>interpretPurpose(prompt,plan,{...pack,evidence:[...pack.evidence.slice(0,2),...extras]},
    signal,response);
  assert.deepEqual((await run(claim)).decision.refs,["F1","F2","F3"]);
  for (const extras of [[claim,{...claim,id:"F8"}],[{...claim,peer:"b"}],[{...claim,text:"165W"}]])
    assert.equal((await run(...extras)).decision.status,"limited");
});
