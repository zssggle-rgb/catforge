// Live QA reads only explicitly pinned offline records. Replays need no SDK configuration.
import {readFileSync} from "node:fs";
import {createHash} from "node:crypto";
import assert from "node:assert/strict";
import {loadReview} from "../openclaw/manager-answer/runtime.mjs";
import {managerCard} from "../openclaw/feishu-expert/card.mjs";
import {createDecisionReader} from "../openclaw/manager-answer/decision.mjs";
import {buildFacts} from "../openclaw/manager-answer/decision-facts.mjs";
import {operatingCase,studyIndex} from "../openclaw/manager-answer/operating-case.mjs";

const [input,digest,answers,hash,mode,...args]=process.argv.slice(2);
function lines(path,pin){
  const bytes=readFileSync(path);
  if(pin) assert.equal(createHash("sha256").update(bytes).digest("hex"),pin);
  return bytes.toString().trim().split("\n").map(JSON.parse);
}
assert(["board","live","replay","render","reaudit"].includes(mode) && digest && hash);
const subjects=lines(input,digest).map(x=>x.data);
const receipts=studyIndex(readFileSync(answers),hash);
const roster=new Map(subjects.map(d=>[d.own.identity.sku,d]));
assert.equal(roster.size,subjects.length);
const replay=mode==="replay" || mode==="render";
const reaudit=mode==="reaudit";
if (reaudit) assert(args.length===3 && args[2]);
const files=reaudit ? lines(args[1],args[2]) : replay ? args.flatMap(f=>lines(f)) : [];
const cache=new Map(files.map(v=>[v.sku,v]));
const targets=replay || reaudit ? [...cache.keys()] : mode==="board" ? [...roster.keys()] : args.slice(1);
assert.equal(cache.size,files.length);
assert(targets.length && new Set(targets).size===targets.length && targets.every(t=>roster.has(t)));
const run=mode==="live" || reaudit ? await loadReview(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",args[0]) : null;
for(const sku of targets) {
  const data=roster.get(sku);
  const model=data.own.identity.model;
  const args={view:"diagnosis",own:model,category_code:data.scope.category_code,version:data.version,lookup:"model"};
  const context=buildFacts(data,args,model,"销量及市场份额");
  const board=operatingCase(context,data.decision_inputs,receipts);
  assert(!board.withheld.length,"missing matching purchase study");
  if (mode==="board") {console.log(JSON.stringify(board));continue;}
  const attempts=[];
  const generation=p=>!["audit","contrast"].includes(p.phase);
  const complete=async(payload,signal)=>{
    let reuse=replay;
    if (reaudit) {
      const prior=cache.get(sku).decision.calls[attempts.length];
      reuse=prior?.phase===payload.phase &&
        prior.input===createHash("sha256").update(JSON.stringify(payload)).digest("hex");
      if (generation(payload)) assert(reuse,"generation changed during independent audit");
    }
    const answer=reuse ? cache.get(sku).attempts[attempts.length]?.answer : await run(payload,signal);
    assert.equal(typeof answer,"string");
    attempts.push({phase:payload.phase,answer});
    if (!replay) console.error(JSON.stringify({sku,phase:payload.phase,attempts:attempts.length,reuse}));
    return answer;
  };
  const reader=createDecisionReader(async()=>assert.fail("unexpected read"),complete,receipts);
  const result=await reader({question:"BA-06",args,prompt:"本款当前最值得解决的经营问题是什么，先做什么？"},
    data,{models:[],subjects:[model],version:data.version,sections:[],followUps:[]},AbortSignal.timeout(720000));
  const row={sku,attempts,decision:result.decision,report:result.report};
  if (reaudit) {
    for (const key of ["key","diagnosis","challenge","final"])
      assert.deepEqual(row.decision[key],cache.get(sku).decision[key]);
    assert.deepEqual(row.attempts.filter(generation),cache.get(sku).attempts.filter(generation));
  }
  if(!replay) console.log(JSON.stringify(row));
  assert.equal(result.decision?.status,"reviewed","review pending");
  assert(managerCard({...result,question:"BA-06"}));
  if(mode==="replay") assert.deepEqual(row,cache.get(sku));
  if(mode==="render") {
    assert.deepEqual(row.decision,cache.get(sku).decision);
    assert.deepEqual(row.attempts,cache.get(sku).attempts);
    console.log(JSON.stringify(row));
  }
}
if(mode==="replay") console.log(JSON.stringify({replayed:targets.length}));
