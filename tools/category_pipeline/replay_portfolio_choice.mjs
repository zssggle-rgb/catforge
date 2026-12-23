// Offline internal entry. Neither the original replies nor evaluation labels are accepted as inputs.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {loadReview} from "../openclaw/manager-answer/runtime.mjs";
import {portfolioInputBatches} from "../openclaw/manager-answer/portfolio-input.mjs";
import {portfolioQuestions} from "../openclaw/manager-answer/portfolio-questions.mjs";
import {choiceFacts,choiceMethod} from "../openclaw/manager-answer/portfolio-choice.mjs";
import {judgeChoice,portfolioAnswer} from "../openclaw/manager-answer/portfolio-judgment.mjs";
import {portfolioBook,renderPortfolio} from "../openclaw/manager-answer/portfolio-reader.mjs";
import {fingerprint} from "../openclaw/manager-answer/operating-case.mjs";

const args=process.argv.slice(2);
function pinned(){
  const raw=readFileSync(args.shift());
  assert.equal(createHash("sha256").update(raw).digest("hex"),args.shift(),"版本摘要不符");
  return raw.toString().trim().split("\n").map(l=>JSON.parse(l));
}
const inputs=pinned().map(x=>x.data),rows=pinned(),dossiers=pinned(),books=pinned();
const goal=rows[0].facts.scope.goal;
const batches=portfolioInputBatches(inputs,goal);
const keyed=list=>new Map(list.map(x=>[x.input,x]));
const index=keyed(books),values=keyed(dossiers);
const actual=portfolioQuestions(inputs,rows,dossiers,goal);
assert.equal(actual.length,books.length);
for(const t of actual) assert.deepEqual(t,index.get(t.input));
// Order control for blind QA only. Preserve the aliases, time order and all
// source evidence. The round fingerprint records the actual presentation.
const reverse=new Set(args[0]?.startsWith("--reverse=")?args.shift().slice(10).split(","):[]);
for(const k of reverse) assert(index.has(k),"换序范围不符");
const mode=args.shift();
assert(["facts","live","replay","resume"].includes(mode));
const sealed=["resume","replay"].includes(mode)?pinned():[];
const map=new Map(sealed.map(x=>[x.result.input,x]));
assert.equal(map.size,sealed.length);
const live=mode==="live" || mode==="resume";
const run=live?await loadReview(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",args.shift()):null;
const wanted=args.length?args:batches.map(x=>x.row.key);
assert.equal(new Set(wanted).size,wanted.length);
if(!live) assert.equal(wanted.length,batches.length);
for(const key of wanted){
  const batch=batches.find(t=>t.row.key===key);
  assert(batch,"未知问题");
  const {row}=batch;
  const facts=choiceFacts(batch,index.get(key),values.get(key));
  if(reverse.has(key)){
    for(const field of ["members","edges","products"])
      facts[field]=Object.fromEntries(Object.entries(facts[field]).reverse());
  }
  if(mode==="facts"){
    console.log(JSON.stringify({key,facts}));
    continue;
  }
  const old=map.get(key)?.result;
  const receipts=new Map();
  if(mode==="resume"){
    assert(old);
    const {id,...body}=old;
    const unfinished=old.calls.some(c=>c.unavailable) ||
      (!old.plan && old.calls.filter(c=>c.phase==="decide" && c.invalid).length===2);
    assert(id===fingerprint(body) && old.method===choiceMethod && old.status==="held" &&
      !old.audit && unfinished && old.packet===fingerprint(facts));
    for(const call of old.calls) if(!call.unavailable) receipts.set(call.input,call);
  }
  let i=0;
  const result=await judgeChoice(row,facts,async(req,signal)=>{
    if(!live){
      const call=old.calls[i++];
      if(call.unavailable) throw Error("unavailable");
      return call.raw;
    }
    const prior=receipts.get(fingerprint(req));
    if(prior) return prior.raw;
    if(mode==="resume") assert(old.calls.some(c=>c.unavailable) ||
      (req.phase==="audit" && req.plan.withheld?.length),"只允许补齐缺失调用");
    console.error(key.slice(0,6),req.phase,Boolean(req.invalid));
    return run(req,AbortSignal.any([signal,AbortSignal.timeout(240000)]));
  },AbortSignal.timeout(1200000));
  const answers=row.facts.entries.map(e=>portfolioAnswer(rows,result,e.sku));
  if(live) console.log(JSON.stringify({result,answers}));
  else assert.deepEqual({result,answers},map.get(key));
}
if(mode==="replay"){
  const read=portfolioBook(inputs,rows,sealed.map(x=>x.result));
  for(const d of inputs){
    const answers=read(d,goal);
    const out=renderPortfolio({},d,answers);
    console.log(JSON.stringify({sku:d.own.identity.sku,decision:out.decision,report:out.report}));
  }
}
