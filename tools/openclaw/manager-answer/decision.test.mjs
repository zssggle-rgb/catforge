import assert from "node:assert/strict";
import test from "node:test";
import { auditProposal, reviewDecision } from "./decision-review.mjs";
import { assembleFacts, researchView } from "./decision-facts.mjs";
import { breakdown, createDecisionReader } from "./decision.mjs";

const signal = new AbortController().signal;
const make = () => ({
  scope: { sku:"own", goal:"销量及市场份额", segment:"示例", weeks:["A","B"] },
  model:"甲机型", facts:{
    F1:{kind:"market",text:"守住份额",sku:"own"},
    F2:{kind:"sibling",text:"配置不同",sku:"B"},
    F3:{kind:"peer",text:"同档对手",sku:"C"},
    F4:{kind:"incomplete",text:"缺周",sku:"D"},
  }, sources:{
    V1:{model:"甲机型",label:"清洁",value:"可拆卸",kind:"claim",sku:"own",evidence_id:"private"},
    V2:{model:"乙机型",label:"温控",value:"双区",kind:"claim",sku:"B"},
    V3:{model:"丙机型",label:"温控",value:"双区",kind:"claim",sku:"D"},
  }
});
const a = { action:"terms",issue:"同门分工可能变化",support:"F1",counter:"F2",
  value:"V1",peer:"F3",reason:"同门差异尚需核查",switchIf:"若权益恢复则继续观察" };

const first = {pick:"terms-F2",priority:"verify",premise:"局部压力稳定",counter:"F1",
  issue:a.issue,reason:a.reason};
const challenge = {outcome:"limit", ref:"F1",reason:"缺报影响现有结论"};
const decision = {...first,pick:"sample-F1",instead:"terms-F2",counter:"F2",outcome:"change",ref:"F1",
  response:"先确认可比性",whyFirst:"先确认局部压力是否持续",ifYes:"若持续则考虑核查分工",ifNo:"若恢复则继续守住"};
function example() {
  const ctx = make();
  for (const item of Object.values(ctx.facts)) item.channel="线上";
  ctx.stress = {sku:"own",rows:[{channel:"线上",comparable:5,missing:["a"],status:"limited"}]};
  ctx.products = {B:"对照"};
  ctx.options = {"sample-F1":{ref:"F1",channel:"线上",sku:"own",action:"sample",trend:"缺基线"},
    "terms-F2":{ref:"F2",channel:"线上",sku:"B",action:"terms",trend:"方向不稳"}};
  return ctx;
}

test("evidence cannot be reused for an unrelated action or priority", () => {
  const proposal = auditProposal(first,example());
  assert.equal(proposal.support,"F2");
  for (const change of [{pick:"supply-F1"},{support:"F7"},{counter:"F2"},{peer:"F4"},{peer:"F1"},{value:"V2"},
    {switchIf:"确定是政策变化"},{reason:"多卖了100台"},{action:"price"},{priority:"recover"},
    {action:"message"},{pick:"__proto__"},{support:["F1"]},{reason:"对方打折引起价差变化"},
    {issue:"同门放量分流"}]) assert.throws(() => auditProposal({...first,...change},example()));
  const view = researchView(make());
  assert.deepEqual(view.values,{});
  assert(!JSON.stringify(view).includes("private"));
  assert(!view.values["丙机型"]);
});
test("minimal claim, targeted retry and final adjudication", async () => {
  const phases = [];
  const result = await reviewDecision(example(), async p => {
    phases.push(p.phase);
    if (p.phase === "decide") {
      assert.deepEqual(p.challenge,challenge);
      assert.equal(p.diagnosis.action,"terms");
      return JSON.stringify(decision);
    }
    if (p.phase === "challenge") {
      assert.equal(p.claim.premise,first.premise);
      assert.equal(p.claim.reason,undefined);
      assert(!p.claim.alternative && !p.claim.action && !p.choices && !p.claim.pick);
      assert.equal(p.diagnosis,undefined);
      assert.match(p.checks.F1,/缺报/);
      return p.invalid ? JSON.stringify(challenge) : "broken";
    }
    return JSON.stringify(first);
  },signal);
  assert.equal(result.final.action,"sample");
  assert.equal(result.limits[0].id,challenge.ref);
  assert.equal(phases.filter(x=>x==="diagnose").length,1);
  assert.equal(phases.filter(x=>x==="challenge").length,2);
  await assert.rejects(reviewDecision(make(),async () => "{}",signal));
});

test("agreement is allowed, changed references or unsupported decisions are not", async () => {
  const run = (ch,d) => reviewDecision(example(),async p =>
    JSON.stringify({diagnose:first,challenge:ch,decide:d}[p.phase]),signal);
  const keep = {...decision,...first,instead:"sample-F1",outcome:"keep",quotes:["V1","V2"]};
  const result = await run({...challenge,outcome:"keep"},keep);
  assert.equal(result.final.outcome,"keep");
  assert.deepEqual(result.calls.map(c=>c.phase),["diagnose","challenge","decide"]);
  for (const change of [{ref:"F2"},{response:""},{priority:"bad"},{outcome:"keep"},{instead:decision.pick},
    {quotes:["V1","V3"]},{quotes:["V1"]},{ifNo:decision.ifYes},{whyFirst:""},
    {outcome:"pending",priority:"defend"},{issue:"对方价格更低"},{outcome:"foo"}]) {
    await assert.rejects(run(challenge,{...decision,...change}),{stage:"decide"});
  }
  await assert.rejects(run({...challenge,ref:"F2"},keep),{stage:"challenge"});
  await assert.rejects(run(challenge,{...keep,outcome:"change"}),{stage:"decide"});
});

test("failed supplementary review keeps verified study, no unsafe advice", async () => {
  const run = createDecisionReader(async () => {throw Error("not available");}, () => assert.fail());
  const task = {question:"PS-01",args:{},prompt:"测试"};
  const data = {category_code:"TV"};
  const answer = {models:[],subjects:["TEST"],sections:[],headline:"试算",action:"执行"};
  assert.equal((await run(task,data,answer,signal)).decision.status,"limited");
  assert.equal(await run({...task, question:"PR-02"},data,answer,signal),answer);
  assert.equal(await run(task,{},answer,signal),answer);
  await assert.rejects(run(task,data,answer,AbortSignal.abort()));
});

test("reverse prices, simultaneous declines, missing weeks and sample controls stay separate", () => {
  const weeks = Array.from({length:8}, (_, i) => "W" + i);
  const cells = (n, price) => ({units:String(n), revenue:String(n * price)});
  const own = weeks.map((_, i) => cells(i < 4 ? 4 : 2, i === 7 ? 80 : 130));
  const sibling = weeks.map((_, i) => cells(i < 4 ? 3 : 1,100));
  const panel = {channel:"线上", members:4, comparable:3, cohort:"fixed", included:["A","B"],
    totals:weeks.map((_,i)=>cells(i < 4 ? 10 : 5,100)), series:{A:own,B:sibling,C:own.with(2,null)}};
  const products = ["subject","sibling","peer"].map((role,i)=>({role,sku:"ABC"[i],model:"XYZ"[i],sources:[],rank:1}));
  const data = {decision_inputs:{products,panels:[panel], weeks,edition:"a",market:"示例"},
    scope:{},version:"f",own:{identity:{sku:"A",model:"X"}},weekly_edition:{weeks},
    channels:[{channel:"线上", market:{cohort_sha256:"fixed",comparable_other_skus:2,
      units:{previous_share_pct:"40",current_share_pct:"40"}},
      own:{previous:cells(16,130),current:{units:"8",revenue:"940"}}}]};
  const makeFacts = () => assembleFacts(data,"X","销量");
  const facts = makeFacts().facts;
  assert.match(facts.F1.text,/40→40%/);
  assert.match(facts.F1.text,/销量下降，量份额持平/);
  assert.match(facts.F3.text,/销量下降/);
  assert.match(facts.F2.text,/0、0、0、0/);
  assert.match(facts.F3.text,/30→17.5，末两周依次30→-20/);
  assert.match(facts.F3.text,/本款较高、本款较高、本款较高、本款较低/);
  assert.match(facts.F3.text,/双方合计占固定组70→60%/);
  assert.equal(facts.F4.kind,"incomplete");
  const first = makeFacts().key;
  data.version = "new";
  assert.notEqual(makeFacts().key,first);
  assert.throws(()=>assembleFacts(data,"Y","销量"));
  panel.totals[1] = cells(7,100);
  assert.throws(makeFacts);
  panel.totals[1] = cells(10,100);
  panel.series.A[1] = null;
  assert.throws(makeFacts);
});

test("use the authorised role even when routing first assumed a competitor", async () => {
  const task = {question:"CR-05",args:{competitor:"X"},prompt:"主要竞品"};
  const data = {category_code:"TV",record:{category:{subject_role:"own"}}};
  const answer = {models:[],subjects:["X"],sections:[],headline:"对象"};
  let count = 0;
  const run = createDecisionReader(async (_, args) => {
    count++;
    assert.equal(args.own,"X");
    throw Error("offline");
  }, () => assert.fail());
  assert.equal((await run(task,data,answer,signal)).decision.status,"limited");
  data.record.category.subject_role = "competitor";
  task.args = {own:"X"};
  assert.equal(await run(task,data,answer,signal),answer);
  assert.equal(count,1);
});

test("a decomposition explains the change without a second priority", () => {
  const row = {channel:"甲",units:{unit:"台",status:"comparable",previous:120,current:60,relative_delta:"20"}};
  assert.deepEqual(breakdown(row,"units"),["甲销量拆分","本款120.00台→60.00台。实际变化-60.00台，市场项-80.00台，相对项20.00台。"]);
  Object.assign(row.units,{status:"incomplete",previous:null});
  assert.match(breakdown(row,"units")[1],/未知.*不归因/);
});
