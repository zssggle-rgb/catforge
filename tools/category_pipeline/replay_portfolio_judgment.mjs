// Internal, pinned acceptance only. Model requests never contain the old single-SKU answers.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import {loadReview} from "../openclaw/manager-answer/runtime.mjs";
import {judgePortfolio,portfolioAnswer,portfolioCase} from "../openclaw/manager-answer/portfolio-judgment.mjs";
import {comparisonReader} from "../openclaw/manager-answer/portfolio-evidence.mjs";
import {valueMethod} from "../openclaw/manager-answer/portfolio-value.mjs";
import {fingerprint} from "../openclaw/manager-answer/operating-case.mjs";
import {inputFor} from "../openclaw/manager-answer/portfolio-input.mjs";
import {portfolioBook} from "../openclaw/manager-answer/portfolio-reader.mjs";
import {createDecisionReader} from "../openclaw/manager-answer/decision.mjs";

function read(path,pin){
  const raw=readFileSync(path);
  assert.equal(createHash("sha256").update(raw).digest("hex"),pin,"输入摘要错误");
  return raw.toString().trim().split("\n").map(l=>JSON.parse(l));
}
const [file,pin,mode,source,...args]=process.argv.slice(2);
const resume=mode==="value-resume",rows=read(file,pin);
const value=resume || mode==="value-live" || mode==="value-replay";
const live=resume || mode==="live" || mode==="value-live";
const inputs=value ? read(...args.splice(live?0:1,2)).map(x=>x.data) : null;
const inspect=mode==="evidence" && args.length===3;
assert(live || inspect || mode==="value-replay" && args.length===1 || mode==="replay" || mode==="project" && args.length===1);
const sealed=resume?read(...args):live?[]:read(source,args[0]);
if(resume) assert(args.length===2 && sealed.length && sealed.every(({result})=>{
  const {id,...body}=result;
  return result.method===valueMethod && result.status==="held" && fingerprint(body)===id &&
    result.calls.some(c=>c.unavailable);
}),"只恢复同版未收到响应的决定");
const ids=live&&!resume?args:sealed.map(x=>x.result.input);
const targets=ids.length?ids.map(id=>rows.find(r=>r.key===id)):rows;
assert(targets.every(Boolean) && new Set(targets).size===targets.length && (live || targets.length===rows.length));
const run=live?await loadReview(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",source):null;
const evidence=value?comparisonReader(inputs,rows):
  inspect?comparisonReader(read(args[1],args[2]).map(x=>x.data),rows):null;
for(const [i,row] of targets.entries()){
  const {key,entries}=row.facts;
  inputFor(rows,key,entries[0].sku);
  let index=0;
  const requests=[];
  // Only exact request matches may be reused. Independent proposals are
  // unaffected by a timeout in the other branch. Never re-vote on a veto.
  const receipts=new Map((resume?sealed[i].result.calls:[]).filter(c=>!c.unavailable).map(c=>[c.input,c]));
  const complete=async (request,signal)=>{
    if(live) {
      const receipt=receipts.get(fingerprint(request));
      if(receipt) return receipt.raw;
      console.error(row.key.slice(0,10),request.phase,Boolean(request.invalid));
      return run(request,AbortSignal.any([signal,AbortSignal.timeout(resume?300000:150000)]));
    }
    if(inspect) requests.push({phase:request.phase,input:fingerprint(request),evidence:request.facts.comparison??null});
    const call=sealed[i].result.calls[index++];
    if(call?.unavailable) throw Error("unavailable");
    return call?.raw;
  };
  const result=await judgePortfolio(rows,row,complete,AbortSignal.timeout(900000),evidence,value?valueMethod:undefined);
  if(inspect){
    // Old replies only drive selection. Never sign them as answers to new prompts.
    const old=sealed[i].result;
    assert.deepEqual({...result,id:old.id,calls:old.calls},old);
    assert.equal(index,old.calls.length);
    const facts=portfolioCase(rows,row);
    const catalogue=evidence(row,facts);
    console.log(JSON.stringify({mode:"frozen-evidence",input:row.key,source:old.id,requests,catalogue}));
    continue;
  }
  const answers=entries.map(e=>portfolioAnswer(rows,result,e.sku));
  // Rebuild the display separately without changing any judgment or model receipt.
  if(mode==="project") assert.deepEqual(result,sealed[i].result);
  if(mode==="replay" || mode==="value-replay") assert.deepEqual({result,answers},sealed[i]);
  if(live || !value && args.length===1) console.log(JSON.stringify({result,answers}));
}
if(!live && !inspect && (value || args.length>1)){
  const cases=inputs??read(args[1],args[2]).map(record=>record.data);
  const book=portfolioBook(cases,rows,sealed.map(x=>x.result));
  const unexpected=()=>assert.fail("unexpected request during frozen replay");
  const ask=createDecisionReader(unexpected,unexpected,new Map(),book);
  for (const d of cases) {
    const model=d.own.identity.model;
    const args={view:"diagnosis",own:model,category_code:d.scope.category_code,version:d.version,lookup:"model"};
    const answer=await ask({question:"BA-06",args,prompt:"本款本周最该做什么？"},d,
      {models:[],subjects:[model],version:d.version,sections:[]},AbortSignal.timeout(10000));
    const expected=sealed.flatMap(x=>x.answers).filter(a=>a.sku===d.own.identity.sku);
    assert.deepEqual(answer.decision.answers,expected.sort((a,b)=>a.channel.localeCompare(b.channel)));
    console.log(JSON.stringify({sku:d.own.identity.sku,decision:answer.decision,report:answer.report}));
  }
}
