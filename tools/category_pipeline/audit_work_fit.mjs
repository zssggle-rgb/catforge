// QA only. Evaluate all substitutions in the same blind request. No live product tools.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import {pathToFileURL} from "node:url";
import {loadFitAudit} from "../openclaw/manager-answer/runtime.mjs";

const digest = v=>createHash("sha256").update(v).digest("hex");
// Declare what evidence a task can supply. The assessor never sees the menu,
// selected task or even the number of alternatives.
const capability = {
  observe:["trend"], sample:["coverage"], supply:["availability"],
  conditions:["trade","availability"], terms:["division"], rival:["competition"],
  value:["benefit"], price:["price"], message:["message"]
};
const kinds=new Set([...Object.values(capability).flat(),"unknown"]);
export function blindCase(board,d) {
  assert.equal(d.key,board.key);
  assert.deepEqual(d.scope,board.scope);
  const f=d.final, links=board.issues.links;
  assert(links[f.pick] && board.work[f.pick]);
  const candidates=Object.entries(board.work).filter(([k])=>links[k]===links[f.pick]);
  const payload={decision:f.issue,why:f.reason,question:f.check ?? f.condition};
  return {payload,candidates,hash:digest(JSON.stringify(payload))};
}

export function assess(input,answer,selected) {
  const {needs}=JSON.parse(answer.trim().replace(/^```(?:json)?\s*|\s*```$/gu,""));
  assert(Array.isArray(needs) && needs.length && needs.length<=kinds.size);
  for(const {kind,quote} of needs)
    assert(kinds.has(kind) && typeof quote==="string" && quote.trim() && input.payload.question.includes(quote));
  const required=[...new Set(needs.map(n=>n.kind))].sort();
  return input.candidates.map(([work,w])=>{
    assert(Object.hasOwn(capability,w.action));
    const missing=required.filter(n=>!capability[w.action].includes(n));
    const fit=!missing.length ? "direct" : missing.length<required.length ? "partial" :
      missing.includes("unknown") ? "unknown" : "miss";
    return {work,original:work===selected,fit,required,missing};
  });
}

function lines(file,hash) {
  const data=readFileSync(file);
  assert.equal(digest(data),hash);
  return data.toString().trim().split("\n").map(JSON.parse);
}

async function main([boards,bh,answers,ah,mode,root,...ids]) {
  const source=lines(boards,bh), results=lines(answers,ah);
  assert(["live","replay"].includes(mode));
  const replay=mode==="replay";
  const saved=replay ? [root,...ids].flatMap(file=>readFileSync(file,"utf8").trim().split("\n").map(JSON.parse)) : [];
  const targets=replay ? results.map(r=>r.sku) : ids;
  assert(targets.length && targets.length===new Set(targets).size);
  if (replay) assert.equal(saved.length,targets.length);
  const complete=replay ? null : await loadFitAudit(process.env.CREDENTIALS_DIRECTORY+"/openclaw.json",root);
  for (const sku of targets) {
    const d=results.find(r=>r.sku===sku).decision;
    const b=source.find(x=>x.scope.sku===sku);
    const input=blindCase(b,d);
    const prior=saved.find(v=>v.sku===sku);
    const attempts=[];
    for (let retry=0;retry<=1;retry++) {
      const answer=replay ? prior.attempts[retry] : await complete(input.payload,AbortSignal.timeout(240000));
      attempts.push(answer);
      let items;
      try { items=assess(input,answer,d.final.pick); }
      catch(e) { if(retry) throw e; continue; }
      const receipt={sku,hash:input.hash,attempts,items};
      if(replay) assert.deepEqual(receipt,prior);
      else console.log(JSON.stringify(receipt));
      break;
    }
  }
  if(replay) console.log(JSON.stringify({replayed:saved.length}));
}
if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href)
  await main(process.argv.slice(2));
