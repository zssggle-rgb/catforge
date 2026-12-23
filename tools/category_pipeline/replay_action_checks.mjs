// Internal QA. Exercise the real reader, rendering and negative controls on
// authorised frozen diagnostics. No model, transport or live MCP client.
import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
import {createDecisionReader} from "../openclaw/manager-answer/decision.mjs";
import {buildFacts} from "../openclaw/manager-answer/decision-facts.mjs";
import {actionOptions,labels} from "../openclaw/manager-answer/action-options.mjs";
import {managerCard} from "../openclaw/feishu-expert/card.mjs";

const read = file => readFileSync(file,"utf8").trim().split("\n").map(line=>JSON.parse(line));
const [inputs,...receipts] = process.argv.slice(2);
const remap = receipts[0] === "--reproject";
const originalInputs = remap ? new Map(read(receipts.splice(0,2)[1]).map(r=>[r.key,r.data])) : null;
if (remap) assert(receipts.length>0);
const rerender = receipts[0] === "--rerender";
if (rerender) {
  receipts.shift();
  assert(receipts.length > 0);
}
const dataByKey = new Map(read(inputs).map(row=>[row.key,row.data]));
const frozen = new Map(receipts.flatMap(read).map(r=>[r.key,r]));
assert.equal(frozen.size,receipts.length ? dataByKey.size : 0);
for (const [key,data] of dataByKey) {
  const {model} = data.own.identity;
  const args = {view:"diagnosis",own:model,lookup:"model",category_code:data.scope.category_code,version:data.version};
  const goal = "销量及市场份额";
  const ctx = buildFacts(data,args,model,goal);
  const reversed = structuredClone(data.decision_inputs);
  reversed.products.reverse();
  reversed.panels.reverse();
  assert.deepEqual(actionOptions(reversed,ctx.facts,goal),ctx.options);
  const record = frozen.get(key);
  const task = {args,question:"BA-06",prompt:"下周"+model+"先改卖点、调价还是先不动？"};
  const picks = Object.keys(ctx.options);
  const signal = AbortSignal.timeout(30000);
  async function render(complete) {
    return createDecisionReader(()=>assert.fail("live read"),complete)(task,data,
      {question:task.question,subjects:[model],version:data.version,models:[],sections:[],headline:"",followUps:[]},signal);
  }
  function emit(result,id) {
    assert.equal(result.decision.status,"reviewed");
    assert(managerCard(result));
    const {decision,version,action,report} = result;
    console.log(JSON.stringify({id,question:task.question,version,action,report,decision,cardOK:true,
      stress:ctx.stress,prompt:task.prompt,synthetic:!record}));
  }
  if (record) {
    // V numbers are local offsets, not stable references. Rebind only when all
    // identity, source and verbatim fields match. Never modify an archived file.
    const old = remap && buildFacts(originalInputs.get(key),args,model,goal);
    function translate(id) {
      if (!remap || !id) return id;
      const hits = Object.keys(ctx.sources).filter(k=>["sku","kind","value","evidence_id"].every(
        field=>ctx.sources[k][field]===old.sources[id][field]));
      assert.equal(hits.length,1,"缺少原引用或引用不唯一");
      return hits[0];
    }
    let index=0;
    const replay = await render(async p=>{
      const trace = record.attempts[index++];
      assert.equal(trace.phase,p.phase);
      assert.equal(trace.invalid,p.invalid);
      if (p.phase==="challenge") assert(!p.claim.action && !p.claim.alternative && !p.choices);
      return remap ? trace.body.replace(/"V[0-9]+"/gu,s=>JSON.stringify(translate(JSON.parse(s)))) : trace.body;
    });
    assert.equal(index,record.attempts.length);
    assert.equal(record.action,replay.action);
    const normalized = JSON.parse(JSON.stringify({...replay.decision,calls:record.decision.calls}));
    if (remap) {
      for (const k of ["diagnosis","challenge","final","selected","scope"]) {
        const prior = structuredClone(record.decision[k]);
        if (prior.value) prior.value = translate(prior.value);
        if (prior.quotes) prior.quotes = prior.quotes.map(translate);
        assert.deepEqual(normalized[k],prior);
      }
      emit(replay,record.id);
      continue;
    }
    if (!rerender) assert.equal(record.report,replay.report);
    // Only the presentation of the fixed checks and future follow-up may
    // change. All model outputs, cited evidence, limits and picks must match.
    if (rerender) {
      delete normalized.follow;
      const {follow,...original} = record.decision;
      assert.deepEqual(normalized,original);
    } else assert.deepEqual(normalized,record.decision);
    emit(replay,record.id);
    continue;
  }
  for (const pick of picks) {
    const {ref,action} = ctx.options[pick];
    const instead = picks.find(p=>p!==pick) ?? null;
    const counter = Object.keys(ctx.facts).find(k=>k!==ref);
    const items = ctx.brief.records[ref]?.items ?? {};
    const basis = ["C1","D1","A1","B1"].filter(k=>items[k]);
    const first = {pick,counter,basis,priority:["price","message"].includes(action)?"test":"verify",
      issue:"合成核查样本",reason:"对照当前记录",premise:"变化持续存在"};
    const objection = {ref:ctx.options[pick].market,test:basis[0] ?? null,outcome:"keep",reason:"保留当前范围"};
    const final = {...first,...objection,instead,response:"维持原判断",whyFirst:"更能区分两种解释",
      ifYes:"若成立则复核对应条件",ifNo:"否则继续观察"};
    const reply = override=>async p=>JSON.stringify({diagnose:first,challenge:objection,decide:{...final,...override}}[p.phase]);
    const result = await render(reply({}));
    emit(result,ctx.scope.sku+"/"+pick);
    for (const wrong of Object.keys(labels).filter(k=>k!==action))
      assert.equal((await render(reply({action:wrong}))).decision.status,"limited");
  }
}
